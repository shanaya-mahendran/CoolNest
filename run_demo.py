"""CoolNest demo: run one scenario and seed, print the six-policy comparison.

    python run_demo.py --scenario A --seed 1

Every number printed comes from the simulator's event log; nothing is typed in.
"""

from __future__ import annotations

import argparse

import kpis
import policies
from crops import load_crops
from params import load_config
from scenarios import SCENARIO_LABELS, SCENARIO_NAMES, build_scenario
from sim import Simulator


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="A", choices=SCENARIO_NAMES)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--config", default=None)
    arguments = parser.parse_args(argv)

    config = load_config(arguments.config)
    crops = load_crops(config)
    scenario = build_scenario(arguments.scenario, config)
    simulator = Simulator(config, scenario, crops=crops)

    runs = [simulator.run(policy_key, arguments.seed) for policy_key in policies.POLICY_ORDER]
    baseline = runs[0].kpis

    print("CoolNest Round 2 -- simulation demo")
    print(f"Scenario: {arguments.scenario} -- {SCENARIO_LABELS[arguments.scenario]}")
    print(f"Seed: {arguments.seed}    Config hash: {config.config_hash}")
    print(f"Policy run time: {config.get('sim.days')} days at {config.get('sim.tick_h')} h per tick")
    print()

    header = (
        f"{'Policy':<22}{'Spoiled %':>10}{'kWh/t':>9}{'LKR/t':>10}"
        f"{'Peak %':>8}{'Out-of-band h':>15}{'Overrides':>11}{'Stage chg':>11}"
    )
    print(header)
    print("-" * len(header))
    for run in runs:
        values = run.kpis
        print(
            f"{policies.POLICY_LABELS[run.policy]:<22}"
            f"{100.0 * values['spoilage_rate']:>10.1f}"
            f"{values['kwh_per_tonne']:>9.1f}"
            f"{values['cost_per_tonne_lkr']:>10.0f}"
            f"{100.0 * values['peak_share']:>8.1f}"
            f"{values['batch_hours_out_band']:>15.1f}"
            f"{values['overrides']:>11.0f}"
            f"{values['stage_changes']:>11.0f}"
        )
    print()

    change = (baseline["spoilage_rate"] - runs[-1].kpis["spoilage_rate"]) / baseline[
        "spoilage_rate"
    ] if baseline["spoilage_rate"] > 0 else 0.0
    print(
        f"Spoilage change, P4 vs P0, same seed: {100.0 * change:+.1f}% "
        f"(hypothesis: at least 25% lower)"
    )
    print(
        "Note: these are simulation results under stated assumptions, "
        "not field measurements."
    )
    print("KPIs read only the event log of this run (kpis.py).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
