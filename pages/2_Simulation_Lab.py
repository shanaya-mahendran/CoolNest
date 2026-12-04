"""Simulation Lab: scenario and seed, one live run, and the stored 20-seed results."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import kpis
import policies
import ui
from scenarios import SCENARIO_LABELS, SCENARIO_NAMES, build_scenario

ui.page_setup("Simulation Lab")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Simulation Lab")
st.caption("The showstopper: pick a case, run it live, and read what the CSVs already hold.")
ui.banner(scenario, seed, policy)

with st.form("simulation-form"):
    first, second = st.columns([2, 1])
    chosen_scenario = first.selectbox(
        "Scenario",
        list(SCENARIO_NAMES),
        index=list(SCENARIO_NAMES).index(scenario),
        format_func=lambda name: SCENARIO_LABELS[name],
    )
    chosen_seed = second.slider("Seed", 1, 20, int(seed))
    tariff_choice = "base"
    if chosen_scenario.startswith("B"):
        tariff_choice = st.radio(
            "Tariff case", ["base (1 : 1.2 : 0.5)", "stress (1 : 2 : 0.5)"], horizontal=True
        )
        chosen_scenario = "B" if tariff_choice.startswith("base") else "B-stress"
    chosen_policies = st.multiselect(
        "Policies",
        list(policies.POLICY_ORDER),
        default=["P0", "P3", "P3h", "P4"],
        format_func=lambda key: policies.POLICY_LABELS[key],
    )
    submitted = st.form_submit_button("Run simulation", type="primary")

if submitted:
    st.session_state["lab"] = {
        "scenario": chosen_scenario,
        "seed": int(chosen_seed),
        "policies": [key for key in policies.POLICY_ORDER if key in chosen_policies],
    }

lab = st.session_state.get(
    "lab",
    {"scenario": scenario, "seed": int(seed), "policies": ["P0", "P3", "P3h", "P4"]},
)
lab_scenario = lab["scenario"]
lab_seed = int(lab["seed"])
lab_policies = lab["policies"] or ["P0", "P4"]

runs = {
    key: ui.get_run(lab_scenario, key, lab_seed, config.config_hash)
    for key in lab_policies
}

st.write("")
st.markdown("## Policy reference (always visible)")
st.dataframe(
    pd.DataFrame(
        [
            {
                "Policy": policies.POLICY_LABELS[key],
                "Slotting": policies.get_policy(key).slotting.replace("_", " "),
                "Picking": policies.get_policy(key).picking.upper(),
                "Cooling": policies.get_policy(key).cooling.replace("_", " "),
            }
            for key in policies.POLICY_ORDER
        ]
    ),
    hide_index=True,
    width="stretch",
)

summary_csv = ui.load_results("summary.csv")
ablation_csv = ui.load_results("ablation.csv")
sensitivity_csv = ui.load_results("sensitivity.csv")

tabs = st.tabs(["Summary", "Side-by-side replay", "Ablation", "Sensitivity", "Reproduce"])

with tabs[0]:
    rows = []
    for key in lab_policies:
        values = runs[key]["kpis"]
        rows.append(
            {
                "Policy": policies.POLICY_LABELS[key],
                "Spoiled %": 100.0 * values["spoilage_rate"],
                "kWh/t": values["kwh_per_tonne"],
                "LKR/t": values["cost_per_tonne_lkr"],
                "Peak share %": 100.0 * values["peak_share"],
                "Out-of-band batch-h": values["batch_hours_out_band"],
                "Overrides": values["overrides"],
                "Stage changes": values["stage_changes"],
            }
        )
    st.dataframe(pd.DataFrame(rows).round(1), hide_index=True, width="stretch")
    st.caption(
        f"One live seed: scenario {lab_scenario}, seed {lab_seed}. "
        "kWh and cost are shown separately because pre-cooling can raise kWh."
    )

    if summary_csv is not None:
        stored = summary_csv[
            (summary_csv["scenario"] == lab_scenario)
            & (summary_csv["policy"].isin(lab_policies))
            & (summary_csv["version"] == "v2")
        ]
        if not stored.empty:
            st.markdown("### Stored 20-seed means with 95% intervals (v2 model)")
            table_rows: dict[str, dict[str, str]] = {}
            for key in lab_policies:
                subset = stored[stored["policy"] == key]
                if subset.empty:
                    continue
                cells: dict[str, str] = {}
                for kpi_name, (column, scale) in kpis.KPI_COLUMNS.items():
                    match = subset[subset["kpi"] == kpi_name]
                    if match.empty:
                        continue
                    mean = scale * float(match["mean"].iloc[0])
                    low = scale * float(match["ci_low"].iloc[0])
                    high = scale * float(match["ci_high"].iloc[0])
                    cells[column] = f"{mean:.2f} [{low:.2f}, {high:.2f}]"
                table_rows[policies.POLICY_LABELS[key]] = cells
            st.dataframe(pd.DataFrame.from_dict(table_rows, orient="index"), width="stretch")
            st.caption(
                "Policy rows, KPI columns; each cell is the mean with its 95% t-interval "
                "in brackets over 20 seeds. No cell is a single run, and the unit is in "
                "the column name."
            )
            p0 = stored[(stored["policy"] == "P0") & (stored["kpi"] == "spoilage_rate")]
            p4 = stored[(stored["policy"] == "P4") & (stored["kpi"] == "spoilage_rate")]
            if not p0.empty and not p4.empty:
                base_mean = float(p0["mean"].iloc[0])
                cool_mean = float(p4["mean"].iloc[0])
                reduction = (base_mean - cool_mean) / base_mean if base_mean > 0 else 0.0
                st.markdown(
                    f"**Spoilage:** P0 {100.0 * base_mean:.1f}% vs P4 {100.0 * cool_mean:.1f}% "
                    f"({100.0 * reduction:+.1f}%)."
                )
                st.markdown(
                    f"Target at least 25% lower: **{'PASS' if reduction >= 0.25 else 'FAIL'}**."
                )
    else:
        st.caption("No stored CSVs yet. Run `python experiments.py` once to generate them.")

with tabs[1]:
    left, right = st.columns(2)
    for column, key in zip((left, right), ("P0", "P4")):
        with column:
            st.markdown(f"**{policies.POLICY_LABELS[key]}**")
            payload = runs.get(key) or ui.get_run(lab_scenario, key, lab_seed, config.config_hash)
            temperatures = payload["temperatures"]
            figure = go.Figure()
            for zone_id, zone_rows in temperatures.groupby("zone_id"):
                figure.add_trace(
                    go.Scatter(
                        x=zone_rows["t_h"],
                        y=zone_rows["temp_c"],
                        mode="lines",
                        name=zone_id,
                        line=dict(color=policies.POLICY_COLOURS[key], width=2),
                    )
                )
            ui.chart_style(figure, "Zone temperature", "°C", height=300)
            st.plotly_chart(figure, width="stretch")
    st.caption("Both panels replay the same seed, so arrivals, doors and weather are identical.")

with tabs[2]:
    if ablation_csv is None:
        st.caption("No ablation CSV yet. Run `python experiments.py` once.")
    else:
        st.dataframe(ablation_csv.round(3), hide_index=True, width="stretch")
        p3 = ablation_csv[ablation_csv["policy"] == "P3"]
        p3h = ablation_csv[ablation_csv["policy"] == "P3h"]
        if not p3.empty and not p3h.empty:
            cycles3 = float(p3[p3["metric"] == "stage_changes"]["mean"].iloc[0])
            cycles3h = float(p3h[p3h["metric"] == "stage_changes"]["mean"].iloc[0])
            over3 = float(p3[p3["metric"] == "overshoot_ticks"]["mean"].iloc[0])
            over3h = float(p3h[p3h["metric"] == "overshoot_ticks"]["mean"].iloc[0])
            st.markdown(
                f"Stage changes: P3 {cycles3:.0f} vs P3h {cycles3h:.0f}. "
                f"Overshoot ticks: P3 {over3:.0f} vs P3h {over3h:.0f}. "
                + (
                    "The diverse thresholds give a measurable difference."
                    if abs(cycles3 - cycles3h) > 0.05 * max(cycles3, cycles3h)
                    else "The two are about equal, so the diversity adds little here."
                )
            )

with tabs[3]:
    if sensitivity_csv is None:
        st.caption("No sensitivity CSV yet. Run `python experiments.py` once.")
    else:
        st.dataframe(sensitivity_csv.round(3), hide_index=True, width="stretch")
        st.caption(
            "Q10, the thermal time constant multiplier and the base vs stress tariff are varied "
            "on the same seeds. P0 and P4 are compared inside each cell."
        )

with tabs[4]:
    st.code(f"python run_demo.py --scenario {lab_scenario} --seed {lab_seed}", language="bash")
    st.code("python experiments.py", language="bash")
    st.caption(f"Config hash {config.config_hash}. Same scenario, seed and config gives identical output.")
    payload = runs.get("P4") or runs[lab_policies[0]]
    events = payload["events"]
    st.download_button(
        "Download this run's event log (CSV)",
        data=events.to_csv(index=False).encode("utf-8"),
        file_name=f"coolnest_{lab_scenario}_seed{lab_seed}.csv",
        mime="text/csv",
    )
    st.caption("The six KPIs are computed from this CSV alone (kpis.py).")
