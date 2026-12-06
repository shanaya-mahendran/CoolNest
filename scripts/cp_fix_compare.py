"""Old-against-new headline numbers for the specific-heat bug fix (2026-12-06).

    python scripts/cp_fix_compare.py

Reads the grid as it was before the correction (``results/v3_before_cp_fix/``,
copied there before the re-run) and the regenerated grid in ``results/v3/``, and
writes the two tables that ``run_v3.py`` and the PDF report render:

    results/v3/cp_fix_hypotheses.csv   measured value and verdict, old and new
    results/v3/cp_fix_tests.csv        T1/T2 P0m, P0s, P4 and delta, old and new

The formulas are the ones in ``run_v3.build_report`` and ``scripts/make_report.py``:
the hypothesis measured value and its verdict, and the report's T1/T2 rows. Every
number is read from a CSV; nothing is typed in.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "results" / "v3_before_cp_fix"
NEW = ROOT / "results" / "v3"
SCENARIOS = ("A", "B", "B-stress", "C", "D", "E", "F", "G")


def mean(summary: pd.DataFrame, scenario: str, policy: str, kpi: str) -> float:
    row = summary[
        (summary.scenario == scenario)
        & (summary.policy == policy)
        & (summary.kpi == kpi)
    ]
    return float(row["mean"].iloc[0]) if len(row) else float("nan")


def change(summary: pd.DataFrame, scenario: str, kpi: str) -> float:
    base = mean(summary, scenario, "P0", kpi)
    treat = mean(summary, scenario, "P4", kpi)
    return (treat - base) / base if base else float("nan")


def diff(paired: pd.DataFrame, scenario: str, kpi: str, baseline: str = "P0") -> float:
    row = paired[
        (paired.scenario == scenario)
        & (paired.kpi == kpi)
        & (paired.baseline == baseline)
    ]
    return float(row["mean_diff"].iloc[0]) if len(row) else float("nan")


def change_text(value: float) -> str:
    return "n/a" if value != value else f"{100.0 * value:+.1f}%"


def hypotheses(
    summary: pd.DataFrame, paired: pd.DataFrame, detection: pd.DataFrame
) -> list[dict]:
    """The ten rows of the report's hypothesis table, with their verdicts."""
    det = detection[detection.policy == "P4"] if len(detection) else detection
    rates = {}
    for kind in ("dropout", "stuck", "spike"):
        rows = det[det.fault == kind] if len(det) else pd.DataFrame()
        total = float(rows["faults"].sum()) if len(rows) else 0.0
        rates[kind] = float(rows["detected"].sum()) / total if total else float("nan")
    false_alarms = float(det["false_alarms_per_zone_week"].mean()) if len(det) else float("nan")
    guard = {s: diff(paired, s, "batch_hours_out_band") for s in SCENARIOS}
    f1 = [diff(paired, "F", "batch_hours_out_band", b) for b in ("P0", "P0f", "P4nv")]
    h1 = change(summary, "A", "spoilage_rate")
    h2a = change(summary, "B", "cost_per_tonne_lkr")
    h2b = change(summary, "B-stress", "cost_per_tonne_lkr")
    h3 = change(summary, "B", "peak_share")
    f3 = change(summary, "F", "spoilage_rate")
    g1 = change(summary, "G", "spoilage_rate")
    h6 = diff(paired, "B-stress", "batch_hours_out_band")
    return [
        dict(id="H1", hypothesis="P4 spoilage in A at least 25% below P0s",
             measured=change_text(h1), verdict="PASS" if h1 <= -0.25 else "FAIL"),
        dict(id="H2a", hypothesis="P4 cost/t in B at least 5% below P0s",
             measured=change_text(h2a), verdict="PASS" if h2a <= -0.05 else "FAIL"),
        dict(id="H2b", hypothesis="P4 cost/t in B-stress at least 10% below P0s",
             measured=change_text(h2b), verdict="PASS" if h2b <= -0.10 else "FAIL"),
        dict(id="H3", hypothesis="P4 peak share in B at least 30% below P0s",
             measured=change_text(h3), verdict="PASS" if h3 <= -0.30 else "FAIL"),
        dict(id="H4", hypothesis="P4 out-of-band never above P0s, every scenario",
             measured=f"worst {max(guard.values()):+.1f} batch-h",
             verdict="PASS" if all(v <= 1e-9 for v in guard.values()) else "FAIL"),
        dict(id="H-F1", hypothesis="F: P4 out-of-band no more than P0s/P0f/P4nv",
             measured=" vs ".join(f"{v:+.1f}" for v in f1),
             verdict="PASS" if all(v <= 1e-9 for v in f1) else "FAIL"),
        dict(id="H-F2", hypothesis="Detection >=90/90/70%; <1 false alarm per zone-week",
             measured=(
                 f"{rates['dropout']:.0%}/{rates['stuck']:.0%}/{rates['spike']:.0%}, "
                 f"{false_alarms:.2f} FA"
             ),
             verdict=(
                 "PASS"
                 if (
                     rates["dropout"] >= 0.9
                     and rates["stuck"] >= 0.9
                     and rates["spike"] >= 0.7
                     and false_alarms < 1.0
                 )
                 else "FAIL"
             )),
        dict(id="H-F3", hypothesis="F: P4 spoilage no higher than P0s",
             measured=change_text(f3), verdict="PASS" if f3 <= 1e-12 else "FAIL"),
        dict(id="H-G1", hypothesis="G: P4 spoilage no higher and life estimate closer",
             measured=change_text(g1),
             verdict=(
                 "PASS"
                 if (
                     g1 <= 1e-12
                     and mean(summary, "G", "P4", "life_error_h")
                     < mean(summary, "G", "P0", "life_error_h")
                 )
                 else "FAIL"
             )),
        dict(id="H-6", hypothesis="B-stress: P4 out-of-band no more than P0s at the 0.3 C ceiling",
             measured=f"{h6:+.1f} batch-h", verdict="PASS" if h6 <= 1e-9 else "FAIL"),
    ]


