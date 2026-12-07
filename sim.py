"""The CoolNest simulation loop: one engine, six policy entries.

Each 15-minute tick, for every policy, in this order:

1. READ     new batches, temperatures, tariff period, weather
2. SLOT     the policy places each batch (or flags "no safe slot" and stages it);
            the hard filter tests the zone's realised mean temperature, which
            is measured once per seed in a P0 reference pass (zone_means)
3. COOL     the policy (or the safety override) picks cooling stages per zone
4. PHYSICS  zone temperatures move and each batch's damage accumulates
5. DISPATCH buyer orders arrive and the policy ships the lowest-life stock
6. SPOIL    any batch with damage >= 1 is lost, freeing its slot
7. LOG      every event above into one table; all KPIs read only that table

Random draws are separated into streams (arrivals, doors, orders) derived from the
seed, so all six policies see identical arrivals, door openings and weather.
"""

from __future__ import annotations

import copy
import math

import numpy as np
import pandas as pd

import agents
import kpis
import policies
import sensors
import slotting
import thermal
import validation
from crops import Crop, load_crops
from crops import life_scale as load_life_scale
from model import Batch, Order, Slot, State, Zone
from params import Config
from scenarios import Scenario
import shelflife


def make_rngs(seed: int) -> dict[str, np.random.Generator]:
    """Independent streams from one seed: arrivals, doors, orders, sensors, records.

    ``SeedSequence.spawn`` derives child *i* from ``(entropy, spawn_key=(i,))``, so
    children 0-2 are exactly the three streams v2 used. Adding the sensors and
    records streams therefore cannot move an arrival, door or order draw, which is
    what ``tests/test_v2_regression.py`` enforces on every run.
    """
    sequence = np.random.SeedSequence(int(seed))
    arrival_seq, door_seq, order_seq, sensor_seq, record_seq = sequence.spawn(5)
    return {
        "arrivals": np.random.default_rng(arrival_seq),
        "doors": np.random.default_rng(door_seq),
        "orders": np.random.default_rng(order_seq),
        "sensors": np.random.default_rng(sensor_seq),
        "records": np.random.default_rng(record_seq),
    }


class RunResult:
    """One (scenario, policy, seed) run: its KPI table and its raw event log."""

    def __init__(
        self,
        scenario: str,
        policy: str,
        seed: int,
        config_hash: str,
        kpis_values: dict[str, float],
        events: list[tuple],
        final_batches: list[dict] | None = None,
        final_temps: dict[str, float] | None = None,
        fefo_fifo_disagreements: int = 0,
        dispatch_count: int = 0,
        sensor_faults: tuple[tuple[str, str, float, float], ...] = (),
        sensor_rows: list[tuple] | None = None,
    ) -> None:
        self.scenario = scenario
        self.policy = policy
        self.seed = int(seed)
        self.config_hash = config_hash
        self.kpis = kpis_values
        self.events = events
        self.final_batches = final_batches or []
        self.final_temps = final_temps or {}
        self.fefo_fifo_disagreements = int(fefo_fifo_disagreements)
        self.dispatch_count = int(dispatch_count)
        # v3: ground-truth fault windows (kind, zone, start_h, end_h) and the
        # per-tick instrument record (t_h, zone, true_c, reading_c, control_c,
        # status, fault_kind). Both are empty unless the sensor model is on.
        self.sensor_faults = tuple(sensor_faults)
        self.sensor_rows = list(sensor_rows or [])

    def sensor_frame(self) -> pd.DataFrame:
        """One row per zone-tick of the instrument record (empty when no sensors)."""
        return pd.DataFrame(
            self.sensor_rows,
            columns=[
                "t_h",
                "zone_id",
                "true_c",
                "reading_c",
                "control_c",
                "status",
                "fault_kind",
            ],
        )

    @property
    def events_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.events, columns=kpis.EVENT_COLUMNS)

    def temperature_frame(self) -> pd.DataFrame:
        """Zone temperature readings (degC) from the log, one row per zone-tick."""
        rows = [(row[0], row[4], row[-1]) for row in self.events if row[1] == "temperature"]
        return pd.DataFrame(rows, columns=["t_h", "zone_id", "temp_c"])

    def remaining_life_frame(self, crops: dict[str, Crop], life_scale: float) -> pd.DataFrame:
        """Remaining life per batch from the log's pick and spoil events."""
        rows = []
        for row in self.events:
            if row[1] in ("pick", "spoil"):
                rows.append((row[0], row[2], row[3], row[5]))
        return pd.DataFrame(rows, columns=["t_h", "batch_id", "crop", "kg"])


