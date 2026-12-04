"""Test Results: the brief's Input / Baseline / Result / Metric table.

Every value is read from ``results/*.csv``; nothing on this page is typed in and
nothing is recomputed by hand. T1 covers the slotting and pick-order tests
(scenarios A and B), T2 covers cooling under stress (scenarios C and F). Each row
carries both baselines (P0m mixed storage and P0s safety-checked) and the limit the
metric is judged against.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui

ui.page_setup("Test Results")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Test Results")
st.caption(
    "T1 and T2 in the brief's format: input, both baselines, the CoolNest result and "
    "the limit each metric is judged against. Generated from results/ at load time."
)
ui.banner(scenario, seed, policy)

summary = ui.load_results("summary.csv")
ablation = ui.load_results("ablation.csv")
sensitivity = ui.load_results("sensitivity.csv")
capacity = ui.load_results("capacity_tariff.csv")

VERSION = "v2"


def mean_for(name: str, key: str, kpi_name: str) -> float | None:
    """20-seed mean for one (scenario, policy, KPI) cell of summary.csv."""
    if summary is None:
        return None
    match = summary[
        (summary["scenario"] == name)
        & (summary["policy"] == key)
        & (summary["kpi"] == kpi_name)
        & (summary["version"] == VERSION)
    ]
    if match.empty:
        return None
    return float(match["mean"].iloc[0])


def fmt(value: float | None, kind: str) -> str:
    """One cell, in the metric's own unit (spoilage and peak share are %)."""
    if value is None:
        return "-"
    if kind == "percent":
        return f"{100.0 * value:.1f}%"
    if kind == "lkr":
        return f"{value:,.0f} LKR/t"
    if kind == "kwh":
        return f"{value:,.1f} kWh/t"
    return f"{value:,.1f} batch-h"


def limit_value(
    name: str, kpi_name: str, base: float | None
) -> tuple[float | None, str, bool]:
    """(numeric limit, where it comes from, whether the brief sets one).

    The brief sets targets for spoilage in A, cost in B (base and stress) and peak
    share in B, plus the guardrail that applies to every scenario. A C or F cost or
    peak-share row has no stated limit, so it is reported without a verdict rather
    than judged against a bar nobody set.
    """
    if base is None:
        return None, "-", False
    if kpi_name == "spoilage_rate" and name == "A":
        target = float(config.get("kpis.spoilage_target_reduction"))
        return base * (1.0 - target), f"at least {100.0 * target:.0f}% below P0s", True
    if kpi_name == "cost_per_tonne_lkr" and name == "B":
        target = float(config.get("kpis.cost_target_base"))
        return base * (1.0 - target), f"at least {100.0 * target:.0f}% below P0s", True
    if kpi_name == "cost_per_tonne_lkr" and name == "B-stress":
        target = float(config.get("kpis.cost_target_stress"))
        return base * (1.0 - target), f"at least {100.0 * target:.0f}% below P0s", True
    if kpi_name == "peak_share" and name == "B":
        target = float(config.get("kpis.peak_share_target_reduction"))
        return base * (1.0 - target), f"at least {100.0 * target:.0f}% below P0s", True
    if kpi_name == "batch_hours_out_band":
        return base, "not allowed to exceed P0s (guardrail, every scenario)", True
    return None, "no brief target for this metric; shown for comparison", False


