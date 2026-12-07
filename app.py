"""CoolNest Dashboard: what is happening, what needs attention, what to do next."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import policies
import ui
from scenarios import SCENARIO_LABELS, build_scenario

ui.page_setup("Dashboard")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Dashboard")
st.caption("The command centre: six numbers, the coldest problem and the next action.")

# The thesis is computed from the v3 summary CSV, never typed in.
summary_csv = ui.load_results("summary.csv")
if summary_csv is not None:
    def _csv_mean(name: str, key: str, kpi_name: str) -> float | None:
        match = summary_csv[
            (summary_csv["scenario"] == name)
            & (summary_csv["policy"] == key)
            & (summary_csv["kpi"] == kpi_name)
        ]
        return float(match["mean"].iloc[0]) if len(match) else None

    p0_guard = _csv_mean("A", "P0", "batch_hours_out_band")
    p4_guard = _csv_mean("A", "P4", "batch_hours_out_band")
    p0_cost = _csv_mean("A", "P0", "cost_per_tonne_lkr")
    p4_cost = _csv_mean("A", "P4", "cost_per_tonne_lkr")
    if None not in (p0_guard, p4_guard, p0_cost, p4_cost):
        premium = (p4_cost - p0_cost) / p0_cost * 100.0
        st.markdown(
            f"**A safety-first controller:** excursions cut from {p0_guard:,.1f} to "
            f"{p4_guard:,.1f} batch-hours at a {premium:,.1f}% cost-per-tonne premium "
            "(scenario A, flat tariff); spoilage and tariff gains are small."
        )

if scenario == "A":
    st.caption(
        "Scenario A has a flat tariff, so tariff-aware cooling cannot show here: "
        "see Energy (scenario B)."
    )
ui.banner(scenario, seed, policy)

scenario_object = build_scenario(scenario, config)
bands: dict[str, tuple[float, float, str]] = {}
for entry in config.section(f"zones.{scenario_object.zone_set}").values():
    bands[str(entry["id"]["value"])] = (
        float(entry["band_min_c"]["value"]),
        float(entry["band_max_c"]["value"]),
        str(entry["name"]["value"]),
    )

run = ui.get_run(scenario, policy, seed, config.config_hash)
baseline = ui.get_run(scenario, "P0", seed, config.config_hash)
values = run["kpis"]
base = baseline["kpis"]
days = float(config.get("sim.days"))

at_risk = ui.batches_at_risk(run)
at_risk_base = ui.batches_at_risk(baseline)

columns = st.columns(6)
cards = [
    (
        "Out-of-band batch-hours (guardrail)",
        f"{values['batch_hours_out_band']:,.0f}",
        f"P0s {base['batch_hours_out_band']:,.0f} batch-h",
        ui.COLOURS["arctic500"],
    ),
    (
        "Spoiled kg",
        f"{values['spoiled_kg']:,.0f} kg",
        f"P0s {base['spoiled_kg']:,.0f} kg",
        ui.COLOURS["critical"] if values["spoiled_kg"] else ui.COLOURS["safe"],
    ),
    (
        "Unmet kg",
        f"{values['unmet_kg']:,.0f} kg",
        f"P0s {base['unmet_kg']:,.0f} kg",
        ui.COLOURS["forest900"],
    ),
    (
        "Energy per day",
        f"{values['kwh'] / days:,.0f} kWh",
        f"P0 {base['kwh'] / days:,.0f} kWh",
        ui.COLOURS["forest700"],
    ),
    (
        "Cost per day",
        ui.format_lkr(values["cost_lkr"] / days),
        f"P0 {ui.format_lkr(base['cost_lkr'] / days)}",
        ui.COLOURS["forest900"],
    ),
    (
        "Batches at risk",
        f"{at_risk}",
        f"P0 {at_risk_base} (remaining life under 30%)",
        ui.COLOURS["critical"] if at_risk else ui.COLOURS["safe"],
    ),
]
for column, (label, value, delta, accent) in zip(columns, cards):
    column.markdown(ui.kpi_card(label, value, delta, accent=accent), unsafe_allow_html=True)

st.write("")

left, right = st.columns([8, 4])

with left:
    temperatures = run["temperatures"]
    figure = go.Figure()
    for zone_id, (low, high, name) in bands.items():
        zone_rows = temperatures[temperatures["zone_id"] == zone_id]
        if zone_rows.empty:
            continue
        figure.add_trace(
            go.Scatter(
                x=zone_rows["t_h"],
                y=np.full(len(zone_rows), low),
                mode="lines",
                line=dict(width=0),
                hoverinfo="skip",
                showlegend=False,
            )
        )
        figure.add_trace(
            go.Scatter(
                x=zone_rows["t_h"],
                y=np.full(len(zone_rows), high),
                mode="lines",
                line=dict(width=0),
                fill="tonexty",
                fillcolor="rgba(230,244,250,0.55)" if zone_id.endswith("1") else "rgba(227,241,233,0.55)",
                hoverinfo="skip",
                showlegend=False,
            )
        )
    for zone_id, (low, high, name) in bands.items():
        zone_rows = temperatures[temperatures["zone_id"] == zone_id]
        if zone_rows.empty:
            continue
        figure.add_trace(
            go.Scatter(
                x=zone_rows["t_h"],
                y=zone_rows["temp_c"],
                mode="lines",
                name=f"{zone_id} · {name} ({low:.0f}-{high:.0f} °C)",
                line=dict(
                    color=ui.COLOURS["arctic500"] if zone_id.endswith("1") else ui.COLOURS["forest700"],
                    width=2,
                ),
            )
        )
    ui.chart_style(figure, "Zone temperature against each crop safe band", "zone temperature (°C)", height=340)
    st.plotly_chart(figure, width="stretch")
    st.caption("Shaded bands are the zone safe bands; a line leaving its band is counted by the guardrail KPI.")

    risk_table = pd.DataFrame(
        [
            {
                "Batch": row["id"],
                "Crop": row["crop"],
                "kg": round(float(row["kg"]), 0),
                "Remaining life": 100.0 * float(row["remaining_life_frac"]),
                "Slot": row["slot_id"] or "staging",
            }
            for row in run["final_batches"]
        ]
    )
    if not risk_table.empty:
        risk_table = risk_table.sort_values("Remaining life")
        histogram = go.Figure()
        for label, low, high, colour in (
            ("Critical", 0.0, 0.2, ui.COLOURS["critical"]),
            ("Watch", 0.2, 0.5, "#E0A100"),
            ("Safe", 0.5, 1.0001, ui.COLOURS["forest700"]),
        ):
            subset = [
                row["remaining_life_frac"]
                for row in run["final_batches"]
                if low <= float(row["remaining_life_frac"]) < high
            ]
            if subset:
                histogram.add_trace(
                    go.Histogram(
                        x=[100.0 * value for value in subset],
                        name=f"{label} ({len(subset)})",
                        marker_color=colour,
                        xbins=dict(start=0, end=100, size=10),
                    )
                )
        ui.chart_style(histogram, "Remaining-life distribution at the end of the run", "batches", height=300)
        histogram.update_layout(barmode="stack")
        histogram.update_xaxes(title_text="remaining life (%)")
        st.plotly_chart(histogram, width="stretch")
        st.dataframe(
            risk_table.round(0),
            hide_index=True,
            width="stretch",
            column_config={
                "Remaining life": st.column_config.NumberColumn(
                    "Remaining life (%)", format="%.0f"
                )
            },
        )
        st.caption("Sorted by remaining life. Under 20% is critical, under 50% is watch.")
    else:
        st.caption("No batches remain at the end of this run; try another seed.")

with right:
    st.markdown("## Recommendations (logged for audit)")
    st.caption(
        "These recommendations are logged for audit only: they do not change the run. "
        "Accept and Override in the Live Room change the engine."
    )
    logged = st.session_state.get("actions", [])
    st.markdown(f"Actions logged this session: **{len(logged)}**")
    st.page_link(
        "pages/7_Live_Room.py",
        label="Open the Live Room to Accept or Override (changes the engine)",
    )

    cards_to_show: list[tuple[str, str, str]] = []
    critical_batches = sorted(
        (row for row in run["final_batches"] if float(row["remaining_life_frac"]) < 0.2),
        key=lambda row: float(row["remaining_life_frac"]),
    )
    if critical_batches:
        first = critical_batches[0]
        cards_to_show.append(
            (
                "Critical",
                f"Batch {first['id']} · {first['crop']} · "
                f"{100.0 * float(first['remaining_life_frac']):.0f}% life left",
                "Prioritise dispatch: it has the lowest remaining life of all dispatched batches.",
            )
        )
    watch_batches = sorted(
        (
            row
            for row in run["final_batches"]
            if 0.2 <= float(row["remaining_life_frac"]) < 0.5
        ),
        key=lambda row: float(row["remaining_life_frac"]),
    )
    if watch_batches:
        first = watch_batches[0]
        cards_to_show.append(
            (
                "Watch",
                f"Batch {first['id']} · {first['crop']} · "
                f"{100.0 * float(first['remaining_life_frac']):.0f}% life left",
                "Move it nearer the door so the next pick list finds it first.",
            )
        )
    staged = [row for row in run["final_batches"] if row["status"] == "staged"]
    if staged:
        cards_to_show.append(
            (
                "Watch",
                f"No safe slot for {len(staged)} batch(es)",
                "The batch waits on the staging lane at ambient temperature; a supervisor must free a compatible slot.",
            )
        )
    for zone_id, temperature in run["final_temps"].items():
        low, high, _name = bands[zone_id]
        if temperature > high:
            cards_to_show.append(
                (
                    "Critical",
                    f"Zone {zone_id} at {temperature:.1f} °C, above its band top {high:.1f} °C",
                    "Open the doors less; the engine's safety override is already cooling.",
                )
            )
    if values["overrides"] > 0:
        cards_to_show.append(
            (
                "Watch",
                f"Safety override fired {values['overrides']:.0f} time(s)",
                "A batch approached its limit or a zone approached its band top; cost is ignored when this fires.",
            )
        )
    if not cards_to_show:
        cards_to_show.append(("Safe", "No batch is at risk", "Every stored batch is inside the watch line."))

    for level, title, why in cards_to_show[:5]:
        colour = ui.COLOURS["critical"] if level == "Critical" else "#E0A100" if level == "Watch" else ui.COLOURS["safe"]
        st.markdown(
            f"<div class='cn-decision' style='border-left-color:{colour}'>"
            f"<p><span class='level'>{level}</span> · {title}</p>"
            f"<p class='why'>Why: {why}</p></div>",
            unsafe_allow_html=True,
        )
        accept, override = st.columns(2)
        key_base = f"{level}-{title}"
        if accept.button("Log accept", key=f"accept-{key_base}", width="stretch"):
            st.session_state.setdefault("actions", []).append(
                {"action": "accept", "card": title, "role": st.session_state.get("role", "Reviewer")}
            )
            st.toast("Logged for audit; the run did not change.")
        reason = override.selectbox(
            "Override reason",
            ["Buyer request", "Quality check", "Space", "Other"],
            key=f"reason-{key_base}",
        )
        if override.button("Log override…", key=f"override-{key_base}", width="stretch"):
            st.session_state.setdefault("actions", []).append(
                {"action": f"override ({reason})", "card": title, "role": st.session_state.get("role", "Reviewer")}
            )
            st.toast("Logged for audit; the run did not change.")

st.write("")
with st.expander("Session action log (UI only, not the simulator event log)"):
    actions = st.session_state.get("actions", [])
    if actions:
        st.dataframe(pd.DataFrame(actions), width="stretch")
    else:
        st.caption(
            "No action logged yet. These are UI decisions for the audit trail; KPIs "
            "never read them."
        )

st.write("")
low, high = st.columns([1, 1])
with low:
    energy = run["events"][run["events"]["type"] == "energy"]
    if not energy.empty:
        cumulative = energy.groupby("t_h", as_index=False)["cost_lkr"].sum().sort_values("t_h")
        cumulative["cumulative_lkr"] = cumulative["cost_lkr"].cumsum()
        figure = go.Figure()
        figure.add_trace(
            go.Scatter(
                x=cumulative["t_h"],
                y=cumulative["cumulative_lkr"],
                mode="lines",
                name=policies.POLICY_LABELS[policy],
                line=dict(color=policies.POLICY_COLOURS[policy], width=3 if policy == "P4" else 2),
            )
        )
        base_energy = baseline["events"][baseline["events"]["type"] == "energy"]
        if not base_energy.empty:
            base_cumulative = base_energy.groupby("t_h", as_index=False)["cost_lkr"].sum().sort_values("t_h")
            base_cumulative["cumulative_lkr"] = base_cumulative["cost_lkr"].cumsum()
            figure.add_trace(
                go.Scatter(
                    x=base_cumulative["t_h"],
                    y=base_cumulative["cumulative_lkr"],
                    mode="lines",
                    name="P0 baseline",
                    line=dict(color=policies.POLICY_COLOURS["P0"], width=2),
                )
            )
        ui.chart_style(figure, "Cumulative electricity cost, same seed", "cost (LKR)", height=300)
        st.plotly_chart(figure, width="stretch")
        st.caption(
            f"CoolNest cost per tonne {ui.format_lkr(values['cost_per_tonne_lkr'])}; "
            f"P0 {ui.format_lkr(base['cost_per_tonne_lkr'])}. kWh and cost are kept separate."
        )

with high:
    st.markdown("## Measurement strip")
    st.markdown(
        ui.kpi_card(
            "Spoilage rate",
            f"{100.0 * values['spoilage_rate']:.1f}%",
            f"P0 {100.0 * base['spoilage_rate']:.1f}% (scenario A tests spoilage)",
            accent=ui.COLOURS["critical"] if values["spoilage_rate"] > 0.25 else ui.COLOURS["safe"],
        ),
        unsafe_allow_html=True,
    )
    st.write("")
    st.markdown(
        ui.kpi_card(
            "Guardrail · batch-hours outside band",
            f"{values['batch_hours_out_band']:,.0f}",
            f"P0 {base['batch_hours_out_band']:,.0f}; must not exceed P0",
            accent=ui.COLOURS["arctic500"],
        ),
        unsafe_allow_html=True,
    )
    st.write("")
    st.markdown(
        ui.kpi_card(
            "kWh per tonne",
            f"{values['kwh_per_tonne']:.1f}",
            f"P0 {base['kwh_per_tonne']:.1f}; pre-cooling can raise kWh",
            accent=ui.COLOURS["forest700"],
        ),
        unsafe_allow_html=True,
    )
    ticks = int(config.get("sim.days")) * 24.0 / float(config.get("sim.tick_h"))
    override_now = float(values["overrides"])
    override_base = float(base["overrides"])
    st.caption(
        f"Safety overrides: {override_now:.0f} ({100.0 * override_now / ticks:.1f}% of "
        f"{ticks:,.0f} ticks) vs P0s {override_base:.0f} "
        f"({100.0 * override_base / ticks:.1f}%). An override is one tick where a batch "
        "is near its damage limit or a zone is near its band top, so every cooling "
        "stage runs regardless of price."
    )
    st.caption(
        "Every value here is read from this run's event log, never typed in. "
        "Assumptions and sources are on the Assumptions page."
    )

# ---------------------------------------------------------------------------
# v3 instrumentation (scenario F). In every other scenario there is no sensor
# model, so the chips say so and the section does not appear.
# ---------------------------------------------------------------------------
st.write("")
st.markdown("## Zone status")
if run.get("sensors") is None:
    st.caption(
        "Sensors: perfect readings (noise 0) in scenarios A-E; noise and faults only "
        "in scenario F."
    )
zone_columns = st.columns(max(1, len(run["final_temps"])))
for column, (zone_id, temperature) in zip(zone_columns, sorted(run["final_temps"].items())):
    low_band, high_band, _name = bands[zone_id]
    column.markdown(
        ui.zone_chip(zone_id, run, (low_band, high_band), float(temperature)),
        unsafe_allow_html=True,
    )

sensor_frame = run.get("sensors")
if sensor_frame is not None and len(sensor_frame):
    st.write("")
    st.markdown("## Instrumentation — what the controller saw")
    st.caption(
        "Scenario F adds a sensor layer: 0.15 °C noise and, in every zone, one dropout, "
        "one stuck reading and one spike window. Shaded bands are ground-truth faults; "
        "✕ marks a tick P4's validation layer did not trust. KPIs always use the true "
        "line, never the reading."
    )
    fault_zones = sorted({zone for _kind, zone, _start, _end in run.get("faults", [])})
    chosen_zone = st.selectbox(
        "Zone to inspect",
        fault_zones or sorted(sensor_frame["zone_id"].unique()),
        index=0,
        key="instrument-zone",
    )
    subset = sensor_frame[sensor_frame["zone_id"] == chosen_zone]
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=subset["t_h"], y=subset["true_c"], name="true temperature",
            line=dict(color="#0B1F33", width=3),
        )
    )
    figure.add_trace(
        go.Scatter(
            x=subset["t_h"], y=subset["reading_c"], name="sensor reading",
            line=dict(color="#C23B3B", width=1, dash="dot"),
        )
    )
    figure.add_trace(
        go.Scatter(
            x=subset["t_h"], y=subset["control_c"], name="control temperature",
            line=dict(color=policies.POLICY_COLOURS["P4"], width=2),
        )
    )
    for kind, zone, start_h, end_h in run.get("faults", []):
        if zone == chosen_zone:
            figure.add_vrect(
                x0=start_h, x1=end_h, fillcolor="#C23B3B", opacity=0.10,
                line_width=0, annotation_text=kind, annotation_position="top left",
            )
    flagged = subset[subset["status"].isin(["FAULT-SUSPECT", "ESTIMATE"])]
    if len(flagged):
        figure.add_trace(
            go.Scatter(
                x=flagged["t_h"], y=flagged["true_c"], mode="markers",
                name="not trusted", marker=dict(symbol="x", size=6, color="#C23B3B"),
            )
        )
    ui.chart_style(figure, f"Zone {chosen_zone}: truth, reading and control", "°C", height=360)
    figure.update_yaxes(title_text="°C")
    st.plotly_chart(figure, width="stretch")

    flags_seen = run["events"][run["events"]["type"] == "sensor_flag"]
    if len(flags_seen):
        st.markdown("### Sensor-fault alerts")
        st.caption("Every alert carries the check that raised it, so it can be argued with.")
        for row in flags_seen.head(6).itertuples():
            st.markdown(
                f"<div class='cn-decision' style='border-left-color:{ui.COLOURS['critical']}'>"
                f"<p><span class='level'>Watch</span> · Zone {row.zone_id} at "
                f"{row.t_h:.1f} h — {row.detail}</p>"
                f"<p class='why'>Why: the layer stopped trusting this zone's reading, so "
                f"the controller runs on the thermal-model estimate with a 0.5 °C safety "
                f"margin until four consecutive readings agree again.</p></div>",
                unsafe_allow_html=True,
            )
    else:
        st.caption(
            "No sensor flag on this run. Select scenario F in the sidebar to see the "
            "validation layer work."
        )
