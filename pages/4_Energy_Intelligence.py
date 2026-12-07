"""Energy Intelligence: the tariff, the cooling stages and the honeybee agent ladder."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import agents
import policies
import thermal
import ui

ui.page_setup("Energy Intelligence")
config = ui.get_config()
# First visit lands on B: the flat-tariff scenarios cannot show tariff-aware cooling.
if not st.session_state.get("energy_default_done"):
    st.session_state["scenario"] = "B"
    st.session_state["energy_default_done"] = True
scenario, seed, policy = ui.sidebar()

st.markdown("# Energy Intelligence")
st.caption("When power is bought, which stages run, and why the agents switch.")
ui.banner(scenario, seed, policy)
st.caption(
    "Rooms hold near their band floor by design: cooling stops at the residents' "
    "minimum temperature. The zero-excursion result therefore depends on rooms whose "
    "bands sit inside the crop bands."
)

run = ui.get_run(scenario, policy, seed, config.config_hash)
baseline = ui.get_run(scenario, "P0", seed, config.config_hash)
values, base = run["kpis"], baseline["kpis"]

st.markdown("## Tariff across the day")
periods = [
    ("Off-peak", 0.0, 5.5, "#E6F4FA", "dotted"),
    ("Day", 5.5, 18.5, ui.COLOURS["forest100"], "solid"),
    ("Peak", 18.5, 22.5, "#FFF1CC", "hatched"),
    ("Off-peak", 22.5, 24.0, "#E6F4FA", "dotted"),
]
figure = go.Figure()
for label, start, end, colour, pattern in periods:
    figure.add_trace(
        go.Bar(
            x=[end - start],
            y=[1],
            base=[start],
            orientation="h",
            name=label,
            marker=dict(color=colour, line=dict(color="#D5E0DB", width=1), pattern=dict(shape="/" if pattern == "hatched" else "")),
            hoverinfo="skip",
            showlegend=False,
        )
    )
    figure.add_annotation(x=0.5 * (start + end), y=1.25, text=label, showarrow=False, font=dict(size=11, color=ui.COLOURS["text"]))
ratio_peak = "2.0 stress" if scenario == "B-stress" else "1.2 base"
figure.add_annotation(
    x=12.0,
    y=0.35,
    text=f"Day : peak : off-peak = 1 : {ratio_peak} : 0.5",
    showarrow=False,
    font=dict(size=12, color=ui.COLOURS["muted"]),
)
ui.chart_style(figure, "Tariff periods across the day", "", height=240)
st.caption("PUCSL periods: peak 18:30-22:30, day 05:30-18:30, off-peak otherwise.")
figure.update_yaxes(visible=False, range=[0, 1.5])
figure.update_xaxes(range=[0, 24], title_text="clock hour", dtick=3)
st.plotly_chart(figure, width="stretch")
st.caption("Off-peak is hatched as well as lighter, so the bands work in greyscale too.")

st.write("")
left, right = st.columns([3, 2])
with left:
    energy = run["events"][run["events"]["type"] == "energy"].copy()
    if not energy.empty:
        energy["day"] = (energy["t_h"] // 24.0).astype(int)
        day_choice = st.selectbox("Cooling timeline for day", sorted(energy["day"].unique()), index=1)
        shown = energy[energy["day"] == day_choice]
        figure = go.Figure()
        for zone_id, zone_rows in shown.groupby("zone_id"):
            figure.add_trace(
                go.Scatter(
                    x=zone_rows["t_h"],
                    y=zone_rows["stages_on"],
                    mode="lines",
                    line_shape="hv",
                    name=f"{zone_id} stages on",
                    line=dict(color=ui.COLOURS["forest700"] if zone_id.endswith("2") else ui.COLOURS["arctic500"], width=2),
                )
            )
        ui.chart_style(figure, "Cooling stages from the engine output", "stages on", height=300)
        figure.update_yaxes(dtick=1, range=[-0.2, 2.2])
        st.plotly_chart(figure, width="stretch")
        st.caption("Stage counts are read from the log's energy events, not from the UI.")

with right:
    st.markdown("## kWh and cost")
    st.markdown(
        ui.kpi_card(
            "Electricity used",
            f"{values['kwh']:,.0f} kWh",
            f"P0 {base['kwh']:,.0f} kWh · {values['kwh_per_tonne']:.1f} kWh/t vs P0 {base['kwh_per_tonne']:.1f}",
            accent=ui.COLOURS["forest700"],
        ),
        unsafe_allow_html=True,
    )
    st.write("")
    st.markdown(
        ui.kpi_card(
            "Electricity cost",
            ui.format_lkr(values["cost_lkr"]),
            f"P0 {ui.format_lkr(base['cost_lkr'])} · {ui.format_lkr(values['cost_per_tonne_lkr'])}/t vs P0 {ui.format_lkr(base['cost_per_tonne_lkr'])}/t",
            accent=ui.COLOURS["forest900"],
        ),
        unsafe_allow_html=True,
    )
    st.write("")
    st.markdown(
        ui.kpi_card(
            "Peak-period share",
            f"{100.0 * values['peak_share']:.1f}%",
            f"P0 {100.0 * base['peak_share']:.1f}% · target at least 30% lower",
            accent=ui.COLOURS["arctic500"],
        ),
        unsafe_allow_html=True,
    )
    st.caption("Pre-cooling can raise kWh: that is why the two numbers are never merged.")

st.write("")
st.markdown("## The honeybee ladder")
zone_ids = sorted(run["final_temps"])
zone_choice = st.selectbox("Zone", zone_ids)
state = ui.get_state(scenario, policy, seed, config.config_hash)
zone = state.zone(zone_choice)
stimulus = agents.stimulus(state, zone)
pi_value = thermal.tariff_factor(state.t_h % 24.0, config, state.tariff_case)
thresholds = agents.build_agents(config, "spread")

ladder = go.Figure()
for index, threshold in enumerate(thresholds):
    ladder.add_trace(
        go.Scatter(
            x=[0.0, 1.0],
            y=[threshold, threshold],
            mode="lines",
            line=dict(color=ui.COLOURS["border"], width=2),
            showlegend=False,
        )
    )
    ladder.add_annotation(
        x=1.03,
        y=threshold,
        text=f"θ{index + 1} = {threshold:.2f}",
        showarrow=False,
        font=dict(size=11, color=ui.COLOURS["muted"]),
    )
ladder.add_trace(
    go.Scatter(
        x=[0.0, 1.0],
        y=[stimulus * pi_value, stimulus * pi_value],
        mode="lines",
        name=f"stimulus x tariff factor ({stimulus:.2f} x {pi_value:.2f})",
        line=dict(color=ui.COLOURS["forest700"], width=3, dash="dash"),
    )
)
ladder.add_trace(
    go.Scatter(
        x=[0.5],
        y=[stimulus],
        mode="markers",
        name=f"stimulus s = {stimulus:.2f}",
        marker=dict(color=ui.COLOURS["arctic500"], size=12),
    )
)
ui.chart_style(ladder, f"Agent thresholds, stimulus and the tariff shift in {zone_choice}", "stimulus / threshold", height=300)
ladder.update_xaxes(visible=False, range=[0, 1.25])
st.plotly_chart(ladder, width="stretch")
votes = agents.on_votes(thresholds, stimulus, pi_value, bool(config.get("agents.stochastic")), float(config.get("agents.steepness_n")))
st.caption(
    f"Agents ON: {votes} of {len(thresholds)} at {zone.temp_c:.2f} °C "
    f"(band {zone.band_min_c:.0f}-{zone.band_max_c:.0f} °C)."
)
st.caption(
    f"Tariff factor {pi_value:.2f}: above 1 suppresses cooling at peak; below 1 pre-cools off-peak."
)

st.write("")
st.markdown("#### Where the analogy breaks")
st.markdown(
    "A bee colony only removes heat, while produce also has a chilling floor, so every "
    "zone needs a two-sided band. A hive has no price signal, so the tariff shift here "
    "is engineered rather than biological. Diverse bee thresholds are genetic and not "
    "cost-optimised, so the ablation (P3 vs P3h) tests whether the diversity adds any "
    "stability in a room with only two stages."
)
