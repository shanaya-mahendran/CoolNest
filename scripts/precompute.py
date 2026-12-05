"""Precompute the runs the default pages open with, into cache/.

    python scripts/precompute.py

Writes one pickle per (scenario, policy, seed) for the sidebar defaults the dashboard
and the Fault Demo use on a cold start, each stamped with the config hash so a stale
file is ignored rather than trusted. The app reads these before it ever steps the
engine (``ui._precomputed``), which is what keeps the first page load short.

Re-run this if the model or config changes: the hash check makes old files harmless,
but a fresh build is what makes the first load fast again.
"""

from __future__ import annotations

import pickle
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache"
sys.path.insert(0, str(ROOT))

import ui  # noqa: E402
from scenarios import build_scenario  # noqa: E402
from sim import Simulator  # noqa: E402

# The sidebar defaults (A, seed 1, P4) plus the P0 comparison the dashboard draws, and
# the four policies the Fault Demo always shows.
TARGETS = (
    ("A", "P4", 1),
    ("A", "P0", 1),
    ("F", "P0", 1),
    ("F", "P0f", 1),
    ("F", "P4nv", 1),
    ("F", "P4", 1),
)


def main() -> int:
    CACHE.mkdir(exist_ok=True)
    config = ui.get_config()
    total = 0.0
    for scenario, policy, seed in TARGETS:
        simulator = Simulator(config, build_scenario(scenario, config))
        run = simulator.run(policy, seed)
        payload = ui._run_payload(run)
        path = CACHE / f"{scenario}_{policy}_{seed}.pkl"
        with path.open("wb") as handle:
            pickle.dump(
                {"config_hash": config.config_hash, "payload": payload},
                handle,
                protocol=4,
            )
        size = path.stat().st_size / 1e6
        total += size
        print(f"{path.name:22s} {size:6.2f} MB  {run.kpis['batch_hours_out_band']:7.2f} batch-h")
    print(f"{len(TARGETS)} files, {total:.2f} MB, config hash {config.config_hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
