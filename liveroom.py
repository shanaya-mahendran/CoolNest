"""Live Room session: the running engine, one tick at a time, with an operator.

The session drives :meth:`sim.Simulator.stream`, which is the same tick loop that
produces every result CSV: the same arrivals, door draws, weather, tariff, physics,
slotting function, picking function and event log. Nothing here re-implements a
rule; it only says *when* an operator may intervene between ticks:

* **Register a receipt** -- the predicted life and the suggested slot come from
  ``shelflife`` and the policy's own slotter, i.e. exactly what the engine would
  decide. Accepting stages the batch, and the engine slots it on the next tick.
* **Override the slot with a reason** -- the batch is placed where the operator
  says. That deliberately bypasses the hard filter, so the guardrail KPI counts
  the exposure it causes: an override is not free.
* **Enter a buyer order** -- the pick list is the engine's own picker plan, and
  the same picker ships it on the next dispatch tick.

Every decision is kept with its reason, so the session has an audit trail that is
separate from the simulator's event log (the KPIs never read it).
"""

from __future__ import annotations

from dataclasses import dataclass

import policies
import shelflife
import slotting
from model import Batch, Order
from params import Config
from scenarios import build_scenario
from sim import Simulator


@dataclass
class Receipt:
    """One receipt held by the operator: predicted life and the engine's slot."""

    id: str
    crop: str
    kg: float
    ripeness: int
    harvest_h: float
    damage: float
    predicted_life_h: float
    suggested_slot: str
    suggested_zone: str
    suggested_reason: str
    stage_temp_c: float
    status: str = "pending"  # pending | accepted | overridden
    slot_id: str = ""
    reason: str = ""

    @property
    def suggested_zone_name(self) -> str:
        return self.suggested_zone or "-"


@dataclass
class Decision:
    """One operator decision, with the reason and the numbers behind it."""

    t_h: float
    kind: str
    ref: str
    crop: str
    kg: float
    slot_id: str
    predicted_life_h: float
    reason: str

    def row(self) -> dict:
        return {
            "simulated hour": round(self.t_h, 2),
            "decision": self.kind,
            "reference": self.ref,
            "crop": self.crop,
            "quantity (kg)": round(self.kg, 1),
            "slot": self.slot_id or "-",
            "predicted life (h)": round(self.predicted_life_h, 1),
            "reason": self.reason,
        }


