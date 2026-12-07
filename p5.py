"""P5: a receding-horizon cooling scheduler (v4 design iteration).

Every hour it evaluates a 24 h plan for each zone from the same thermal model the
engine uses, the known tariff periods and the forecast outside temperature. It
searches a grid of constant room targets and keeps the cheapest plan whose
simulated temperature stays inside

    [band floor + margin + sensor margin, band ceiling - 0.3 C - sensor margin].

It executes only the first hour, then replans. The sensor margin is the one the
validation layer publishes while a reading is not trusted. No result is used to
choose the target: the objective is predicted cost only.
"""

from __future__ import annotations

import math

import numpy as np

import thermal
from model import State, Zone


def _bounds(state: State, zone: Zone) -> tuple[float, float]:
    mins, maxs = state.resident_crop_bands(zone.id)
    floor = thermal.hard_floor_c(zone.band_min_c, mins)
    ceiling = thermal.hard_ceiling_c(zone.band_max_c, maxs)
    margin = float(state.config.get("v4.p5.margin_c")) + float(zone.sensor_margin_c)
    top_margin = float(state.config.get("v4.p5.ceiling_margin_c")) + float(
        zone.sensor_margin_c
    )
    low = floor + margin
    high = ceiling - top_margin
    if high <= low:
        centre = 0.5 * (floor + ceiling)
        low, high = centre - 0.05, centre + 0.05
    return low, high


def _plan_cost(
    state: State,
    zone: Zone,
    target: float,
    low: float,
    high: float,
) -> tuple[float, float]:
    """(predicted cost, worst violation) for a constant target over the horizon."""
    config = state.config
    dt_h = float(config.get("sim.tick_h"))
    steps = int(round(float(config.get("v4.p5.horizon_h")) / dt_h))
    outside_offset = float(getattr(state, "hot_offset_c", 0.0))
    capacity = zone.thermal_capacity_j_per_k + thermal.product_thermal_capacity_j_per_k(
        config, state.resident_batches(zone.id)
    )
    load_w = zone.product_heat_w + zone.door_openings_per_h * zone.door_heat_j / 3600.0
    stages = zone.stages_on
    temp = zone.temp_c
    cost = 0.0
    violation = 0.0
    for step in range(steps):
        t_h = state.t_h + step * dt_h
        outside_c = thermal.outside_temperature(t_h, config, outside_offset)
        q_cool_w = thermal.q_cool(zone.stage_capacities_w, stages)
        temp = thermal.zone_temperature_step(
            temp_c=temp,
            dt_s=dt_h * 3600.0,
            outside_c=outside_c,
            ua_w_per_k=zone.ua_w_per_k,
            thermal_capacity_j_per_k=capacity,
            q_load_w=load_w,
            q_cool_w=q_cool_w,
        )
        if temp < low:
            violation += low - temp
        elif temp > high:
            violation += temp - high
        cop = thermal.cop(outside_c, config)
        power_w = thermal.electrical_power_w(q_cool_w, cop)
        price = thermal.price_lkr_per_kwh(t_h % 24.0, config, state.tariff_case)
        cost += power_w * dt_h / 1000.0 * price
        if temp >= target + zone.hysteresis_c:
            stages = zone.n_stages
        elif temp <= target:
            stages = 0
        else:
            stages = min(stages, zone.n_stages)
    return cost, violation


def target_for(state: State, zone: Zone) -> float:
    """The current hour's planned target, cached on the state object."""
    replan_h = float(state.config.get("v4.p5.replan_h"))
    key_hour = int(math.floor(state.t_h / replan_h))
    cache = getattr(state, "_p5_cache", None)
    if cache is None:
        cache = {}
        state._p5_cache = cache
    key = (zone.id, key_hour)
    if key in cache:
        return float(cache[key])

    low, high = _bounds(state, zone)
    step = float(state.config.get("v4.p5.target_step_c"))
    candidates = list(np.arange(low, high + 1e-9, step))
    if not candidates:
        candidates = [0.5 * (low + high)]
    best_target = candidates[0]
    best: tuple[float, float] | None = None
    for target in candidates:
        cost, violation = _plan_cost(state, zone, float(target), low, high)
        rank = (violation, cost)
        if best is None or rank < best:
            best = rank
            best_target = float(target)
    cache[key] = best_target
    return best_target


def cool_lookahead(state: State, zone: Zone) -> int:
    """P5's cooling function: thermostat on the planned target."""
    mins, _ = state.resident_crop_bands(zone.id)
    floor = thermal.hard_floor_c(zone.band_min_c, mins)
    if zone.sensed_c <= floor:
        return 0
    target = target_for(state, zone)
    if zone.sensed_c >= target + zone.hysteresis_c:
        return zone.n_stages
    if zone.sensed_c <= target:
        return 0
    return min(zone.stages_on, zone.n_stages)