# T1: the slotting and pick-order tests. T2: cooling under stress.
TESTS = (
    (
        "T1",
        "Slotting and pick order",
        (
            ("A", "representative warehouse, flat tariff", "spoilage_rate", "percent"),
            ("A", "representative warehouse, flat tariff", "batch_hours_out_band", "hours"),
            (
                "B",
                "small shared room, base tariff 1 : 1.2 : 0.5",
                "cost_per_tonne_lkr",
                "lkr",
            ),
            ("B", "small shared room, base tariff 1 : 1.2 : 0.5", "peak_share", "percent"),
            (
                "B-stress",
                "small shared room, stress tariff 1 : 2 : 0.5",
                "cost_per_tonne_lkr",
                "lkr",
            ),
            (
                "B-stress",
                "small shared room, stress tariff 1 : 2 : 0.5",
                "batch_hours_out_band",
                "hours",
            ),
        ),
    ),
    (
        "T2",
        "Cooling under stress",
        (
            ("C", "demand peak, arrivals doubled for three days", "spoilage_rate", "percent"),
            ("C", "demand peak, arrivals doubled for three days", "cost_per_tonne_lkr", "lkr"),
            ("C", "demand peak, arrivals doubled for three days", "peak_share", "percent"),
            ("C", "demand peak, arrivals doubled for three days", "batch_hours_out_band", "hours"),
            ("F", "combined stress: C + hot spell + stress tariff", "spoilage_rate", "percent"),
            ("F", "combined stress: C + hot spell + stress tariff", "cost_per_tonne_lkr", "lkr"),
            ("F", "combined stress: C + hot spell + stress tariff", "peak_share", "percent"),
            ("F", "combined stress: C + hot spell + stress tariff", "batch_hours_out_band", "hours"),
        ),
    ),
)

METRIC_LABELS = {
    "spoilage_rate": "Spoilage rate (% of receipts)",
    "cost_per_tonne_lkr": "Electricity cost (LKR per tonne)",
    "peak_share": "Peak-period cooling share (%)",
    "kwh_per_tonne": "Electricity (kWh per tonne)",
    "batch_hours_out_band": "Guardrail: batch-hours outside the crop band",
}

st.markdown("## T1 / T2 result table")
if summary is None:
    st.warning("No results/summary.csv yet: run `python experiments.py` once.")
else:
    rows = []
    for test, test_name, cases in TESTS:
        for name, description, kpi_name, kind in cases:
            mixed = mean_for(name, "P0m", kpi_name)
            checked = mean_for(name, "P0", kpi_name)
            result = mean_for(name, "P4", kpi_name)
            limit, limit_text, judged = limit_value(name, kpi_name, checked)
            if result is None or limit is None or not judged:
                verdict = "no target"
            else:
                verdict = "PASS" if result <= limit + 1e-12 else "FAIL"
            rows.append(
                {
                    "Test": f"{test} · {test_name}",
                    "Input": f"Scenario {name}: {description}, seeds 1-20, "
                    f"{config.get('sim.days')} days",
                    "Baseline P0m": fmt(mixed, kind),
                    "Baseline P0s": fmt(checked, kind),
                    "Result P4": fmt(result, kind),
                    "Metric": METRIC_LABELS[kpi_name],
                    "Limit": (
                        f"{fmt(limit, kind)} — {limit_text}"
                        if limit is not None
                        else limit_text
                    ),
                    "Verdict": verdict,
                }
            )
    frame = pd.DataFrame(rows)
    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={
            "Test": st.column_config.TextColumn(width="medium"),
            "Input": st.column_config.TextColumn(width="large"),
            "Metric": st.column_config.TextColumn(width="medium"),
            "Limit": st.column_config.TextColumn(width="large"),
        },
    )
    st.caption(
        "Every cell is a 20-seed mean from results/summary.csv (v2 model). The limit is "
        "derived from config.yaml: the spoilage, cost and peak-share targets are the "
        "brief's own and unchanged, and the guardrail limit is the P0s value itself. A "
        "FAIL is shown as FAIL."
    )

    passed = int((frame["Verdict"] == "PASS").sum())
    failed = int((frame["Verdict"] == "FAIL").sum())
    untargeted = int((frame["Verdict"] == "no target").sum())
    left, middle, right = st.columns(3)
    left.metric("Rows passing their limit", f"{passed}")
    middle.metric("Rows failing their limit", f"{failed}")
    right.metric("Rows with no brief target", f"{untargeted}")
    st.caption(
        "The brief sets targets for spoilage in A, cost in B (base and stress), peak "
        "share in B, and the guardrail in every scenario. C and F carry no spoilage, "
        "cost or peak-share target, so those rows are reported without a verdict instead "
        "of being judged against a bar nobody set; their guardrail rows are judged."
    )

