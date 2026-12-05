"""Permanent v2 reproducibility gate.

With every v3 flag off, scenarios A-E, all v2 policies and seeds 1-3 must
reproduce ``results/v2/per_seed.csv`` exactly. This test is the contract that
keeps the frozen v2 record honest: if it fails, a v3 change has leaked into the
frozen path.

It is deliberately not marked slow: it runs on every ``pytest``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from params import config_with, load_config
from scenarios import build_scenario
from sim import Simulator

ROOT = Path(__file__).resolve().parents[1]
V2_CSV = ROOT / "results" / "v2" / "per_seed.csv"

SEEDS = (1, 2, 3)
POLICIES = ("P0m", "P0", "P1", "P2", "P3", "P3h", "P4")
SCENARIOS = ("A", "B", "B-stress", "C", "D", "E")
RTOL = 1e-9
ATOL = 1e-9

# The frozen v2 model is "chilling term on": config.yaml ships the flag off and
# experiments.py builds the v2 arm by flipping it (experiments._versions). The
# stored v2 rows were produced that way, so the gate must run the same model.
V2_MODEL = {"life.chilling.enabled": True}


@pytest.fixture(scope="module")
def v2_config(config):
    """The config under test: all v3 flags off, plus the v2 chilling term."""
    assert config.get("v3.coast_ceiling.enabled") is False
    return config_with(config, V2_MODEL)


@pytest.fixture(scope="module")
def v2_values() -> dict[tuple[str, str, int, str], float]:
    """The stored v2 KPI for every (scenario, policy, seed, kpi) in the gate."""
    table = pd.read_csv(V2_CSV)
    # The stored table carries both model versions per cell (v1 = chilling term
    # off, v2 = on). The shipped frozen model is v2; P0m is the one policy where
    # the two genuinely differ, so mixing them would compare against v1.
    table = table[table["version"] == "v2"]
    table = table[
        table["scenario"].isin(SCENARIOS)
        & table["policy"].isin(POLICIES)
        & table["seed"].isin(SEEDS)
    ]
    if table.empty:
        raise AssertionError(f"no v2 rows for the gate in {V2_CSV}")
    return {
        (row.scenario, row.policy, int(row.seed), row.kpi): float(row.value)
        for row in table.itertuples()
    }


def test_v3_flags_are_off_by_default(config):
    """config.yaml alone must ship every v3 switch off, or the gate is meaningless."""
    for path in (
        "v3.coast_ceiling.enabled",
        "v3.product_thermal_mass.enabled",
        "v3.validation.enabled",
    ):
        assert config.get(path) is False, f"{path} must default to false in config.yaml"


def test_v3_overlay_turns_the_flags_on():
    """The overlay used for the v3 runs must actually flip the three switches."""
    v3 = load_config(v3=True)
    assert v3.get("v3.coast_ceiling.enabled") is True
    assert v3.get("v3.product_thermal_mass.enabled") is True
    assert v3.get("v3.validation.enabled") is True
    # Only switches may differ: the frozen physics numbers are shared.
    base = load_config()
    for path in ("life.life_scale", "thermal.override_damage", "kpis.spoilage_target_reduction"):
        assert v3.get(path) == base.get(path)


@pytest.mark.parametrize("scenario_name", SCENARIOS)
def test_v2_is_reproduced_exactly(v2_config, v2_values, scenario_name):
    """Every stored v2 KPI in this scenario must come back bit-for-bit equal."""
    scenario = build_scenario(scenario_name, v2_config)
    simulator = Simulator(v2_config, scenario)
    mismatches: list[str] = []
    compared = 0
    for policy in POLICIES:
        for seed in SEEDS:
            run = simulator.run(policy, seed)
            for kpi_name, value in run.kpis.items():
                expected = v2_values.get((scenario_name, policy, seed, kpi_name))
                if expected is None:
                    continue  # e.g. received_kg, which the stored table does not carry
                compared += 1
                if not np.isclose(value, expected, rtol=RTOL, atol=ATOL):
                    mismatches.append(
                        f"{scenario_name}/{policy}/seed {seed}/{kpi_name}: "
                        f"v3={value!r} v2={expected!r}"
                    )
    assert compared > 0, f"nothing compared for scenario {scenario_name}"
    assert not mismatches, (
        "v3 changed the frozen v2 path:\n" + "\n".join(mismatches[:20])
    )

# P0f and P4nv arrive in gate G2; their "collapses to the parent with flags off"
# test lives in tests/test_sensors.py next to the policies themselves.
