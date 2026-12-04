"""Gate G3: the ONE allowed calibration, on the reference-life scale only.

P0 mean spoilage in scenario A over seeds 1-20 must land inside the published
5-25% window. This script searches only ``life.life_scale`` (nothing else), prints
the calibration table, and prints the value to freeze in config.yaml.

After running it, set ``life.life_scale`` to the reported value, set
``calibration.frozen: true`` and ``calibration.p0_mean_spoilage`` to the measured
mean, and never calibrate again.

    python calibrate.py
"""

from __future__ import annotations

import copy

import numpy as np

import kpis
from crops import load_crops
from params import Config, load_config
from scenarios import build_scenario
from sim import Simulator

CANDIDATES = (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.45, 0.4, 0.35, 0.3, 0.25)
TARGET_LOW = 0.05
TARGET_HIGH = 0.25


def _with_life_scale(config: Config, scale: float) -> Config:
    raw = copy.deepcopy(config.raw)
    raw["life"]["life_scale"] = {
        "value": scale,
        "unit": "-",
        "tag": "ASSUMPTION",
        "note": "single calibration knob, frozen after gate G3",
    }
    return Config(
        raw=raw,
        registry=config.registry,
        source_path=config.source_path,
        config_hash=config.config_hash,
    )


def main() -> int:
    config = load_config()
    seeds = [int(seed) for seed in config.get("sim.seeds")]
    confidence = float(config.get("sim.confidence"))
    scenario = build_scenario("A", config)
    print("Gate G3 calibration: P0 spoilage in scenario A over seeds 1-20")
    print(f"target window: {TARGET_LOW:.0%} to {TARGET_HIGH:.0%}\n")
    print(f"{'life_scale':>11}{'mean %':>9}{'ci low %':>10}{'ci high %':>11}   verdict")
    chosen = None
    best_distance = None
    for scale in CANDIDATES:
        variant = _with_life_scale(config, scale)
        crops = load_crops(variant)
        simulator = Simulator(variant, scenario, crops=crops)
        values = [simulator.run("P0", seed).kpis["spoilage_rate"] for seed in seeds]
        mean, low, high = kpis.mean_ci(values, confidence)
        inside = TARGET_LOW <= mean <= TARGET_HIGH
        distance = abs(mean - 0.5 * (TARGET_LOW + TARGET_HIGH))
        print(
            f"{scale:>11.2f}{100.0 * mean:>9.1f}{100.0 * low:>10.1f}{100.0 * high:>11.1f}"
            f"   {'inside window' if inside else 'outside window'}"
        )
        if inside and (best_distance is None or distance < best_distance):
            chosen = (scale, mean, low, high)
            best_distance = distance
    print()
    if chosen is None:
        print("No candidate landed inside the window: widen the candidate list honestly.")
        return 1
    scale, mean, low, high = chosen
    print(
        f"FREEZE life.life_scale = {scale:.2f} "
        f"(P0 mean spoilage {100.0 * mean:.1f}%, 95% interval "
        f"{100.0 * low:.1f}% to {100.0 * high:.1f}%)"
    )
    print("Then set calibration.frozen: true and calibration.p0_mean_spoilage, and stop.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
