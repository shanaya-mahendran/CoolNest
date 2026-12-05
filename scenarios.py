"""Scenario generators: the same engine, different exogenous conditions.

A         representative warehouse        flat tariff (tariff factor is always 1)
B         small shared room               time-of-use tariff, base case
B-stress  the same room                   time-of-use tariff, stress case
C         demand peak                     arrivals doubled for three days
D         power interruption              four-hour outage over the evening peak
E         hot spell                        outside temperature raised by an offset
F         sensor faults                    layout A plus the WP1 sensor model and
                                           faults: 0.15 C noise, one dropout, one
                                           stuck window and one spike window per zone
G         missing stock records            10 % of arrivals have no harvest time and
                                           no ripeness (WP5)

v3 note: in v2, F was "combined stress" (C + E + stress tariff). The v3 brief
redefines F as the sensor-fault scenario, so the combined overlay is retired; its
three ingredients are each still covered by C, E and B-stress, and v2's F numbers
stay in results/v2/ labelled as the old definition.

All arrivals, door openings and weather are synthetic (ASSUMPTION) and generated
from the seed alone, so every policy sees identical exogenous inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from params import Config, ConfigError

SCENARIO_NAMES: tuple[str, ...] = ("A", "B", "B-stress", "C", "D", "E", "F", "G")

SCENARIO_LABELS: dict[str, str] = {
    "A": "A representative warehouse (flat tariff)",
    "B": "B small shared room (base tariff)",
    "B-stress": "B small shared room (stress tariff)",
    "C": "C demand peak (arrivals doubled three days)",
    "D": "D power interruption (four-hour outage)",
    "E": "E hot spell (outside raised)",
    "F": "F sensor faults (layout A, noise and faults)",
    "G": "G missing stock records (10% of arrivals)",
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
    # v3 (WP1/WP5). Zero noise and no faults is the frozen v2 behaviour.
    sensor_noise_c: float = 0.0
    sensor_faults: bool = False
    missing_records: bool = False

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
        # WP5: layout A plus the sensor model and faults of WP1. The noise sigma is
        # a config value (ASSUMPTION 0.15 C); A-E keep 0.0 so v2 is reproduced.
        return Scenario(
            name="F",
            zone_set="A",
            tariff_case="flat",
            sensor_noise_c=float(config.get("v3.sensors.noise_sigma_c")),
            sensor_faults=True,
        )
    if key == "G":
        # WP5: missing stock records on the base layout.
        return Scenario(name="G", zone_set="A", tariff_case="flat", missing_records=True)
    raise ConfigError(f"unknown scenario {name!r}; expected one of {SCENARIO_NAMES}")
