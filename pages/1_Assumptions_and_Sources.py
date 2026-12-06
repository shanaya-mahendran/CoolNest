"""Assumptions and Sources: every config parameter, its unit and its tag."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from params import registry_rows

ui.page_setup("Assumptions and Sources")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Assumptions and Sources")
st.caption("The single registry behind every number. Any value that refused a tag never loaded.")
ui.banner(scenario, seed, policy)

rows = registry_rows(config)
assumption_rows = [row for row in rows if row["tag"] == "ASSUMPTION"]
estimate_rows = [row for row in rows if row["tag"] == "ESTIMATE"]
source_rows = [row for row in rows if row["tag"] == "SOURCE"]

columns = st.columns(4)
columns[0].metric("Parameters", len(rows))
columns[1].metric("ASSUMPTION", len(assumption_rows))
columns[2].metric("ESTIMATE", len(estimate_rows))
columns[3].metric("SOURCE", len(source_rows))

st.write("")
frozen = bool(config.get("calibration.frozen"))
calibrated = float(config.get("life.life_scale"))
measured = float(config.get("calibration.p0_mean_spoilage"))
st.info(
    "Gate G3 calibration: "
    + (
        f"frozen. life_scale = {calibrated:.2f}, P0 mean spoilage in scenario A "
        f"{100.0 * measured:.1f}% over seeds 1-20 (target window 5-25%)."
        if frozen
        else "not yet frozen; run calibrate.py once and then freeze it."
    )
)

st.write("")
st.markdown("## ASSUMPTIONs (listed first)")
st.dataframe(
    pd.DataFrame(assumption_rows),
    hide_index=True,
    width="stretch",
    column_order=("parameter", "value", "unit", "tag", "reference / note"),
)

st.write("")
st.markdown("## ESTIMATEs (computed; method named)")
st.dataframe(
    pd.DataFrame(estimate_rows),
    hide_index=True,
    width="stretch",
    column_order=("parameter", "value", "unit", "tag", "reference / note"),
)

st.write("")
st.markdown("## SOURCEs (proposal references)")
st.dataframe(
    pd.DataFrame(source_rows),
    hide_index=True,
    width="stretch",
    column_order=("parameter", "value", "unit", "tag", "reference / note"),
)

st.write("")
st.caption(
    "Crop shelf-life and band values are starting ASSUMPTIONs to be checked against proposal "
    "references [6], [7], [8] and [21] before any field use. The loader refuses an untagged "
    "value, so nothing here is unattributed."
)
