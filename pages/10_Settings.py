"""Settings: every run setting, read-only, with its provenance tag."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from params import registry_rows

ui.page_setup("Settings")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Settings")
st.caption(
    "Read-only: every value is tagged in config.yaml, and changing it there changes "
    "the config hash."
)
ui.banner(scenario, seed, policy)

rows = registry_rows(config)


def section(prefixes: tuple[str, ...]) -> pd.DataFrame:
    selected = [
        row
        for row in rows
        if any(str(row["parameter"]).startswith(prefix) for prefix in prefixes)
    ]
    return pd.DataFrame(
        selected, columns=("parameter", "value", "unit", "tag", "reference / note")
    )


metrics = st.columns(4)
metrics[0].metric("Parameters", len(rows))
metrics[1].metric("ASSUMPTION", sum(1 for row in rows if row["tag"] == "ASSUMPTION"))
metrics[2].metric("ESTIMATE", sum(1 for row in rows if row["tag"] == "ESTIMATE"))
metrics[3].metric("SOURCE", sum(1 for row in rows if row["tag"] == "SOURCE"))

st.write("")
st.markdown("## Run settings")
st.dataframe(section(("sim.",)), hide_index=True, width="stretch")

st.write("")
st.markdown("## Calibration (frozen)")
st.markdown(
    f"life_scale = {float(config.get('life.life_scale')):.2f}, "
    f"frozen = {bool(config.get('calibration.frozen'))}, "
    f"measured P0 spoilage = {100.0 * float(config.get('calibration.p0_mean_spoilage')):.1f}%."
)
st.dataframe(section(("life.", "calibration.")), hide_index=True, width="stretch")

st.write("")
st.markdown("## Tariff")
st.dataframe(section(("tariff.",)), hide_index=True, width="stretch")

st.write("")
st.markdown("## Zones and thermal model")
st.dataframe(
    section(("zones.", "thermal.", "weather.")), hide_index=True, width="stretch"
)

st.write("")
st.markdown("## Crops")
st.dataframe(section(("crops.",)), hide_index=True, width="stretch")

st.write("")
st.markdown("## Agents and learning")
st.dataframe(section(("agents.", "learning.")), hide_index=True, width="stretch")

st.write("")
st.markdown("## Scenarios, arrivals, orders and slotting")
st.dataframe(
    section(("scenarios.", "arrivals.", "orders.", "slotting.")),
    hide_index=True,
    width="stretch",
)

st.caption(
    f"Config hash {config.config_hash}. The role in the sidebar is a session label only; "
    "no setting can be edited from this page."
)
