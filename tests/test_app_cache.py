"""The precomputed default runs must match a live run, or the app shows stale numbers.

``cache/`` holds the dashboard's opening run and the four Fault Demo runs, built by
``scripts/precompute.py``. A config change invalidates them: the payload is stamped
with the config hash and ``ui._precomputed`` returns None on a mismatch, so the app
falls back to the engine. These two tests pin both halves of that contract.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import ui
from scenarios import build_scenario
from sim import Simulator

ROOT = Path(__file__).resolve().parents[1]
CACHED = (("A", "P4"), ("F", "P4"))


@pytest.mark.parametrize("scenario,policy", CACHED)
def test_precomputed_payload_matches_a_live_run(scenario, policy):
    config = ui.get_config()
    path = ROOT / "cache" / f"{scenario}_{policy}_1.pkl"
    assert path.exists(), "cache/ is missing: run python scripts/precompute.py"

    stored = ui._precomputed(scenario, policy, 1, config.config_hash)
    assert stored is not None, "cache file is stale; re-run scripts/precompute.py"
    live = ui._run_payload(
        Simulator(config, build_scenario(scenario, config)).run(policy, 1)
    )

    assert stored["final_temps"] == live["final_temps"]
    for key, value in live["kpis"].items():
        assert stored["kpis"][key] == pytest.approx(value, rel=0, abs=0), key


def test_precomputed_is_ignored_when_the_config_changes():
    assert ui._precomputed("A", "P4", 1, "deadbeefdeadbeef") is None
    assert ui._precomputed("A", "P4", 999, ui.get_config().config_hash) is None
