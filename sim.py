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
import slotting
import thermal
from crops import Crop, load_crops
from crops import life_scale as load_life_scale
from model import Batch, Order, Slot, State, Zone
from params import Config
from scenarios import Scenario
import shelflife


def make_rngs(seed: int) -> dict[str, np.random.Generator]:
    """Three independent streams from one seed: arrivals, doors, orders."""
    sequence = np.random.SeedSequence(int(seed))
    arrival_seq, door_seq, order_seq = sequence.spawn(3)
    return {
        "arrivals": np.random.default_rng(arrival_seq),
        "doors": np.random.default_rng(door_seq),
        "orders": np.random.default_rng(order_seq),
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
        self.ripeness_probs = np.array(
            [float(v) for v in config.get("arrivals.ripeness_probs")], dtype=float
        )
        self.ripeness_probs = self.ripeness_probs / self.ripeness_probs.sum()
        self.zones, self.slots, self.adjacency = self._build_network()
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
        self, policy_key: str, seed: int, realised: dict[str, float] | None = None
    ):
        """The same tick loop, yielded one step at a time (the Live Room page).

        Each item is ``(tick, t_h, state, events)``. ``tick`` is -1 for the ready
        state before any tick has been applied, then the tick index that has just
        been completed. ``events`` is the growing log the run itself uses, so a
        caller sees exactly the rows the KPIs are computed from.
        """
        means = self.zone_means(seed) if realised is None else realised
        return self._loop(policy_key, seed, means)

    def _loop(
        self, policy_key: str, seed: int, realised: dict[str, float] | None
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
                batch = Batch(
                    id=f"B{batch_counter:05d}",
                    crop=crop_name,
                    kg=kg,
                    arrival_h=t_h,
                    ripeness=ripeness,
                    damage=shelflife.initial_damage(ripeness, self.ripeness_damage),
                )
                state.batches[batch.id] = batch
                new_batches.append(batch)
                log(t_h, "arrival", batch.id, crop_name, kg=kg, detail=f"ripeness {ripeness}")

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
                temp = zone.temp_c
                if openings:
                    temp = thermal.add_door_heat(
                        temp, openings * zone.door_heat_j, zone.thermal_capacity_j_per_k
                    )
                new_temp = thermal.zone_temperature_step(
                    temp_c=temp,
                    dt_s=self.dt_s,
                    outside_c=outside_c,
                    ua_w_per_k=zone.ua_w_per_k,
                    thermal_capacity_j_per_k=zone.thermal_capacity_j_per_k,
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
                elif batch.status == "staged":
                    temperature = outside_c
                else:
                    continue
                batch.damage += shelflife.damage_increment(
                    self.crops[batch.crop], temperature, dt_h, self.life_scale
                ) * shelflife.chilling_damage_factor(
                    self.crops[batch.crop], temperature, self.config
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
            final_batches.append(
                {
                    "id": batch.id,
                    "crop": batch.crop,
                    "kg": batch.kg,
                    "damage": batch.damage,
                    "arrival_h": batch.arrival_h,
                    "ripeness": batch.ripeness,
                    "remaining_life_frac": shelflife.remaining_life_fraction(batch.damage),
                    "slot_id": batch.slot_id or "",
                    "status": batch.status,
                    "zone_id": zone_id,
                }
            )
        return RunResult(
            scenario=self.scenario.name,
            policy=policy_key,
            seed=int(seed),
            config_hash=self.config_hash,
            kpis_values=kpis.compute_kpis(events),
            events=events,
            final_batches=final_batches,
            final_temps={zone_id: zone.temp_c for zone_id, zone in zones.items()},
            fefo_fifo_disagreements=fefo_fifo_disagreements,
            dispatch_count=dispatch_count,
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
