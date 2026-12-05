"""Post-hoc detection table at a 3 h window, appended to the pre-registration.

    python scripts/posthoc_detection.py

H-F2 was pre-registered at a 1 h detection window, which is impossible for the stuck
rule: 8 identical readings is 2.0 h at a 0.25 h tick. This script measures the same
runs at a 3 h window as well, so the report can say what the layer would catch with a
longer allowance instead of leaving 0 % unexplained.

It recomputes scenario F for P4 over the same 20 seeds and the same engine, and writes
a NEW file, ``results/v3/detection_posthoc.csv``. The pre-registered
``detection.csv`` is not touched, and no model parameter changes: only the reporting
window differs.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kpis import detection_metrics  # noqa: E402
from run_v3 import _flags, v3_config  # noqa: E402
from scenarios import build_scenario  # noqa: E402
from sim import Simulator  # noqa: E402

WINDOWS = (1.0, 3.0)
SEEDS = tuple(range(1, 21))
OUT = ROOT / "results" / "v3" / "detection_posthoc.csv"


def main() -> int:
    config = v3_config()
    rows = []
    for seed in SEEDS:
        run = Simulator(config, build_scenario("F", config)).run("P4", seed)
        faults = run.sensor_faults
        flags = _flags(run)
        zones = {zone for _kind, zone, _start, _end in faults}
        for window in WINDOWS:
            metrics = detection_metrics(
                faults, flags, n_zones=len(zones), days=14.0, window_h=window
            )
            row = {
                "window_h": window,
                "seed": seed,
                "zones": len(zones),
                "false_alarms": metrics["false_alarms"],
                "false_alarms_per_zone_week": metrics["false_alarms_per_zone_week"],
            }
            for kind in ("dropout", "stuck", "spike"):
                row[f"{kind}_faults"] = metrics["totals"][kind]
                row[f"{kind}_detected"] = metrics["detected"][kind]
                row[f"{kind}_latency_h"] = metrics["latency_h"][kind]
            rows.append(row)

    frame = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(OUT, index=False)

    for window in WINDOWS:
        subset = frame[frame["window_h"] == window]
        parts = []
        for kind in ("dropout", "stuck", "spike"):
            faults = int(subset[f"{kind}_faults"].sum())
            hits = int(subset[f"{kind}_detected"].sum())
            latency = float(np.nanmedian(subset[f"{kind}_latency_h"]))
            parts.append(
                f"{kind} {hits}/{faults} ({hits / faults:.0%})"
                f" median {latency:.2f} h" if faults else f"{kind} none"
            )
        print(f"window {window:.0f} h: " + " | ".join(parts))
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
