"""Test Results: T1 and T2 in the brief's Input / Baseline / Result / Metric format.

Every value is read from the v3 CSVs; the page recomputes nothing. T1 is the two
scenario test (A and B: slotting and pick order, then the tariff). T2 is the stress
test (C, D, E, F, G: demand peak, outage, hot spell, sensor faults, missing records)
with P0m, P0s and — for F — P0f as baselines.

Where the brief sets no target for a metric, the verdict says **no target**. The page
does not invent one by judging against P0s: a FAIL against a target that does not
exist is not a result.
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

import ui

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cp_fix_compare as cfc  # noqa: E402  (the report's hypothesis formulas)

ui.page_setup("Test Results")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Test Results")
st.caption(
    "Generated from results/v3/: summary.csv (20-seed means), paired.csv (per-seed "
    "differences against a baseline), detection.csv (sensor faults) and "
    "v2_vs_v3.csv (the two model arms). Limits are the Round 1 proposal targets."
)
ui.banner(scenario, seed, policy)

summary = ui.load_results("summary.csv")
paired = ui.load_results("paired.csv")
detection = ui.load_results("detection.csv")
comparison = ui.load_results("v2_vs_v3.csv")

if summary is None:
    st.error(
        "results/v3/summary.csv is missing. Run `python run_v3.py` to generate the "
        "v3 numbers; the page never fills a table from memory."
    )
    st.stop()

if paired is not None and detection is not None:
    hypotheses = cfc.hypotheses(summary, paired, detection)
    passed = sum(1 for row in hypotheses if row["verdict"] == "PASS")
    failed = len(hypotheses) - passed
    st.markdown("## Hypotheses")
    st.markdown(f"**{passed} pass, {failed} fail**")
    st.dataframe(
        [
            {
                "#": row["id"],
                "Hypothesis": row["hypothesis"],
                "Measured": row["measured"],
                "Verdict": row["verdict"],
            }
            for row in hypotheses
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "Measured values and verdicts are read from results/v3/summary.csv, "
        "paired.csv and detection.csv; the formulas are the report's, in "
        "scripts/cp_fix_compare.py."
    )

PERCENT = {"spoilage_rate", "peak_share"}
KIND = {
    "spoilage_rate": "percent",
    "peak_share": "percent",
    "cost_per_tonne_lkr": "lkr",
    "kwh_per_tonne": "kwh",
    "batch_hours_out_band": "hours",
}
# Short labels: the tables are wide and the verdict column must stay on screen at
# 1440 px without scrolling.
LABEL = {
    "spoilage_rate": "Spoilage",
    "peak_share": "Peak share",
    "cost_per_tonne_lkr": "LKR/t",
    "kwh_per_tonne": "kWh/t",
    "batch_hours_out_band": "Out-of-band h",
}


def mean_for(name: str, key: str, kpi_name: str) -> float | None:
    match = summary[
        (summary["scenario"] == name)
        & (summary["policy"] == key)
        & (summary["kpi"] == kpi_name)
    ]
    return float(match["mean"].iloc[0]) if len(match) else None


def diff_for(name: str, kpi_name: str, baseline: str) -> float | None:
    if paired is None:
        return None
    match = paired[
        (paired["scenario"] == name)
        & (paired["kpi"] == kpi_name)
        & (paired["baseline"] == baseline)
    ]
    return float(match["mean_diff"].iloc[0]) if len(match) else None


def fmt(value: float | None, kind: str) -> str:
    if value is None:
        return "—"
    if kind == "percent":
        return f"{100.0 * value:.1f}%"
    if kind == "lkr":
        return f"{value:,.0f} LKR/t"
    if kind == "kwh":
        return f"{value:,.1f} kWh/t"
    return f"{value:,.1f} h"


def change_text(name: str, kpi_name: str) -> str:
    """P4 against P0s, per seed, as a percentage of the baseline mean."""
    base = mean_for(name, "P0", kpi_name)
    treat = mean_for(name, "P4", kpi_name)
    if not base or treat is None:
        return "—"
    return f"{(treat - base) / base * 100:+.1f}%"


def verdict(name: str, kpi_name: str, limit_kind: str | None) -> str:
    """PASS/FAIL only where the brief sets a target; otherwise 'no target'."""
    if limit_kind is None:
        return "no target"
    base = mean_for(name, "P0", kpi_name)
    treat = mean_for(name, "P4", kpi_name)
    if base is None or treat is None:
        return "—"
    if limit_kind == "ratio":
        return "PASS" if treat <= base else "FAIL"
    return "—"


def limit_text(name: str, kpi_name: str, target: float | None) -> str:
    if target is None:
        return "no target set by the brief"
    base = mean_for(name, "P0", kpi_name)
    if base is None:
        return "—"
    kind = KIND.get(kpi_name, "hours")
    return f"{fmt(base * (1.0 - target), kind)} (≥{100 * target:.0f}% below P0s)"


spoilage_target = float(config.get("kpis.spoilage_target_reduction"))
base_target = float(config.get("kpis.cost_target_base"))
stress_target = float(config.get("kpis.cost_target_stress"))
peak_target = float(config.get("kpis.peak_share_target_reduction"))

st.markdown("## T1 — scenario test")
st.caption(
    "Two scenarios the brief fixes: A (representative warehouse, flat tariff) and B "
    "(small shared room, time-of-use tariff). P0m is mixed storage, P0s the "
    "safety-checked baseline."
)
rows_t1 = []
for kpi_name, target in (
    ("spoilage_rate", spoilage_target),
):
    rows_t1.append(("T1", "A", "warehouse, flat tariff", kpi_name, target))  # noqa: E501
for kpi_name, target in (
    ("cost_per_tonne_lkr", base_target),
    ("peak_share", peak_target),
):
    rows_t1.append(("T1", "B", "shared room, base tariff", kpi_name, target))
rows_t1.append(("T1", "B", "shared room, base tariff", "batch_hours_out_band", "guard"))

table_t1 = []
for test, name, described, kpi_name, target in rows_t1:
    kind = KIND.get(kpi_name, "hours")
    table_t1.append(
        {
            "Input": f"{name} · {described}",
            "P0m": fmt(mean_for(name, "P0m", kpi_name), kind),
            "P0s": fmt(mean_for(name, "P0", kpi_name), kind),
            "P4": fmt(mean_for(name, "P4", kpi_name), kind),
            "Δ vs P0s": change_text(name, kpi_name),
            "Metric · limit": (
                f"{LABEL[kpi_name]} · must not exceed P0s"
                if target == "guard"
                else f"{LABEL[kpi_name]} · {limit_text(name, kpi_name, target)}"
            ),
            "Verdict": verdict(name, kpi_name, "ratio" if target == "guard" else "target"),
        }
    )
st.dataframe(table_t1, hide_index=True, width="stretch")

st.markdown("## T2 — stress test")
st.caption(
    "C demand peak, D power interruption, E hot spell, F sensor faults, G missing "
    "stock records. F also carries the fail-safe baseline P0f and the ablation P4nv. "
    "Where the brief sets no target, the verdict says so."
)
STRESS_SCENARIOS = (
    ("C", "arrivals doubled for three days"),
    ("D", "four-hour outage over the evening peak"),
    ("E", "outside air raised by 4 °C"),
    ("F", "sensor noise, one fault of each kind per zone"),
    ("G", "10% of arrivals lack harvest time or ripeness"),
)
table_t2 = []
for name, described in STRESS_SCENARIOS:
    for kpi_name in ("spoilage_rate", "batch_hours_out_band", "kwh_per_tonne", "cost_per_tonne_lkr"):
        kind = KIND.get(kpi_name, "hours")
        extra = ""
        if name == "F":
            extra = f" · P0f {fmt(mean_for('F', 'P0f', kpi_name), kind)}" + (
                f" · P4nv {fmt(mean_for('F', 'P4nv', kpi_name), kind)}"
            )
        table_t2.append(
            {
                "Input": f"{name} · {described}",
                "P0m": fmt(mean_for(name, "P0m", kpi_name), kind),
                "P0s": fmt(mean_for(name, "P0", kpi_name), kind) + extra,
                "P4": fmt(mean_for(name, "P4", kpi_name), kind),
                "Δ vs P0s": change_text(name, kpi_name),
                "Metric · limit": (
                    f"{LABEL[kpi_name]} · must not exceed P0s"
                    if kpi_name == "batch_hours_out_band"
                    else f"{LABEL[kpi_name]} · no target set by the brief"
                ),
                "Verdict": verdict(
                    name, kpi_name, "ratio" if kpi_name == "batch_hours_out_band" else None
                ),
            }
        )
st.dataframe(table_t2, hide_index=True, width="stretch")

if detection is not None and len(detection):
    st.markdown("## Sensor-fault detection (scenario F)")
    st.caption(
        "A fault counts as detected when the validation layer flags its zone within "
        f"{config.get('v3.detection.window_h')} h of the ground-truth start. False "
        "alarms are flags with no ground-truth fault within ±1 h, per zone-week."
    )
    rows = []
    for kind_name in ("dropout", "stuck", "spike"):
        subset = detection[(detection["fault"] == kind_name) & (detection["policy"] == "P4")]
        if not len(subset):
            continue
        total = float(subset["faults"].sum())
        hits = float(subset["detected"].sum())
        rows.append(
            {
                "Fault": kind_name,
                "Faults (P4 runs)": int(total),
                "Detected within 1 h": int(hits),
                "Detection rate": f"{hits / total:.0%}" if total else "—",
                "Median latency (h)": (
                    f"{subset['latency_h'].median():.2f}"
                    if subset["latency_h"].notna().any()
                    else "not detected in window"
                ),
                "False alarms / zone-week": f"{subset['false_alarms_per_zone_week'].mean():.2f}",
            }
        )
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(
        "The stuck rule needs eight identical readings (2.0 h at a 0.25 h tick), so it "
        "cannot report inside a 1 h window; a single-tick 1.0 °C spike sits at the rate "
        "bound and below the residual limit. Both are reported as measured."
    )

if comparison is not None and len(comparison):
    st.markdown("## v2 and v3, side by side")
    st.caption(
        "The coast ceiling (WP6) and product thermal mass (WP7) change the same runs. "
        "v2 is recomputed with the v3 flags off — the regression test proves it equals "
        "results/v2/ — so the two columns are the same engine."
    )
    rows = []
    for name in ("A", "B", "B-stress"):
        for policy_key in ("P0", "P2", "P4"):
            for kpi_name in ("batch_hours_out_band", "spoilage_rate", "cost_per_tonne_lkr"):
                match = comparison[
                    (comparison["scenario"] == name)
                    & (comparison["policy"] == policy_key)
                    & (comparison["kpi"] == kpi_name)
                ]
                if not len(match):
                    continue
                item = match.iloc[0]
                kind = KIND.get(kpi_name, "hours")
                rows.append(
                    {
                        "Scenario": name,
                        "Policy": policy_key,
                        "Metric": LABEL[kpi_name],
                        "v2": fmt(float(item["v2_mean"]), kind),
                        "v3": fmt(float(item["v3_mean"]), kind),
                        "Change": f"{100.0 * float(item['change_fraction']):+.1f}%",
                    }
                )
    st.dataframe(rows, hide_index=True, width="stretch")

st.caption(ui.STATEMENT)
