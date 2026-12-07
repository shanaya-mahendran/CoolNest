"""Fault Demo: scenario F replayed for the four policies that treat faults differently.

For one seed the page runs P0 naive, P0f fail-safe, P4nv (P4 without validation) and
P4, and shows, per zone, the true temperature, the sensor reading and the temperature
the controller acted on, with the ground-truth fault windows shaded. The table beside
it is the cost of each behaviour: out-of-band batch-hours, spoilage and energy.

This is the page for the demo video: the same exogenous run, four ways of believing a
broken sensor.
"""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

import ui

ui.page_setup("Fault Demo")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Fault Demo — what a broken sensor costs")
st.caption(
    "Scenario F is layout A with a 0.15 °C noise floor and, in every zone, one dropout "
    "(6 h), one stuck reading (4 h) and one spike window (12 h, 2 % of ticks, ±1 °C). "
    "All four policies see exactly the same faults and the same arrivals. Sensors: "
    "perfect readings (noise 0) in scenarios A-E; noise and faults only in scenario F."
)
ui.banner(scenario, seed, policy)

DEMO_POLICIES = ("P0", "P0f", "P4nv", "P4")
LABELS = {
    "P0": "P0 naive (holds the last reading)",
    "P0f": "P0f fail-safe (stage 1 while stale)",
    "P4nv": "P4nv (agent cooling, no validation)",
    "P4": "P4 (validation + estimate)",
}

left, right = st.columns([2, 1])
with right:
    st.markdown("### What each approach costs")
    rows = []
    for key in DEMO_POLICIES:
        run = ui.get_run("F", key, seed, config.config_hash)
        kpis = run["kpis"]
        rows.append(
            {
                "Policy": key,
                "Out-of-band h": f"{kpis['batch_hours_out_band']:,.1f}",
                "Spoilage": f"{100 * kpis['spoilage_rate']:.1f}%",
                "kWh/t": f"{kpis['kwh_per_tonne']:,.1f}",
            }
        )
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(
        "Out-of-band batch-hours count stored batches sitting outside their crop's safe "
        "band, from the true temperature — never from the reading."
    )

    runs = {key: ui.get_run("F", key, seed, config.config_hash) for key in DEMO_POLICIES}
    faults = runs["P4"].get("faults") or []
    if faults:
        st.markdown("### Ground-truth faults this seed")
        st.dataframe(
            [
                {
                    "Zone": zone,
                    "Fault": kind,
                    "Start (h)": round(start, 1),
                    "End (h)": round(end, 1),
                }
                for kind, zone, start, end in faults
            ],
            hide_index=True,
            width="stretch",
        )

with left:
    zones = sorted(
        {
            zone_id
            for key in DEMO_POLICIES
            for zone_id in ui.get_run("F", key, seed, config.config_hash)["final_temps"]
        }
    )
    chosen = st.selectbox("Zone", zones, index=0)
    figure = go.Figure()
    colours = {"P0": "#78909C", "P0f": "#5C6BC0", "P4nv": "#8BC34A", "P4": "#1F6B45"}
    first = runs[DEMO_POLICIES[0]]["sensors"]
    if first is not None and len(first):
        truth = first[first["zone_id"] == chosen]
        figure.add_trace(
            go.Scatter(
                x=truth["t_h"], y=truth["true_c"], name="true temperature",
                line=dict(color="#0B1F33", width=3),
            )
        )
        figure.add_trace(
            go.Scatter(
                x=truth["t_h"], y=truth["reading_c"], name="sensor reading",
                line=dict(color="#C23B3B", width=1, dash="dot"),
            )
        )
        for key in DEMO_POLICIES:
            frame = runs[key]["sensors"]
            subset = frame[frame["zone_id"] == chosen]
            figure.add_trace(
                go.Scatter(
                    x=subset["t_h"], y=subset["control_c"],
                    name=f"control ({key})",
                    line=dict(color=colours[key], width=2),
                )
            )
        for kind, zone, start, end in faults:
            if zone != chosen:
                continue
            figure.add_vrect(
                x0=start, x1=end, fillcolor="#C23B3B", opacity=0.10, line_width=0,
                annotation_text=kind, annotation_position="top left",
            )
        for row in truth[truth["status"] == "FAULT-SUSPECT"].itertuples():
            figure.add_trace(
                go.Scatter(
                    x=[row.t_h], y=[row.true_c], mode="markers", showlegend=False,
                    marker=dict(symbol="x", size=7, color="#C23B3B"),
                    hovertext=f"flagged at {row.t_h:.1f} h",
                )
            )
    # Six traces need a legend, and a legend on top would sit on the chart title, so
    # the title is dropped (the caption under the chart names it) and the legend goes
    # in one row above the plot area.
    ui.chart_style(figure, "", "°C", height=430)
    figure.update_layout(
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(size=10)),
        margin=dict(t=78, b=10),
    )
    figure.update_yaxes(title_text="°C")
    st.plotly_chart(figure, width="stretch")
    st.markdown(f"**Zone {chosen}: true temperature, sensor reading and each policy's control temperature**")
    st.caption(
        "Shaded windows are ground-truth faults; ✕ marks a tick where the validation "
        "layer did not trust the reading. During a dropout the reading is absent, so "
        "the naive policies repeat their last value while P4 carries an estimate from "
        "the thermal model."
    )

st.caption(ui.STATEMENT)