class Simulator:
    """Holds the fixed network and runs one policy on one seed."""

    def __init__(
        self,
        config: Config,
        scenario: Scenario,
        crops: dict[str, Crop] | None = None,
    ) -> None:
        self.config = config
        self.scenario = scenario
        self.crops = crops if crops is not None else load_crops(config)
        self.life_scale = load_life_scale(config)
        self.dt_h = float(config.get("sim.tick_h"))
        if self.dt_h <= 0:
            raise ValueError("sim.tick_h must be positive")
        self.dt_s = self.dt_h * 3600.0
        self.days = float(config.get("sim.days"))
        self.start_hour = float(config.get("sim.start_hour"))
        self.n_ticks = int(round(self.days * 24.0 / self.dt_h))
        self.ripeness_damage = [float(v) for v in config.get("life.ripeness_damage")]
        self.override_damage = float(config.get("thermal.override_damage"))
        self.override_margin_c = float(config.get("thermal.override_band_margin_c"))
        self.arrival_rate_per_h = float(config.get("arrivals.batches_per_day")) / 24.0
        self.order_rate_per_h = float(config.get("orders.orders_per_day")) / 24.0
        self.arrival_kg_range = (
            float(config.get("arrivals.kg_min")),
            float(config.get("arrivals.kg_max")),
        )
        self.order_kg_range = (
            float(config.get("orders.kg_min")),
            float(config.get("orders.kg_max")),
        )
        self.deadline_range = (
            float(config.get("orders.deadline_min_h")),
            float(config.get("orders.deadline_max_h")),
        )
        supply = (
            dict(scenario.supply_mix)
            if scenario.supply_mix
            else {str(k): float(v) for k, v in config.get("arrivals.supply_mix").items()}
        )
        demand = (
            dict(scenario.demand_mix)
            if scenario.demand_mix
            else {str(k): float(v) for k, v in config.get("orders.demand_mix").items()}
        )
        self.crop_names = sorted(set(supply) | set(demand))
        self.supply_probs = np.array([supply.get(name, 0.0) for name in self.crop_names], dtype=float)
        self.demand_probs = np.array([demand.get(name, 0.0) for name in self.crop_names], dtype=float)
        if self.supply_probs.sum() <= 0 or self.demand_probs.sum() <= 0:
            raise ValueError("supply and demand crop mixes must each have positive mass")
        self.supply_probs = self.supply_probs / self.supply_probs.sum()
        self.demand_probs = self.demand_probs / self.demand_probs.sum()
        # v4 sensitivity (b): drop okra and renormalise; batch count and mean kg
        # are unchanged, so total arrivals kg/day is unchanged.
        if bool(config.get("v4.sensitivity.no_okra")):
            for index, name in enumerate(self.crop_names):
                if name == "okra":
                    self.supply_probs[index] = 0.0
                    self.demand_probs[index] = 0.0
            self.supply_probs = self.supply_probs / self.supply_probs.sum()
            self.demand_probs = self.demand_probs / self.demand_probs.sum()
        # v4 sensitivity (a): orders per crop are 95% of that crop's arrivals in kg.
        if bool(config.get("v4.sensitivity.balanced_demand")):
            self.order_rate_per_h = self.arrival_rate_per_h * 0.95
            self.order_kg_range = self.arrival_kg_range
            self.demand_probs = self.supply_probs.copy()
        self.ripeness_probs = np.array(
            [float(v) for v in config.get("arrivals.ripeness_probs")], dtype=float
        )
        self.ripeness_probs = self.ripeness_probs / self.ripeness_probs.sum()
        self.zones, self.slots, self.adjacency = self._build_network()
        if bool(config.get("v4.band_rule.enabled")):
            self._apply_band_rule(float(config.get("v4.band_rule.margin_c")))
        self.config_hash = config.config_hash
        # Measured zone means, one P0 reference pass per seed, shared by every
        # policy (the filter must read the room, not the nominal setpoint).
        self._means: dict[int, dict[str, float]] = {}

    # -- construction ----------------------------------------------------
    def _build_network(self) -> tuple[dict[str, Zone], dict[str, Slot], dict[str, set[str]]]:
        section = self.config.section(f"zones.{self.scenario.zone_set}")
        zones: dict[str, Zone] = {}
        slots: dict[str, Slot] = {}
        for entry in section.values():
            zone_id = str(entry["id"]["value"])
            zones[zone_id] = Zone(
                id=zone_id,
                zone_key=self.scenario.zone_set,
                name=str(entry["name"]["value"]),
                band_min_c=float(entry["band_min_c"]["value"]),
                band_max_c=float(entry["band_max_c"]["value"]),
                setpoint_c=float(entry["setpoint_c"]["value"]),
                hysteresis_c=float(entry["hysteresis_c"]["value"]),
                area_m2=float(entry["area_m2"]["value"]),
                ua_w_per_k=float(entry["ua_w_per_k"]["value"]),
                thermal_capacity_j_per_k=float(entry["thermal_capacity_j_per_k"]["value"]),
                stage_capacities_w=[float(v) for v in entry["stage_capacities_w"]["value"]],
                door_openings_per_h=float(entry["door_openings_per_h"]["value"]),
                door_heat_j=float(entry["door_heat_j"]["value"]),
                product_heat_w=float(entry["product_heat_w"]["value"]),
                temp_c=float(entry["setpoint_c"]["value"]),
            )
            rows = int(entry["slots_rows"]["value"])
            cols = int(entry["slots_cols"]["value"])
            for row_index in range(rows):
                for col_index in range(cols):
                    slot_id = f"{zone_id}-r{row_index}c{col_index}"
                    slots[slot_id] = Slot(slot_id, zone_id, row_index, col_index)
        adjacency: dict[str, set[str]] = {}
        for slot in slots.values():
            neighbours: set[str] = set()
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                candidate = f"{slot.zone_id}-r{slot.row + dr}c{slot.col + dc}"
                if candidate in slots:
                    neighbours.add(candidate)
            adjacency[slot.id] = neighbours
        return zones, slots, adjacency

    def _apply_band_rule(self, margin_c: float) -> None:
        """v4: band = resident crops' safe-band intersection shrunk by margin at each edge."""
        residents = {
            ("A", "zone1"): ("okra",),
            ("A", "zone2"): ("tomato", "papaya"),
            ("A", "zone3"): ("banana",),
            ("B", "zone1"): ("papaya", "tomato"),
        }
        for zone_id, zone in self.zones.items():
            crops = residents.get((self.scenario.zone_set, zone_id))
            if not crops:
                continue
            low = max(self.crops[name].safe_min_c for name in crops) + margin_c
            high = min(self.crops[name].safe_max_c for name in crops) - margin_c
            if low < high:
                zone.band_min_c = float(low)
                zone.band_max_c = float(high)

    # -- the run ---------------------------------------------------------
    def initial_state(self, realised: dict[str, float] | None = None) -> State:
        state = State(
            t_h=self.start_hour,
            zones=copy.deepcopy(self.zones),
            slots=self.slots,
            batches={},
            orders=[],
            crops=self.crops,
            life_scale=self.life_scale,
            tariff_case=self.scenario.tariff_case,
            config=self.config,
            adjacency=self.adjacency,
        )
        if realised:
            for zone_id, mean_c in realised.items():
                if zone_id in state.zones:
                    state.zones[zone_id].realised_mean_c = float(mean_c)
        # v4 P5 needs the scenario's forecast offset; keep it on the state so the
        # cooler sees exactly the scenario the run uses.
        state.hot_offset_c = float(self.scenario.hot_offset_c)
        return state

    def zone_means(self, seed: int) -> dict[str, float]:
        """Phase 1: the P0 reference pass measures every zone's realised mean.

        The pass runs P0 with no realised mean known yet, so its slot filter is
        the safe-band overlap alone. That is the only way to measure a room
        without already assuming the answer. The mean is the time average of the
        zone temperature over the whole run, and it is per seed: door draws and
        arrivals change the load, so the measured mean changes with them.
        """
        cached = self._means.get(int(seed))
        if cached is not None:
            return cached
        probe = self._run("P0", int(seed), None)
        sums: dict[str, float] = {}
        counts: dict[str, int] = {}
        for row in probe.events:
            if row[1] != "temperature":
                continue
            zone_id = row[4]
            sums[zone_id] = sums.get(zone_id, 0.0) + float(row[-1])
            counts[zone_id] = counts.get(zone_id, 0) + 1
        cached = {
            zone_id: sums[zone_id] / counts[zone_id]
            for zone_id in sums
            if counts[zone_id] > 0
        }
        self._means[int(seed)] = cached
        return cached

    def run(self, policy_key: str, seed: int) -> RunResult:
        """One reported run: every policy reads the P0-measured zone means."""
        return self._run(policy_key, seed, self.zone_means(seed))

    def _run(
        self, policy_key: str, seed: int, realised: dict[str, float] | None
    ) -> RunResult:
        """Drive one policy's tick stream to the end and return its RunResult."""
        stream = self._loop(policy_key, seed, realised)
        while True:
            try:
                next(stream)
            except StopIteration as stop:
                return stop.value

    def stream(
        self,
        policy_key: str,
        seed: int,
        realised: dict[str, float] | None = None,
        extra_faults: tuple = (),
    ):
        """The same tick loop, yielded one step at a time (the Live Room page).

        Each item is ``(tick, t_h, state, events)``. ``tick`` is -1 for the ready
        state before any tick has been applied, then the tick index that has just
        been completed. ``events`` is the growing log the run itself uses, so a
        caller sees exactly the rows the KPIs are computed from.

        ``extra_faults`` lets the Live Room inject a fault live (WP8); the injected
        windows are merged with the scenario's own schedule, so nothing else about
        the run changes.
        """
        means = self.zone_means(seed) if realised is None else realised
        return self._loop(policy_key, seed, means, extra_faults)

    def _loop(
        self,
        policy_key: str,
        seed: int,
        realised: dict[str, float] | None,
        extra_faults: tuple = (),
    ):
        """One generator: the whole run, yielding after every tick.

        This is the only copy of the tick logic. ``_run`` drains it and keeps the
        returned RunResult; ``stream`` steps it. Splitting them does not change a
        single draw, because the generator is consumed in the same order.
        """
        policy = policies.get_policy(policy_key)
        slotter = policies.slotter_for(policy)
        picker = policies.picker_for(policy)
        cooler = policies.cooler_for(policy)
        if bool(self.config.get("v4.oracle_loss.enabled")):
            # Metric counterfactual: ignore compatibility, store at the crop floor
            # and dispatch FEFO for every policy.
            slotter = slotting.slot_first_free
            picker = slotting.pick_order_fefo
        rngs = make_rngs(seed)
        state = self.initial_state(realised)
        zones = state.zones
        events: list[tuple] = []
        batch_counter = 0
        order_counter = 0
        overrides_firing: set[str] = set()
        outage_logged = False
        fefo_fifo_disagreements = 0
        dispatch_count = 0
        kg_min, kg_max = self.arrival_kg_range
        order_kg_min, order_kg_max = self.order_kg_range
        deadline_min, deadline_max = self.deadline_range
        dt_h = self.dt_h

        # -- v3 instrumentation (inert when the scenario has no sensor model) --
        schedule = (
            sensors.fault_schedule(
                self.config, list(zones), rngs["sensors"], self.start_hour, self.days
            )
            if self.scenario.sensor_faults
            else ()
        )
        if extra_faults:
            schedule = tuple(sorted(schedule + tuple(extra_faults), key=lambda f: f.start_h))
        sensor_suite = sensors.SensorSuite(
            self.config,
            noise_sigma_c=self.scenario.sensor_noise_c,
            faults=schedule,
            initial_temps={zone_id: zone.temp_c for zone_id, zone in zones.items()},
            dt_h=dt_h,
        )
        sensors_on = sensor_suite.active
        outside_max_c = max(
            thermal.outside_temperature(
                self.start_hour + index * dt_h, self.config, self.scenario.hot_offset_c
            )
            for index in range(max(1, self.n_ticks))
        )
        validator = None
        if (
            sensors_on
            and policy.validation
            and bool(self.config.get("v3.validation.enabled"))
        ):
            validator = validation.Validator(
                self.config,
                zones,
                outside_max_c,
                dt_h,
                self.scenario.sensor_noise_c,
            )
        sensor_rows: list[tuple] = []
        product_mass_on = bool(self.config.get("v3.product_thermal_mass.enabled"))
        missing_records = bool(self.scenario.missing_records)
        missing_fraction = float(self.config.get("v3.records.missing_fraction"))
        harvest_age_max_h = float(self.config.get("v3.records.harvest_age_max_h"))
        correction_fraction = float(self.config.get("v3.records.correction_fraction"))
        correction_delay_h = float(self.config.get("v3.records.correction_delay_h"))
        naive_ripeness = int(self.config.get("v3.records.naive_ripeness"))
        naive_offset_h = float(self.config.get("v3.records.naive_harvest_offset_h"))
        conservative_ripeness = int(self.config.get("v3.records.conservative_ripeness"))
        conservative_offset_h = float(
            self.config.get("v3.records.conservative_harvest_offset_h")
        )
        life_errors: list[tuple[float, float]] = []

        def life_gap(batch: Batch, true_c: float, believed_c: float) -> float:
            """|estimated - true| remaining life (h) for one batch right now."""
            crop_now = self.crops[batch.crop]
            true_life = shelflife.remaining_life_h(
                batch.damage, crop_now, true_c, self.life_scale
            )
            est_life = shelflife.remaining_life_h(
                batch.belief, crop_now, believed_c, self.life_scale
            )
            return abs(est_life - true_life)

        def log(
            t_h: float,
            kind: str,
            batch_id: str = "",
            crop: str = "",
            zone_id: str = "",
            kg: float = 0.0,
            kwh: float = 0.0,
            cost: float = 0.0,
            period: str = "",
            stages_on: int = 0,
            detail: str = "",
            temp_c: float = math.nan,
        ) -> None:
            events.append(
                (t_h, kind, batch_id, crop, zone_id, kg, kwh, cost, period, stages_on, detail, temp_c)
            )

        # Ready state at t = start_hour: the Live Room registers receipts here.
        yield -1, state.t_h, state, events

        for tick in range(self.n_ticks):
            t_h = self.start_hour + tick * dt_h
            state.t_h = t_h
            hour = t_h % 24.0
            outside_c = thermal.outside_temperature(t_h, self.config, self.scenario.hot_offset_c)
            outage = self.scenario.is_outage(t_h)
            multiplier = self.scenario.arrival_multiplier(t_h)

            # 1. arrivals -------------------------------------------------
            count = int(rngs["arrivals"].poisson(self.arrival_rate_per_h * multiplier * dt_h))
            new_batches: list[Batch] = []
            for _ in range(count):
                batch_counter += 1
                crop_index = int(
                    rngs["arrivals"].choice(len(self.crop_names), p=self.supply_probs)
                )
                crop_name = self.crop_names[crop_index]
                kg = float(rngs["arrivals"].uniform(kg_min, kg_max))
                ripeness = 1 + int(rngs["arrivals"].choice(3, p=self.ripeness_probs))
                crop_obj = self.crops[crop_name]
                damage = shelflife.initial_damage(ripeness, self.ripeness_damage)
                record_known = True
                harvest_offset_h = 0.0
                ripeness_est: int | None = None
                if missing_records:
                    # Scenario G: the true harvest time exists and the physics uses
                    # it, whatever the stock record says. Life spent between harvest
                    # and arrival is spent at the crop's reference temperature.
                    harvest_offset_h = float(
                        rngs["records"].uniform(0.0, harvest_age_max_h)
                    )
                    damage += harvest_offset_h / shelflife.life_h(
                        crop_obj, crop_obj.ref_temp_c, self.life_scale
                    )
                    record_known = float(rngs["records"].random()) >= missing_fraction
                if record_known:
                    damage_est = damage
                else:
                    # What the operator writes down instead: optimistic for the
                    # policies without handling, conservative for P4 (WP5).
                    if policy.records == "conservative":
                        ripeness_est = conservative_ripeness
                        assumed_offset_h = conservative_offset_h
                    else:
                        ripeness_est = naive_ripeness
                        assumed_offset_h = naive_offset_h
                    damage_est = shelflife.initial_damage(
                        int(ripeness_est), self.ripeness_damage
                    ) + assumed_offset_h / shelflife.life_h(
                        crop_obj, crop_obj.ref_temp_c, self.life_scale
                    )
                batch = Batch(
                    id=f"B{batch_counter:05d}",
                    crop=crop_name,
                    kg=kg,
                    arrival_h=t_h,
                    ripeness=ripeness,
                    damage=damage,
                    damage_est=damage_est,
                    record_known=record_known,
                    harvest_offset_h=harvest_offset_h,
                    ripeness_est=ripeness_est,
                )
                state.batches[batch.id] = batch
                new_batches.append(batch)
                log(
                    t_h,
                    "arrival",
                    batch.id,
                    crop_name,
                    kg=kg,
                    detail=(
                        f"ripeness {ripeness}"
                        if record_known
                        else f"ripeness {ripeness} (stock record missing)"
                    ),
                )

            # 2. slotting: waiting batches first, then the new arrivals ---
            waiting = sorted(
                (b for b in state.batches.values() if b.status == "staged"),
                key=lambda b: (b.arrival_h, b.id),
            )
            for batch in waiting + new_batches:
                slot_id, reason = slotter(state, batch)
                if slot_id is None:
                    if batch.status != "staged":
                        log(t_h, "staged", batch.id, batch.crop, detail=reason)
                    batch.status = "staged"
                else:
                    batch.slot_id = slot_id
                    batch.status = "stored"
                    log(t_h, "slot", batch.id, batch.crop, slot_id, detail=reason)

            # 2b. instrumentation: sample, then decide what a controller may use
            if sensors_on:
                readings = sensor_suite.step(
                    t_h,
                    {zone_id: zone.temp_c for zone_id, zone in zones.items()},
                    rngs["sensors"],
                )
                for zone_id, zone in zones.items():
                    row = readings[zone_id]
                    zone.sensor_stale_h = row.stale_h
                    capacity_now = zone.thermal_capacity_j_per_k + (
                        thermal.product_thermal_capacity_j_per_k(
                            self.config, state.resident_batches(zone_id)
                        )
                        if product_mass_on
                        else 0.0
                    )
                    if validator is not None:
                        verdict = validator.step(
                            zone, row, outside_c, zone.stages_on, capacity_now
                        )
                        zone.sensor_c = verdict.control_c
                        zone.sensor_status = verdict.status
                        zone.sensor_margin_c = verdict.margin_c
                        if verdict.newly_flagged:
                            log(
                                t_h,
                                "sensor_flag",
                                zone_id=zone_id,
                                kg=verdict.age_h,
                                detail="+".join(verdict.checks) or "sensor not trusted",
                            )
                        control_c = verdict.control_c
                        status = verdict.status
                    else:
                        # Naive handling: hold the last valid value on a dropout
                        # (a plain thermostat), let a stuck reading and spikes
                        # pass straight through to the controller.
                        control_c = row.last_valid if row.reading is None else row.reading
                        zone.sensor_c = control_c
                        zone.sensor_status = "RAW" if row.fault_kind else "OK"
                        zone.sensor_margin_c = 0.0
                        status = zone.sensor_status
                    sensor_rows.append(
                        (
                            t_h,
                            zone_id,
                            zone.temp_c,
                            math.nan if row.reading is None else float(row.reading),
                            float(control_c),
                            status,
                            row.fault_kind,
                        )
                    )
                for fault in sensor_suite.faults:
                    if fault.start_h <= t_h < fault.start_h + dt_h:
                        log(
                            t_h,
                            "fault",
                            zone_id=fault.zone_id,
                            detail=f"{fault.kind} until {fault.end_h:.2f} h",
                        )

            # 3. cooling decision ---------------------------------------
            requested: dict[str, int] = {}
            for zone_id, zone in zones.items():
                fired, reason = agents.safety_override(state, zone)
                if fired:
                    requested[zone_id] = zone.n_stages
                    if zone_id not in overrides_firing:
                        log(t_h, "override", zone_id=zone_id, detail=reason)
                        overrides_firing.add(zone_id)
                else:
                    overrides_firing.discard(zone_id)
                    if outage:
                        requested[zone_id] = 0
                        if not outage_logged:
                            log(t_h, "outage", zone_id=zone_id, detail="compressor unavailable")
                    else:
                        requested[zone_id] = int(cooler(state, zone))
            if outage and not outage_logged:
                outage_logged = True
            if not outage:
                outage_logged = False

            for zone_id, zone in zones.items():
                crop_mins, _ = state.resident_crop_bands(zone_id)
                floor = thermal.hard_floor_c(zone.band_min_c, crop_mins)
                stages = max(0, min(requested[zone_id], zone.n_stages))
                if zone.temp_c <= floor:
                    stages = 0
                if stages != zone.stages_on:
                    log(
                        t_h,
                        "stage_change",
                        zone_id=zone_id,
                        stages_on=stages,
                        detail=f"{zone.stages_on}->{stages}",
                    )
                zone.stages_on = stages

            # 4. physics and energy -------------------------------------
            for zone_id, zone in zones.items():
                q_cool_w = thermal.q_cool(zone.stage_capacities_w, zone.stages_on)
                cop_value = thermal.cop(outside_c, self.config)
                power_w = thermal.electrical_power_w(q_cool_w, cop_value)
                kwh = thermal.energy_kwh(power_w, self.dt_s)
                period = thermal.tariff_period(hour, self.config)
                price = thermal.price_lkr_per_kwh(hour, self.config, self.scenario.tariff_case)
                log(
                    t_h,
                    "energy",
                    zone_id=zone_id,
                    kwh=kwh,
                    cost=kwh * price,
                    period=period,
                    stages_on=zone.stages_on,
                )
                openings = int(rngs["doors"].poisson(zone.door_openings_per_h * dt_h))
                # WP7: the stored produce carries its own heat capacity, so the v2
                # room capacity is a lower bound. Flag off adds exactly 0.0.
                capacity_j_per_k = zone.thermal_capacity_j_per_k + (
                    thermal.product_thermal_capacity_j_per_k(
                        self.config, state.resident_batches(zone_id)
                    )
                    if product_mass_on
                    else 0.0
                )
                temp = zone.temp_c
                if openings:
                    temp = thermal.add_door_heat(
                        temp, openings * zone.door_heat_j, capacity_j_per_k
                    )
                new_temp = thermal.zone_temperature_step(
                    temp_c=temp,
                    dt_s=self.dt_s,
                    outside_c=outside_c,
                    ua_w_per_k=zone.ua_w_per_k,
                    thermal_capacity_j_per_k=capacity_j_per_k,
                    q_load_w=zone.product_heat_w,
                    q_cool_w=q_cool_w,
                )
                if q_cool_w > 0:
                    # Hard safety floor: cooling stops at the crop floor, so a
                    # one-tick overshoot may not take the room below it.
                    crop_mins, _ = state.resident_crop_bands(zone_id)
                    new_temp = max(
                        new_temp, thermal.hard_floor_c(zone.band_min_c, crop_mins)
                    )
                zone.temp_c = new_temp
                log(t_h, "temperature", zone_id=zone_id, temp_c=zone.temp_c)

            for batch in state.batches.values():
                if batch.status == "stored" and batch.slot_id is not None:
                    zone_id = state.slots[batch.slot_id].zone_id
                    temperature = zones[zone_id].temp_c
                    believed_c = zones[zone_id].sensed_c
                elif batch.status == "staged":
                    temperature = outside_c
                    believed_c = outside_c
                else:
                    continue
                crop_now = self.crops[batch.crop]
                if bool(self.config.get("v4.oracle_loss.enabled")):
                    # Oracle: every batch experiences its crop's band floor from
                    # arrival, whatever room or staging lane it is in.
                    temperature = float(crop_now.safe_min_c)
                    believed_c = temperature
                # Truth drives every KPI; the belief drives every decision (WP2).
                batch.damage += shelflife.damage_increment(
                    crop_now, temperature, dt_h, self.life_scale
                ) * shelflife.chilling_damage_factor(
                    crop_now, temperature, self.config
                )
                believed_base = batch.damage if batch.damage_est is None else batch.damage_est
                batch.damage_est = believed_base + shelflife.damage_increment(
                    crop_now, believed_c, dt_h, self.life_scale
                ) * shelflife.chilling_damage_factor(crop_now, believed_c, self.config)

            # 4b. scenario G: an operator may correct a missing record after 24 h
            if missing_records:
                for batch in list(state.batches.values()):
                    due = batch.arrival_h + correction_delay_h
                    if (
                        not batch.record_known
                        and not batch.record_corrected
                        and due <= t_h < due + dt_h
                    ):
                        if float(rngs["records"].random()) < correction_fraction:
                            batch.record_corrected = True
                            batch.record_known = True
                            batch.damage_est = batch.damage
                            batch.ripeness_est = batch.ripeness
                            log(
                                t_h,
                                "record_corrected",
                                batch.id,
                                batch.crop,
                                kg=batch.kg,
                                detail="operator corrected the missing record",
                            )

            # 5. dispatch -----------------------------------------------
            order_count = int(rngs["orders"].poisson(self.order_rate_per_h * dt_h))
            for _ in range(order_count):
                order_counter += 1
                crop_index = int(rngs["orders"].choice(len(self.crop_names), p=self.demand_probs))
                kg = float(rngs["orders"].uniform(order_kg_min, order_kg_max))
                deadline = t_h + float(rngs["orders"].uniform(deadline_min, deadline_max))
                state.orders.append(
                    Order(
                        id=f"O{order_counter:05d}",
                        crop=self.crop_names[crop_index],
                        kg=kg,
                        arrival_h=t_h,
                        deadline_h=deadline,
                    )
                )
                # Audit instrumentation only: demand is not otherwise in the log.
                # KPI computation ignores this event type, so no number moves.
                log(t_h, "order", crop=self.crop_names[crop_index], kg=kg, detail=f"O{order_counter:05d}")

            carried: list[Order] = []
            for order in state.open_orders():
                dispatch_count += 1
                _fifo_plan = slotting.pick_order_fifo(state, order)
                _fefo_plan = slotting.pick_order_fefo(state, order)
                if _fifo_plan and _fefo_plan and _fifo_plan[0][0] != _fefo_plan[0][0]:
                    fefo_fifo_disagreements += 1
                plan = picker(state, order)
                shipped = 0.0
                for batch_id, kg in plan:
                    batch = state.batches.get(batch_id)
                    if batch is None or batch.kg <= 0:
                        continue
                    take = min(kg, batch.kg)
                    if take <= 0:
                        continue
                    batch.kg -= take
                    shipped += take
                    log(
                        t_h,
                        "pick",
                        batch_id,
                        batch.crop,
                        batch.slot_id or "",
                        kg=take,
                        detail=f"order {order.id}",
                    )
                    # H-G1: every shipped kg carries its own life-estimate gap, so
                    # the comparison covers dispatched stock, not survivors only.
                    pick_zone = state.slots[batch.slot_id].zone_id if batch.slot_id else ""
                    pick_true = zones[pick_zone].temp_c if pick_zone else float(outside_c)
                    pick_believed = (
                        zones[pick_zone].sensed_c if pick_zone else float(outside_c)
                    )
                    life_errors.append(
                        (take, life_gap(batch, pick_true, pick_believed))
                    )
                    if batch.kg <= 1e-9:
                        del state.batches[batch_id]
                order.kg -= shipped
                if order.kg <= 1e-9:
                    continue
                if t_h >= order.deadline_h:
                    log(
                        t_h,
                        "order_expired",
                        crop=order.crop,
                        kg=order.kg,
                        detail=f"deadline {order.deadline_h:.2f} h missed",
                    )
                    continue
                carried.append(order)
            state.orders = carried

            # 6. spoilage ------------------------------------------------
            for batch in list(state.batches.values()):
                if batch.damage >= 1.0:
                    log(
                        t_h,
                        "spoil",
                        batch.id,
                        batch.crop,
                        batch.slot_id or "",
                        kg=batch.kg,
                        detail=f"damage {batch.damage:.3f}",
                    )
                    spoil_zone = state.slots[batch.slot_id].zone_id if batch.slot_id else ""
                    spoil_true = zones[spoil_zone].temp_c if spoil_zone else float(outside_c)
                    spoil_believed = (
                        zones[spoil_zone].sensed_c if spoil_zone else float(outside_c)
                    )
                    life_errors.append(
                        (float(batch.kg), life_gap(batch, spoil_true, spoil_believed))
                    )
                    del state.batches[batch.id]

            # guardrail: batch-hours outside the crop safe band -----------
            staged_count = sum(1 for b in state.batches.values() if b.status == "staged")
            for zone_id, zone in zones.items():
                out_of_band = staged_count
                for batch in state.resident_batches(zone_id):
                    crop = self.crops[batch.crop]
                    if not (crop.safe_min_c <= zone.temp_c <= crop.safe_max_c):
                        out_of_band += 1
                if out_of_band:
                    log(
                        t_h,
                        "band_exposure",
                        zone_id=zone_id,
                        kg=out_of_band * dt_h,
                        detail=f"{out_of_band} batch(es) out of band",
                    )

            yield tick, t_h, state, events

        final_batches = []
        for batch in sorted(state.batches.values(), key=lambda item: item.id):
            zone_id = state.slots[batch.slot_id].zone_id if batch.slot_id else ""
            true_c = zones[zone_id].temp_c if zone_id else float(outside_c)
            believed_c = zones[zone_id].sensed_c if zone_id else float(outside_c)
            # H-G1's second leg: how far the system's life estimate sits from truth.
            life_errors.append((float(batch.kg), life_gap(batch, true_c, believed_c)))
            final_batches.append(
                {
                    "id": batch.id,
                    "crop": batch.crop,
                    "kg": batch.kg,
                    "damage": batch.damage,
                    "damage_est": batch.belief,
                    "arrival_h": batch.arrival_h,
                    "ripeness": batch.ripeness,
                    "ripeness_est": batch.believed_ripeness,
                    "record_known": batch.record_known,
                    "remaining_life_frac": shelflife.remaining_life_fraction(batch.damage),
                    "slot_id": batch.slot_id or "",
                    "status": batch.status,
                    "zone_id": zone_id,
                }
            )
        kpi_values = kpis.compute_kpis(events)
        weighted_kg = sum(kg for kg, _ in life_errors)
        kpi_values["life_error_h"] = (
            sum(kg * error for kg, error in life_errors) / weighted_kg
            if weighted_kg > 0
            else 0.0
        )
        return RunResult(
            scenario=self.scenario.name,
            policy=policy_key,
            seed=int(seed),
            config_hash=self.config_hash,
            kpis_values=kpi_values,
            events=events,
            final_batches=final_batches,
            final_temps={zone_id: zone.temp_c for zone_id, zone in zones.items()},
            fefo_fifo_disagreements=fefo_fifo_disagreements,
            dispatch_count=dispatch_count,
            sensor_faults=tuple(
                (fault.kind, fault.zone_id, fault.start_h, fault.end_h)
                for fault in sensor_suite.faults
            ),
            sensor_rows=sensor_rows,
        )


def simulate(
    config: Config,
    scenario: Scenario,
    policy_keys: tuple[str, ...] = policies.POLICY_ORDER,
    seeds: list[int] | None = None,
) -> list[RunResult]:
    """Run several policies on identical seeds and return every run."""
    simulator = Simulator(config, scenario)
    result: list[RunResult] = []
    chosen_seeds = seeds if seeds is not None else list(config.get("sim.seeds"))
    for policy_key in policy_keys:
        for seed in chosen_seeds:
            result.append(simulator.run(policy_key, int(seed)))
    return result


def mean_kpis(results: list[RunResult]) -> dict[str, dict[str, float]]:
    """Mean KPI values per policy (simple means, intervals live in experiments)."""
    grouped: dict[str, list[dict[str, float]]] = {}
    for run in results:
        grouped.setdefault(run.policy, []).append(run.kpis)
    return {
        policy_key: {
            name: float(np.mean([values[name] for values in grouped_values]))
            for name in kpis.KPI_NAMES
        }
        for policy_key, grouped_values in grouped.items()
    }
