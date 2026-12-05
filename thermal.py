"""Thermal and energy engine: one lumped zone model, tariff periods and COP.

C dT/dt = Q_load + UA (T_out - T) - Q_cool        Round 1 proposal, section 3
Power = Q_cool / COP(T_out); COP falls linearly with outside temperature
Cost  = kWh * price(t) * price_day
"""

from __future__ import annotations

import math

from params import Config

DAY = "day"
PEAK = "peak"
OFFPEAK = "offpeak"


def tariff_period(hour_of_day: float, config: Config) -> str:
    """PUCSL periods: peak 18:30-22:30, day 05:30-18:30, off-peak the rest."""
    hour = float(hour_of_day) % 24.0
    peak_start = float(config.get("tariff.peak_start_h"))
    peak_end = float(config.get("tariff.peak_end_h"))
    day_start = float(config.get("tariff.day_start_h"))
    if peak_start <= hour < peak_end:
        return PEAK
    if day_start <= hour < peak_start:
        return DAY
    return OFFPEAK


def tariff_factor(hour_of_day: float, config: Config, tariff_case: str) -> float:
    """pi(t) = price(t) / price_day; base 1:1.2:0.5, stress 1:2:0.5."""
    period = tariff_period(hour_of_day, config)
    if tariff_case == "flat":
        # Scenario A uses a flat tariff, so the tariff factor is always 1.
        return 1.0
    if tariff_case == "stress":
        ratio = {
            DAY: float(config.get("tariff.ratio_day")),
            PEAK: float(config.get("tariff.ratio_peak_stress")),
            OFFPEAK: float(config.get("tariff.ratio_offpeak")),
        }[period]
    else:
        ratio = {
            DAY: float(config.get("tariff.ratio_day")),
            PEAK: float(config.get("tariff.ratio_peak")),
            OFFPEAK: float(config.get("tariff.ratio_offpeak")),
        }[period]
    return ratio


def price_lkr_per_kwh(hour_of_day: float, config: Config, tariff_case: str) -> float:
    """Electricity price in LKR/kWh at this clock hour."""
    return float(config.get("tariff.price_day_lkr_per_kwh")) * tariff_factor(
        hour_of_day, config, tariff_case
    )


def cop(outside_c: float, config: Config) -> float:
    """Compressor COP falls linearly with outside temperature (ASSUMPTION)."""
    ref_cop = float(config.get("thermal.cop_ref"))
    ref_temp = float(config.get("thermal.cop_ref_temp_c"))
    slope = float(config.get("thermal.cop_slope_per_k"))
    floor = float(config.get("thermal.cop_min"))
    return max(floor, ref_cop - slope * (float(outside_c) - ref_temp))


def outside_temperature(hour_abs: float, config: Config, hot_spell_offset_c: float = 0.0) -> float:
    """Diurnal outside air temperature for Colombo-style weather (ASSUMPTION)."""
    mean = float(config.get("weather.mean_c"))
    amplitude = float(config.get("weather.amplitude_c"))
    peak_hour = float(config.get("weather.peak_hour"))
    hour = float(hour_abs) % 24.0
    return mean + amplitude * math.sin(2.0 * math.pi * (hour - peak_hour) / 24.0 + math.pi / 2.0) + (
        hot_spell_offset_c
    )


def zone_thermal_capacity(config: Config, zone_section: dict) -> float:
    return float(zone_section["thermal_capacity_j_per_k"]["value"])


def zone_ua(config: Config, zone_section: dict) -> float:
    return float(zone_section["ua_w_per_k"]["value"])


def stage_capacities(config: Config, zone_section: dict) -> list[float]:
    return [float(v) for v in zone_section["stage_capacities_w"]["value"]]


def q_cool(stage_capacities_w: list[float], n_stages_on: int) -> float:
    """Cooling power delivered by the first ``n_stages_on`` stages."""
    n = max(0, min(int(n_stages_on), len(stage_capacities_w)))
    return float(sum(stage_capacities_w[:n]))


def zone_temperature_step(
    *,
    temp_c: float,
    dt_s: float,
    outside_c: float,
    ua_w_per_k: float,
    thermal_capacity_j_per_k: float,
    q_load_w: float,
    q_cool_w: float,
) -> float:
    """Exact integration of a first-order zone: T -> T_inf + (T - T_inf) e^(-dt/tau).

    The analytic solution is used deliberately: with a 15-minute tick and an 8-hour
    room time constant the explicit Euler step would be stable, but the analytic
    form stays exact for any tick and never overshoots the asymptote.
    """
    if thermal_capacity_j_per_k <= 0:
        raise ValueError("thermal capacity must be positive")
    tau_s = thermal_capacity_j_per_k / ua_w_per_k if ua_w_per_k > 0 else math.inf
    t_inf = outside_c + (q_load_w - q_cool_w) / ua_w_per_k if ua_w_per_k > 0 else outside_c
    if math.isinf(tau_s):
        return temp_c + (q_load_w - q_cool_w) * dt_s / thermal_capacity_j_per_k
    decay = math.exp(-dt_s / tau_s)
    return t_inf + (temp_c - t_inf) * decay


def add_door_heat(temp_c: float, heat_j: float, thermal_capacity_j_per_k: float) -> float:
    """A door opening injects ``heat_j`` (an impulse) straight into the zone."""
    return temp_c + heat_j / thermal_capacity_j_per_k


def electrical_power_w(q_cool_w: float, cop_value: float) -> float:
    """Compressor electrical draw for the cooling delivered."""
    return q_cool_w / max(cop_value, 1e-6)


def energy_kwh(power_w: float, dt_s: float) -> float:
    return power_w * dt_s / 3.6e6


def product_thermal_capacity_j_per_k(config: Config, batches) -> float:
    """WP7: heat capacity of the stored produce itself, sum(kg x c_p).

    Adding this to the room capacity makes the v2 value a lower bound (the empty
    room). Specific heats are SOURCE values from config.yaml (ASHRAE Table 3,
    specific heat above freezing, plus one tropical-fruit reference for papaya).
    Flag off returns 0.0, so v2 is untouched.
    """
    if not bool(config.get("v3.product_thermal_mass.enabled")):
        return 0.0
    total = 0.0
    for batch in batches:
        cp = float(config.get(f"v3.product_thermal_mass.{batch.crop}_cp"))
        total += max(0.0, float(batch.kg)) * cp * 1000.0
    return total


def hard_floor_c(band_min_c: float, crop_safe_mins: list[float]) -> float:
    """Never cool a zone below this: its band floor, raised by resident crops."""
    return max([float(band_min_c)] + [float(v) for v in crop_safe_mins])


def hard_ceiling_c(band_max_c: float, crop_safe_maxs: list[float]) -> float:
    """Never deliberately coast above this: its band top, lowered by resident crops."""
    if not crop_safe_maxs:
        return float(band_max_c)
    return min([float(band_max_c)] + [float(v) for v in crop_safe_maxs])
