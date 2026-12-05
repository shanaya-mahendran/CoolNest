"""Reports: what this workspace can hand over, and what is still missing."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

import ui

ROOT = Path(__file__).resolve().parents[1]
DELIVERABLES = (
    ("Technical report (5 pages, PDF)", "submission/CoolNest_Technical_Report.pdf"),
    ("Demo script (timed, markdown)", "submission/DEMO_SCRIPT.md"),
    ("Submission README", "submission/README_SUBMISSION.md"),
    ("Generated results write-up (v3)", "results/v3/RESULTS.md"),
    ("Summary CSV (v3, 20 seeds)", "results/v3/summary.csv"),
    ("Paired differences CSV (v3)", "results/v3/paired.csv"),
    ("Sensor-fault detection CSV (v3)", "results/v3/detection.csv"),
    ("v2 versus v3 CSV", "results/v3/v2_vs_v3.csv"),
    ("Capacity x tariff sweep CSV", "results/v3/capacity_tariff.csv"),
    ("Occupancy sensitivity CSV", "results/v3/occupancy.csv"),
    ("Submission checklist", "submission/SUBMISSION_CHECKLIST.md"),
    ("Project README", "README.md"),
)

ui.page_setup("Reports")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Reports")
st.caption("The files a reviewer needs, with what exists and what does not.")
ui.banner(scenario, seed, policy)

st.markdown("## Headline")
summary = ui.load_results("summary.csv")
if summary is None:
    st.warning("No results/summary.csv yet, so no headline can be quoted.")
else:
    latest = ui.latest_model(summary)
    match = latest[
        (latest["scenario"] == "A")
        & (latest["policy"] == "P0")
        & (latest["kpi"] == "spoilage_rate")
    ]
    if not match.empty:
        mean = float(match["mean"].iloc[0])
        low = float(match["ci_low"].iloc[0])
        high = float(match["ci_high"].iloc[0])
        st.markdown(
            f"In simulation (scenario A, seeds 1-20), P0 spoils **{100.0 * mean:.1f}%** "
            f"of receipts (95% CI {100.0 * low:.1f}-{100.0 * high:.1f}%). "
            f"Config hash `{config.config_hash}`."
        )
st.caption("Simulation results under stated assumptions, not field measurements.")

st.markdown("## Deliverables")
for label, relative in DELIVERABLES:
    path = ROOT / relative
    if path.exists():
        st.download_button(
            f"Download {label}",
            data=path.read_bytes(),
            file_name=path.name,
        )
    else:
        st.warning(f"{label} is not in the workspace yet: `{relative}`.")

st.markdown("## What is never claimed")
st.markdown(
    "- No real building was measured and no utility bill was read; every number is simulated.\n"
    "- The crop table, weather, arrivals and orders are tagged ASSUMPTIONs, listed on the Assumptions page.\n"
    "- Chilling injury is a damage multiplier behind a flag (v1 off, v2 on), not a claim about a real crop.\n"
    "- Where CoolNest does not beat the baseline, the result is reported as a FAIL."
)
