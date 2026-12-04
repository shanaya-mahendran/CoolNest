"""Scenario generators: the same engine, different exogenous conditions.

A  representative warehouse        flat tariff (tariff factor is always 1)
B  small shared room               time-of-use tariff, base case
B-stress  the same room            time-of-use tariff, stress case
C  demand peak                     arrivals doubled for three days
D  power interruption             four-hour outage over the evening peak
E  hot spell                       outside temperature raised by an offset
F  combined stress                  C's arrival peak, E's hot spell and the
                                    stress tariff at the same time

All arrivals, door openings and weather are synthetic (ASSUMPTION) and generated
from the seed alone, so every policy sees identical exogenous inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from params import Config, ConfigError

SCENARIO_NAMES: tuple[str, ...] = ("A", "B", "B-stress", "C", "D", "E", "F")

SCENARIO_LABELS: dict[str, str] = {
    "A": "A representative warehouse (flat tariff)",
    "B": "B small shared room (base tariff)",
    "B-stress": "B small shared room (stress tariff)",
    "C": "C demand peak (arrivals doubled three days)",
    "D": "D power interruption (four-hour outage)",
    "E": "E hot spell (outside raised)",
    "F": "F combined stress (C + E + stress tariff)",
}


@dataclass(frozen=True)
class Scenario:
    name: str
    zone_set: str
    tariff_case: str
    hot_offset_c: float = 0.0
    outage_window_h: tuple[float, float] | None = None
    arrival_windows: tuple[tuple[float, float, float], ...] = ()
    supply_mix: dict[str, float] | None = None
    demand_mix: dict[str, float] | None = None

    def arrival_multiplier(self, t_h: float) -> float:
        multiplier = 1.0
        for start, end, factor in self.arrival_windows:
            if start <= float(t_h) < end:
                multiplier = factor
        return multiplier

    def is_outage(self, t_h: float) -> bool:
        window = self.outage_window_h
        return bool(window and window[0] <= float(t_h) < window[1])


def build_scenario(name: str, config: Config) -> Scenario:
    """Build one scenario from the tagged config; unknown names fail loudly."""
    key = str(name).strip()
    start = float(config.get("sim.start_hour"))
    day = 24.0
    hot = float(config.get("weather.hot_spell_offset_c"))
    if key == "A":
        return Scenario(name="A", zone_set="A", tariff_case="flat")
    if key in ("B", "B-stress"):
        supply = {str(k): float(v) for k, v in config.get("scenarios.B_supply_mix").items()}
        demand = {str(k): float(v) for k, v in config.get("scenarios.B_demand_mix").items()}
        return Scenario(
            name=key,
            zone_set="B",
            tariff_case="base" if key == "B" else "stress",
            supply_mix=supply,
            demand_mix=demand,
        )
    if key == "C":
        start_day = float(config.get("scenarios.C_start_day"))
        length = float(config.get("scenarios.C_days"))
        factor = float(config.get("scenarios.C_arrival_multiplier"))
        return Scenario(
            name="C",
            zone_set="A",
            tariff_case="flat",
            arrival_windows=((start + start_day * day, start + (start_day + length) * day, factor),),
        )
    if key == "D":
        outage_day = float(config.get("scenarios.D_day"))
        outage_start = start + outage_day * day + float(config.get("scenarios.D_start_h"))
        duration = float(config.get("scenarios.D_duration_h"))
        return Scenario(
            name="D",
            zone_set="A",
            tariff_case="flat",
            outage_window_h=(outage_start, outage_start + duration),
        )
    if key == "E":
        return Scenario(name="E", zone_set="A", tariff_case="flat", hot_offset_c=hot)
    if key == "F":
        # ASSUMPTION: F is the combined stress case (C + E + the stress tariff).
        # The Round 1 proposal fixes A-E; F overlays them and reuses their tagged
        # values, so no new number is introduced. See DECISIONS.md.
        start_day = float(config.get("scenarios.C_start_day"))
        length = float(config.get("scenarios.C_days"))
        factor = float(config.get("scenarios.C_arrival_multiplier"))
        return Scenario(
            name="F",
            zone_set="A",
            tariff_case="stress",
            hot_offset_c=hot,
            arrival_windows=(
                (start + start_day * day, start + (start_day + length) * day, factor),
            ),
        )
    raise ConfigError(f"unknown scenario {name!r}; expected one of {SCENARIO_NAMES}")