st.write("")
st.markdown("## The two baselines, side by side")
if summary is None:
    st.caption("No summary CSV.")
else:
    baseline_rows = []
    for name in ("A", "B", "B-stress", "C", "F"):
        baseline_rows.append(
            {
                "Scenario": name,
                "Spoiled % P0m": fmt(mean_for(name, "P0m", "spoilage_rate"), "percent"),
                "Spoiled % P0s": fmt(mean_for(name, "P0", "spoilage_rate"), "percent"),
                "LKR/t P0m": fmt(mean_for(name, "P0m", "cost_per_tonne_lkr"), "lkr"),
                "LKR/t P0s": fmt(mean_for(name, "P0", "cost_per_tonne_lkr"), "lkr"),
                "Out-of-band h P0m": fmt(
                    mean_for(name, "P0m", "batch_hours_out_band"), "hours"
                ),
                "Out-of-band h P0s": fmt(
                    mean_for(name, "P0", "batch_hours_out_band"), "hours"
                ),
            }
        )
    st.dataframe(pd.DataFrame(baseline_rows), hide_index=True, width="stretch")
    st.caption(
        "P0m stores each batch in a random free slot with no crop awareness (mixed "
        "storage); P0s is the same fixed-setpoint baseline with the engine's safety "
        "filter in force. P0s is the fairer comparison, because the safety override and "
        "the realised-mean filter apply to every policy, P4 included."
    )

st.write("")
st.markdown("## Ablation: P3 against P3h (scenario B)")
if ablation is None:
    st.warning("No results/ablation.csv yet: run `python experiments.py` once.")
else:
    st.dataframe(ablation.round(2), hide_index=True, width="stretch")
    st.caption(
        "Same code path, identical thresholds: the only difference is whether the agent "
        "population has diverse response thresholds. Overshoot ticks are zone-ticks above "
        "the zone band top; stage changes count compressor starts."
    )

if capacity is not None:
    st.write("")
    st.markdown("## Sensitivity only: what would have to be true")
    cost = capacity[capacity["kpi"] == "cost_per_tonne_lkr"]
    pivot = []
    for multiplier in sorted(cost["capacity_multiplier"].unique()):
        for peak in sorted(cost["peak_ratio"].unique()):
            subset = cost[
                (cost["capacity_multiplier"] == multiplier)
                & (cost["peak_ratio"] == peak)
            ]
            if subset.empty:
                continue
            row = {
                "Thermal capacity x": f"x{multiplier:g}",
                "Time constant (h)": round(float(subset["thermal_tau_h"].iloc[0]), 0),
                "Peak ratio": f"1:{peak:g}:0.5",
            }
            for key, label in (("P0", "P0s LKR/t"), ("P2", "P2 LKR/t"), ("P4", "P4 LKR/t")):
                match = subset[subset["policy"] == key]
                row[label] = round(float(match["mean"].iloc[0]), 0) if not match.empty else None
            pivot.append(row)
    st.dataframe(pd.DataFrame(pivot), hide_index=True, width="stretch")
    st.caption(
        "Scenario B, 20 seeds, tagged overrides inside the same engine. The shipped "
        "defaults are unchanged; this table says what thermal mass and price ratio would "
        "have to hold for tariff-aware cooling to pay. It is not a recommendation."
    )

st.write("")
st.markdown("## Sensitivity coverage (Q10 and thermal time constant)")
if sensitivity is None:
    st.warning("No results/sensitivity.csv yet: run `python experiments.py` once.")
else:
    coverage = (
        sensitivity.groupby(["scenario", "tariff_case", "q10", "thermal_tau_multiplier"])
        .size()
        .reset_index(name="rows")
    )
    st.dataframe(coverage, hide_index=True, width="stretch")
    st.caption(
        "Q10, the thermal time constant and the tariff case vary together; every cell "
        "compares P0 with P4 on the same seeds."
    )

st.caption(
    "The test suite itself runs under pytest; this page only judges the stored CSVs."
)