class LiveSession:
    """A stepped run of the real engine plus the operator decisions around it."""

    def __init__(
        self,
        config: Config,
        scenario_name: str,
        seed: int,
        policy_key: str,
        extra_faults: tuple = (),
    ) -> None:
        self.config = config
        # WP8: a fault the operator injects live. It is merged with the scenario's
        # own schedule inside the engine, so nothing else about the run changes.
        self.extra_faults = tuple(extra_faults)
        self.scenario_name = scenario_name
        self.seed = int(seed)
        self.policy_key = policy_key
        self.scenario = build_scenario(scenario_name, config)
        self.simulator = Simulator(config, self.scenario)
        self.crops = self.simulator.crops
        self.life_scale = self.simulator.life_scale
        self.ripeness_damage = [float(v) for v in config.get("life.ripeness_damage")]
        self.ambient_c = float(config.get("weather.mean_c"))
        policy = policies.get_policy(policy_key)
        self.slotter = policies.slotter_for(policy)
        self.picker = policies.picker_for(policy)
        self.total_ticks = self.simulator.n_ticks
        self.dt_h = self.simulator.dt_h

        self._stream = self.simulator.stream(
            policy_key, self.seed, extra_faults=self.extra_faults
        )
        self._tick, self.t_h, self.state, self.events = next(self._stream)
        self.finished = False
        # The RunResult the drained generator returns, kept when the clock ends so
        # the session can be checked against the one-shot run.
        self.result = None
        self.decisions: list[Decision] = []
        self._batches: dict[str, Batch] = {}
        self._orders: dict[str, Order] = {}
        self._batch_seq = 0
        self._order_seq = 0

    # -- clock ------------------------------------------------------------
    @property
    def tick(self) -> int:
        return self._tick

    @property
    def elapsed_h(self) -> float:
        """Hours simulated so far: the state is the end of the last tick."""
        return max(0, self._tick + 1) * self.dt_h

    @property
    def remaining_ticks(self) -> int:
        return max(0, self.total_ticks - self._tick - 1)

    def _advance(self) -> bool:
        """Apply one more tick; return False once the run has ended."""
        try:
            self._tick, self.t_h, self.state, self.events = next(self._stream)
        except StopIteration as stop:
            self.result = stop.value
            self.finished = True
            return False
        return True

    def step(self, n: int = 1) -> list[tuple]:
        """Advance ``n`` ticks and return the events those ticks produced."""
        start = len(self.events)
        for _ in range(max(0, int(n))):
            if self.finished or not self._advance():
                break
        if not self.finished and self._tick + 1 >= self.total_ticks:
            self._advance()
        return list(self.events[start:])

    def run_to_end(self) -> list[tuple]:
        return self.step(self.remaining_ticks)

    # -- read-outs --------------------------------------------------------
    def temperatures(self):
        """Zone temperature rows logged so far, as a DataFrame."""
        import pandas as pd

        rows = [
            (row[0], row[4], float(row[-1]))
            for row in self.events
            if row[1] == "temperature"
        ]
        return pd.DataFrame(rows, columns=["t_h", "zone_id", "temp_c"])

    def events_frame(self):
        import pandas as pd

        import kpis

        return pd.DataFrame(self.events, columns=kpis.EVENT_COLUMNS)

    def stored_batches(self) -> list[Batch]:
        return sorted(
            (
                batch
                for batch in self.state.batches.values()
                if batch.status == "stored" and batch.slot_id is not None
            ),
            key=lambda batch: batch.id,
        )

    def staged_batches(self) -> list[Batch]:
        return sorted(
            (batch for batch in self.state.batches.values() if batch.status == "staged"),
            key=lambda batch: batch.id,
        )

    def zone_rows(self) -> list[dict]:
        rows = []
        for zone_id in sorted(self.state.zones):
            zone = self.state.zones[zone_id]
            resident = self.state.resident_batches(zone_id)
            outside = sum(
                1
                for batch in resident
                if not (
                    self.crops[batch.crop].safe_min_c
                    <= zone.temp_c
                    <= self.crops[batch.crop].safe_max_c
                )
            )
            rows.append(
                {
                    "Zone": f"{zone_id} · {zone.name}",
                    "Band (°C)": f"{zone.band_min_c:.0f}-{zone.band_max_c:.0f}",
                    "Temperature (°C)": round(zone.temp_c, 2),
                    "Stages on": zone.stages_on,
                    "Batches": len(resident),
                    "Batches outside their crop band": outside,
                }
            )
        return rows

    def cost_so_far(self) -> float:
        return sum(row[7] for row in self.events if row[1] == "energy")

    def kwh_so_far(self) -> float:
        return sum(row[6] for row in self.events if row[1] == "energy")

    def overrides_so_far(self) -> int:
        return sum(1 for row in self.events if row[1] == "override")

    def spoiled_kg_so_far(self) -> float:
        return sum(row[5] for row in self.events if row[1] == "spoil")

    # -- predicted life ---------------------------------------------------
    def predicted_life(self, crop_name: str, ripeness: int, harvest_h: float, temp_c: float):
        """(remaining life in h, damage) for a receipt at ``temp_c``."""
        crop = self.crops[crop_name]
        damage = shelflife.initial_damage(int(ripeness), self.ripeness_damage)
        damage += shelflife.damage_increment(
            crop, self.ambient_c, float(harvest_h), self.life_scale
        )
        damage = min(0.999, damage)
        return (
            shelflife.remaining_life_h(damage, crop, float(temp_c), self.life_scale),
            damage,
        )

    # -- receipts ---------------------------------------------------------
    def register(
        self, crop_name: str, kg: float, ripeness: int, harvest_h: float
    ) -> Receipt:
        """Predict life and ask the policy's own slotter where the batch goes."""
        self._batch_seq += 1
        receipt_id = f"M{self._batch_seq:04d}"
        candidate = Batch(
            id=receipt_id,
            crop=crop_name,
            kg=float(kg),
            arrival_h=self.t_h,
            ripeness=int(ripeness),
            damage=shelflife.initial_damage(int(ripeness), self.ripeness_damage),
            status="staged",
        )
        slot_id, reason = self.slotter(self.state, candidate)
        if slot_id is None:
            stage_temp = self.ambient_c
            zone_id = ""
            life_h, damage = self.predicted_life(
                crop_name, ripeness, harvest_h, stage_temp
            )
        else:
            zone_id = self.state.slots[slot_id].zone_id
            stage_temp = self.state.zones[zone_id].temp_c
            life_h, damage = self.predicted_life(
                crop_name, ripeness, harvest_h, stage_temp
            )
        self._batches[receipt_id] = candidate
        return Receipt(
            id=receipt_id,
            crop=crop_name,
            kg=float(kg),
            ripeness=int(ripeness),
            harvest_h=float(harvest_h),
            damage=damage,
            predicted_life_h=life_h,
            suggested_slot=slot_id or "",
            suggested_zone=zone_id,
            suggested_reason=reason,
            stage_temp_c=stage_temp,
        )

    def _add(self, receipt: Receipt) -> None:
        batch = self._batches[receipt.id]
        batch.damage = receipt.damage
        self.state.batches[batch.id] = batch

    def accept(self, receipt: Receipt, reason: str = "suggested slot accepted") -> None:
        """Stage the batch: the engine's slotter places it on the next tick."""
        receipt.status = "accepted"
        receipt.slot_id = receipt.suggested_slot
        receipt.reason = reason
        self._add(receipt)
        self.decisions.append(
            Decision(
                t_h=self.t_h,
                kind="accept suggested slot",
                ref=receipt.id,
                crop=receipt.crop,
                kg=receipt.kg,
                slot_id=receipt.suggested_slot,
                predicted_life_h=receipt.predicted_life_h,
                reason=reason,
            )
        )

    def override(self, receipt: Receipt, slot_id: str, reason: str) -> None:
        """Place the batch where the operator says, and record why."""
        if not reason.strip():
            raise ValueError("an override needs a reason")
        zone = self.state.zones[self.state.slots[slot_id].zone_id]
        life_h, damage = self.predicted_life(
            receipt.crop, receipt.ripeness, receipt.harvest_h, zone.temp_c
        )
        receipt.status = "overridden"
        receipt.slot_id = slot_id
        receipt.reason = reason
        receipt.predicted_life_h = life_h
        receipt.damage = damage
        batch = self._batches[receipt.id]
        batch.slot_id = slot_id
        batch.status = "stored"
        self._add(receipt)
        self.decisions.append(
            Decision(
                t_h=self.t_h,
                kind="override slot",
                ref=receipt.id,
                crop=receipt.crop,
                kg=receipt.kg,
                slot_id=slot_id,
                predicted_life_h=life_h,
                reason=reason,
            )
        )

    def free_slot_ids(self) -> list[str]:
        """Every free slot: an override may put a batch anywhere."""
        return [slot.id for slot in self.state.free_slots()]

    def compatible_slot_ids(self, receipt: Receipt) -> list[str]:
        """Free slots that pass the engine's hard filter for this receipt."""
        candidate = Batch(
            id=receipt.id,
            crop=receipt.crop,
            kg=receipt.kg,
            arrival_h=self.t_h,
            ripeness=receipt.ripeness,
            damage=receipt.damage,
            status="staged",
        )
        return [
            slot.id for slot, _reason in slotting.compatible_slots(self.state, candidate)
        ]

    # -- buyer orders -----------------------------------------------------
    def preview_order(self, crop_name: str, kg: float, deadline_h: float):
        """The engine's pick list for a would-be order, without placing it."""
        order = Order(
            id="preview",
            crop=crop_name,
            kg=float(kg),
            arrival_h=self.t_h,
            deadline_h=self.t_h + float(deadline_h),
        )
        plan = self.picker(self.state, order)
        rows = []
        for batch_id, take in plan:
            batch = self.state.batches.get(batch_id)
            if batch is None:
                continue
            zone_id = (
                self.state.slots[batch.slot_id].zone_id if batch.slot_id else ""
            )
            temperature = (
                self.state.zones[zone_id].temp_c if zone_id else self.ambient_c
            )
            rows.append(
                {
                    "Batch": batch_id,
                    "Crop": batch.crop,
                    "Ship (kg)": round(take, 1),
                    "Slot": batch.slot_id or "staging",
                    "Zone": zone_id or "-",
                    "Temperature (°C)": round(temperature, 2),
                    "Remaining life": f"{100.0 * shelflife.remaining_life_fraction(batch.damage):.0f}%",
                }
            )
        covered = sum(row["Ship (kg)"] for row in rows)
        return rows, covered, order

    def place_order(self, crop_name: str, kg: float, deadline_h: float) -> Order:
        self._order_seq += 1
        order = Order(
            id=f"MO{self._order_seq:04d}",
            crop=crop_name,
            kg=float(kg),
            arrival_h=self.t_h,
            deadline_h=self.t_h + float(deadline_h),
        )
        self.state.orders.append(order)
        self._orders[order.id] = order
        plan = self.picker(self.state, order)
        self.decisions.append(
            Decision(
                t_h=self.t_h,
                kind="buyer order entered",
                ref=order.id,
                crop=crop_name,
                kg=float(kg),
                slot_id=",".join(batch_id for batch_id, _kg in plan)[:80],
                predicted_life_h=float("nan"),
                reason=f"deadline {order.deadline_h:.1f} h, {len(plan)} batch(es) planned",
            )
        )
        return order

    def manual_order_picks(self) -> list[dict]:
        """Pick lines the engine logged for orders this operator placed."""
        if not self._orders:
            return []
        prefixes = tuple(f"order {order_id}" for order_id in self._orders)
        rows = []
        for row in self.events:
            if row[1] != "pick":
                continue
            detail = str(row[10])
            if not detail.startswith(prefixes):
                continue
            rows.append(
                {
                    "hour": round(float(row[0]), 2),
                    "order": detail.replace("order ", ""),
                    "batch": row[2],
                    "crop": row[3],
                    "kg": round(float(row[5]), 1),
                    "slot": row[4] or "-",
                }
            )
        return rows

    def decision_frame(self):
        import pandas as pd

        return pd.DataFrame([decision.row() for decision in self.decisions])

    def summary(self) -> dict:
        stored = self.stored_batches()
        mean_life = (
            sum(shelflife.remaining_life_fraction(batch.damage) for batch in stored)
            / len(stored)
            if stored
            else 0.0
        )
        return {
            "stored": len(stored),
            "staged": len(self.staged_batches()),
            "mean_life": mean_life,
            "cost": self.cost_so_far(),
            "kwh": self.kwh_so_far(),
            "overrides": self.overrides_so_far(),
            "spoiled_kg": self.spoiled_kg_so_far(),
            "zone_mean_temp": (
                sum(zone.temp_c for zone in self.state.zones.values())
                / len(self.state.zones)
                if self.state.zones
                else 0.0
            ),
        }
