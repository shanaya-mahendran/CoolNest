"""Shared data types for the CoolNest simulation.

Batches, rooms (zones), slots and buyer orders only: never an individual worker.
The state object is what every policy reads; policies return decisions and the
simulator applies them. This keeps "one engine, no per-policy special cases".

Two v3 additions, both inert in the frozen v2 path:

* ``Zone.sensor_c`` / ``sensor_status`` / ``sensor_stale_h`` -- what the
  instrumentation reports, so a controller reads a *reading* and not the truth.
* ``Batch.damage_est`` -- what the system *believes* about a batch's damage.
  ``damage`` stays the true, physics-driven value. With perfect sensors the two
  are equal by construction, so v2 behaviour is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from crops import Crop, band_overlap
from params import Config


@dataclass
class Batch:
    """One batch of produce: crop, mass, arrival, ripeness and accumulated damage."""

    id: str
    crop: str
    kg: float
    arrival_h: float
    ripeness: int
    damage: float
    slot_id: str | None = None
    status: str = "stored"  # stored | staged | shipped | spoiled
    # v3 (WP2/WP5): what the system believes. None means "same as the truth",
    # which is exactly the v2 case.
    damage_est: float | None = None
    record_known: bool = True
    harvest_offset_h: float = 0.0
    ripeness_est: int | None = None
    record_corrected: bool = False

    @property
    def belief(self) -> float:
        """Damage the system acts on (slotting urgency, FEFO, override trigger)."""
        return self.damage if self.damage_est is None else float(self.damage_est)

    @property
    def believed_ripeness(self) -> int:
        return self.ripeness if self.ripeness_est is None else int(self.ripeness_est)

    def clone(self) -> "Batch":
        return Batch(
            id=self.id,
            crop=self.crop,
            kg=self.kg,
            arrival_h=self.arrival_h,
            ripeness=self.ripeness,
            damage=self.damage,
            slot_id=self.slot_id,
            status=self.status,
            damage_est=self.damage_est,
            record_known=self.record_known,
            harvest_offset_h=self.harvest_offset_h,
            ripeness_est=self.ripeness_est,
            record_corrected=self.record_corrected,
        )


@dataclass
class Slot:
    """A physical position inside a zone; column 0 is nearest the door."""

    id: str
    zone_id: str
    row: int
    col: int

    @property
    def door_distance(self) -> int:
        return self.col


@dataclass
class Zone:
    """A temperature group: band, setpoint, thermal mass and cooling stages."""

    id: str
    zone_key: str
    name: str
    band_min_c: float
    band_max_c: float
    setpoint_c: float
    hysteresis_c: float
    area_m2: float
    ua_w_per_k: float
    thermal_capacity_j_per_k: float
    stage_capacities_w: list[float]
    door_openings_per_h: float
    door_heat_j: float
    product_heat_w: float
    temp_c: float
    stages_on: int = 0
    # Measured in the P0 reference pass (sim.Simulator.zone_means). None means
    # "not measured yet": the hard filter then falls back to the setpoint and is
    # used only for that measurement pass itself.
    realised_mean_c: float | None = None
    # v3 instrumentation: what the controller sees. None = "no sensor model",
    # i.e. the controller reads the true temperature exactly as in v2.
    sensor_c: float | None = None
    sensor_status: str = "OK"
    sensor_stale_h: float = 0.0
    sensor_margin_c: float = 0.0

    @property
    def sensed_c(self) -> float:
        """The temperature a controller acts on: the reading, not the truth."""
        return self.temp_c if self.sensor_c is None else float(self.sensor_c)

    @property
    def filter_temp_c(self) -> float:
        """The temperature the slot hard filter tests.

        It is the zone's realised mean temperature from the P0 reference pass,
        never the nominal setpoint: a room set at 13 C that runs at 13.3 C is a
        13.3 C room for the produce in it.
        """
        return self.setpoint_c if self.realised_mean_c is None else self.realised_mean_c

    @property
    def n_stages(self) -> int:
        return len(self.stage_capacities_w)

    @property
    def band(self) -> tuple[float, float]:
        return (self.band_min_c, self.band_max_c)

    def in_band(self, temp_c: float) -> bool:
        return self.band_min_c <= temp_c <= self.band_max_c


@dataclass
class Order:
    """A buyer order: crop, mass and pickup deadline."""

    id: str
    crop: str
    kg: float
    arrival_h: float
    deadline_h: float


@dataclass
class State:
    """Everything a policy may read at one tick."""

    t_h: float
    zones: dict[str, Zone]
    slots: dict[str, Slot]
    batches: dict[str, Batch]
    orders: list[Order]
    crops: dict[str, Crop]
    life_scale: float
    tariff_case: str
    config: Config
    adjacency: dict[str, set[str]] = field(default_factory=dict)

    # -- queries ---------------------------------------------------------
    def zone(self, zone_id: str) -> Zone:
        return self.zones[zone_id]

    def slot(self, slot_id: str) -> Slot:
        return self.slots[slot_id]

    def resident_batches(self, zone_id: str) -> list[Batch]:
        """Batches stored in a zone, in a stable order (by batch id)."""
        return sorted(
            (b for b in self.batches.values() if b.slot_id is not None and b.status == "stored" and self.slots[b.slot_id].zone_id == zone_id),
            key=lambda b: b.id,
        )

    def resident_crop_bands(self, zone_id: str) -> tuple[list[float], list[float]]:
        mins, maxs = [], []
        for batch in self.resident_batches(zone_id):
            crop = self.crops[batch.crop]
            mins.append(crop.safe_min_c)
            maxs.append(crop.safe_max_c)
        return mins, maxs

    def resident_kg(self, zone_id: str) -> float:
        """Stored mass in a zone (v3 WP7 product thermal mass)."""
        return float(sum(b.kg for b in self.resident_batches(zone_id)))

    def free_slots(self, zone_id: str | None = None) -> list[Slot]:
        occupied = {b.slot_id for b in self.batches.values() if b.slot_id is not None}
        slots = [
            s
            for s in sorted(self.slots.values(), key=lambda s: (s.zone_id, s.row, s.col))
            if s.id not in occupied and (zone_id is None or s.zone_id == zone_id)
        ]
        return slots

    def slot_occupant(self, slot_id: str) -> Batch | None:
        for batch in self.batches.values():
            if batch.slot_id == slot_id and batch.status == "stored":
                return batch
        return None

    def open_orders(self) -> list[Order]:
        return sorted(self.orders, key=lambda o: (o.arrival_h, o.id))

    def zone_inside_crop_band(self, zone: Zone, crop: Crop) -> bool:
        """Hard filter, part 2: the zone's realised mean must sit in the crop band.

        The tolerance is a config value and is 0 C in the shipped design, so the
        rule is strict: a 13.3 C room may not store tomato or papaya.
        """
        tol = float(self.config.get("slotting.slot_band_tolerance_c"))
        temperature = zone.filter_temp_c
        return (
            crop.safe_min_c - tol <= temperature <= crop.safe_max_c + tol
        )

    def band_penalty(self, zone: Zone, crop: Crop) -> float:
        """Penalty = how far the zone realised mean sits outside the crop band."""
        temperature = zone.filter_temp_c
        return max(0.0, crop.safe_min_c - temperature) + max(
            0.0, temperature - crop.safe_max_c
        )

    def overlap_with_band(self, zone: Zone, crop: Crop) -> float:
        return band_overlap(zone.band, crop.band)

    def realised_mean_available(self, zone: Zone) -> bool:
        """True once the P0 reference pass has measured this zone's mean."""
        return zone.realised_mean_c is not None