def tests(summary: pd.DataFrame) -> list[dict]:
    """The report's T1 and T2 headline rows."""
    rows: list[dict] = []

    def add(test: str, scenario: str, metric: str, kpi: str) -> None:
        base = mean(summary, scenario, "P0", kpi)
        treat = mean(summary, scenario, "P4", kpi)
        rows.append(
            dict(
                test=test,
                scenario=scenario,
                metric=metric,
                kpi=kpi,
                p0m=mean(summary, scenario, "P0m", kpi),
                p0s=base,
                p4=treat,
                delta_pct=(treat - base) / base * 100.0 if base else float("nan"),
            )
        )

    add("T1", "A", "spoilage", "spoilage_rate")
    add("T1", "B", "cost per tonne", "cost_per_tonne_lkr")
    add("T1", "B", "peak share", "peak_share")
    for scenario in ("C", "D", "E", "F", "G"):
        add("T2", scenario, "spoilage", "spoilage_rate")
        add("T2", scenario, "out-of-band h", "batch_hours_out_band")
    return rows


def load(folder: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return (
        pd.read_csv(folder / "summary.csv"),
        pd.read_csv(folder / "paired.csv"),
        pd.read_csv(folder / "detection.csv"),
    )


def main() -> int:
    if not (OLD / "summary.csv").exists():
        print(f"missing {OLD / 'summary.csv'}: copy the pre-fix grid there first")
        return 1
    old_summary, old_paired, old_detection = load(OLD)
    new_summary, new_paired, new_detection = load(NEW)

    old_hyp = {row["id"]: row for row in hypotheses(old_summary, old_paired, old_detection)}
    new_hyp = {row["id"]: row for row in hypotheses(new_summary, new_paired, new_detection)}
    hyp_rows = []
    for key in old_hyp:
        hyp_rows.append(
            {
                "id": key,
                "hypothesis": new_hyp[key]["hypothesis"],
                "old_measured": old_hyp[key]["measured"],
                "new_measured": new_hyp[key]["measured"],
                "old_verdict": old_hyp[key]["verdict"],
                "new_verdict": new_hyp[key]["verdict"],
                "verdict_changed": old_hyp[key]["verdict"] != new_hyp[key]["verdict"],
            }
        )
    hyp_frame = pd.DataFrame(hyp_rows)
    hyp_frame.to_csv(NEW / "cp_fix_hypotheses.csv", index=False)

    old_tests = tests(old_summary)
    new_tests = tests(new_summary)
    test_rows = []
    for old, new in zip(old_tests, new_tests):
        test_rows.append(
            {
                "test": new["test"],
                "scenario": new["scenario"],
                "metric": new["metric"],
                "kpi": new["kpi"],
                "old_p0m": old["p0m"],
                "new_p0m": new["p0m"],
                "old_p0s": old["p0s"],
                "new_p0s": new["p0s"],
                "old_p4": old["p4"],
                "new_p4": new["p4"],
                "old_delta_pct": old["delta_pct"],
                "new_delta_pct": new["delta_pct"],
            }
        )
    test_frame = pd.DataFrame(test_rows)
    test_frame.to_csv(NEW / "cp_fix_tests.csv", index=False)

    changed = [row.id for row in hyp_frame.itertuples() if row.verdict_changed]
    print(f"wrote {NEW / 'cp_fix_hypotheses.csv'} and {NEW / 'cp_fix_tests.csv'}")
    print(f"verdicts changed: {', '.join(changed) if changed else 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
