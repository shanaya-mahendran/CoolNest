"""Temporary diagnostic: per-crop arrivals, picks, spoilage and zone temperatures."""

from __future__ import annotations

import collections

import numpy as np

import policies
from params import load_config
from scenarios import build_scenario
from sim import Simulator


def main() -> None:
    config = load_config()
    for name in ("A", "B"):
        scenario = build_scenario(name, config)
        simulator = Simulator(config, scenario)
        print(f"\n=== scenario {name} ===")
        for policy_key in ("P0", "P1", "P3", "P4"):
            run = simulator.run(policy_key, 1)
            events = run.events
            arrived = collections.Counter()
            picked = collections.Counter()
            spoiled = collections.Counter()
            staged = collections.Counter()
            for row in events:
                if row[1] == "arrival":
                    arrived[row[3]] += row[5]
                elif row[1] == "pick":
                    picked[row[3]] += row[5]
                elif row[1] == "spoil":
                    spoiled[row[3]] += row[5]
                elif row[1] == "staged":
                    staged[row[3]] += 1
            temps = collections.defaultdict(list)
            for row in events:
                if row[1] == "temperature":
                    temps[row[4]].append(row[-1])
            summary = " ".join(
                f"{crop}: arr {arrived[crop] / 1000:.1f}t pick {picked[crop] / 1000:.1f}t "
                f"spoil {spoiled[crop] / 1000:.2f}t ({100 * spoiled[crop] / max(1e-9, arrived[crop]):.1f}%) "
                f"staged {staged[crop]}"
                for crop in ("banana", "papaya", "tomato", "okra")
            )
            zones = " ".join(
                f"{zone}: {np.mean(v):.2f} C [{min(v):.1f}, {max(v):.1f}]"
                for zone, v in temps.items()
            )
            print(f"\n{policy_key}: spoilage {100 * run.kpis['spoilage_rate']:.1f}% "
                  f"kWh/t {run.kpis['kwh_per_tonne']:.1f} band {run.kpis['batch_hours_out_band']:.0f}")
            print("  " + summary)
            print("  " + zones)


if __name__ == "__main__":
    main()
