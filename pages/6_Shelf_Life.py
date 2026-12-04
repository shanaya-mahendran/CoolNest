"""Shelf-Life Intelligence: remaining life with a range, decay curves and Q10."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import shelflife
import ui

ui.page_setup("Shelf-Life")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Shelf-Life Intelligence")
st.caption("Every prediction carries a range, and the model's Q10 assumption is visible.")
ui.banner(scenario, seed, policy)

run = ui.get_run(scenario, policy, seed, config.config_hash)
state = ui.get_state(scenario, policy, seed, config.config_hash)
crops = state.crops
life_scale = float(config.get("life.life_scale"))
q10_low, q10_high = 1.5, 3.0

rows = []
for row in run["final_batches"]:
    crop = crops[row["crop"]]
    zone = state.zones.get(row["zone_id"])
    temperature = zone.temp_c if zone is not None else float(config.get("weather.mean_c"))
    damage = float(row["damage"])
    base_h = shelflife.remaining_life_h(damage, crop, temperature, life_scale)
    low_h = shelflife.remaining_life_h(damage, crop, temperature, life_scale, q10=q10_low)
    high_h = shelflife.remaining_life_h(damage, crop, temperature, life_scale, q10=q10_high)
    rows.append(
        {
            "Batch": row["id"],
            "Crop": row["crop"],
            "kg": round(float(row["kg"]), 0),
            "Zone": row["zone_id"] or "staging",
            "Temperature (°C)": round(temperature, 2),
            "Remaining life (h)": round(base_h, 1),
            "Low (Q10 1.5)": round(min(low_h, high_h), 1),
            "High (Q10 3.0)": round(max(low_h, high_h), 1),
        }
    )
frame = pd.DataFrame(rows)
if not frame.empty:
    frame = frame.sort_values("Remaining life (h)")
st.dataframe(
    frame,
    hide_index=True,
    width="stretch",
    column_config={
        "kg": st.column_config.NumberColumn(format="%.0f"),
        "Temperature (°C)": st.column_config.NumberColumn(format="%.1f"),
    },
)
st.caption(
    "Range from Q10 in 1.5-3.0 (proposal [4]); the base value uses each crop's Q10 "
    "and the frozen reference-life calibration."
)

st.write("")
if run["final_batches"]:
    left, right = st.columns([3, 2])
    with left:
        st.markdown("#### Decay curves for one batch")
        labels = [
            f"{row['id']} · {row['crop']} · {row['slot_id'] or 'staging'}"
            for row in run["final_batches"]
        ]
        choice = st.selectbox("Batch", labels)
        row = run["final_batches"][labels.index(choice)]
        crop = crops[row["crop"]]
        zone = state.zones.get(row["zone_id"])
        temperature = zone.temp_c if zone is not None else float(config.get("weather.mean_c"))
        temperatures = run["temperatures"]
        zone_rows = temperatures[temperatures["zone_id"] == row["zone_id"]].sort_values("t_h") if row["zone_id"] else pd.DataFrame()
        zone_rows = zone_rows[zone_rows["t_h"] >= float(row["arrival_h"])] if not zone_rows.empty else zone_rows

        damage = shelflife.initial_damage(int(row["ripeness"]), [float(value) for value in config.get("life.ripeness_damage")])
        actual = [(float(row["arrival_h"]), damage)]
        previous = float(row["arrival_h"])
        for moment, temp in zip(zone_rows["t_h"], zone_rows["temp_c"]):
            step = float(moment) - previous
            if step <= 0:
                continue
            damage += shelflife.damage_increment(crop, float(temp), step, life_scale)
            actual.append((float(moment), damage))
            previous = float(moment)

        duration = max(1.0, previous - float(row["arrival_h"]))
        curve = go.Figure()
        curve.add_trace(
            go.Scatter(
                x=[moment for moment, _ in actual],
                y=[value for _, value in actual],
                mode="lines",
                name="actual temperature history",
                line=dict(color=ui.COLOURS["forest700"], width=3),
            )
        )
        for label, temp, colour in (
            ("if held at the band min", crop.safe_min_c, ui.COLOURS["arctic500"]),
            ("if held at the band max", crop.safe_max_c, "#E0A100"),
        ):
            start = shelflife.initial_damage(int(row["ripeness"]), [float(value) for value in config.get("life.ripeness_damage")])
            points = [(float(row["arrival_h"]), start)]
            moment = float(row["arrival_h"])
            while moment < float(row["arrival_h"]) + duration:
                step = min(0.25, float(row["arrival_h"]) + duration - moment)
                start += shelflife.damage_increment(crop, temp, step, life_scale)
                moment += step
                points.append((moment, start))
            curve.add_trace(
                go.Scatter(
                    x=[moment for moment, _ in points],
                    y=[value for _, value in points],
                    mode="lines",
                    name=label,
                    line=dict(color=colour, width=2, dash="dot"),
                )
            )
        curve.add_hline(y=1.0, line=dict(color=ui.COLOURS["critical"], width=1, dash="dash"))
        ui.chart_style(curve, "Damage D(t); a batch is lost when D reaches 1", "damage D", height=320)
        st.plotly_chart(curve, width="stretch")
        st.caption(
            f"Stored at about {temperature:.1f} °C. "
            f"Estimated remaining life now: {shelflife.remaining_life_h(damage, crop, temperature, life_scale):.1f} h."
        )

    with right:
        st.markdown("#### Q10 sensitivity")
        st.caption("The Q10 assumption is the model's weakest input; move it and watch.")
        q10 = st.slider("Q10", min_value=1.5, max_value=3.0, value=float(crop.q10), step=0.1)
        estimate = shelflife.remaining_life_h(float(row["damage"]), crop, temperature, life_scale, q10=q10)
        base_estimate = shelflife.remaining_life_h(float(row["damage"]), crop, temperature, life_scale)
        st.metric(
            f"Estimated life at Q10 {q10:.1f}",
            f"{estimate:.1f} h",
            delta=f"{estimate - base_estimate:+.1f} h vs the frozen crop value",
        )
        st.markdown(
            ui.kpi_card(
                "Remaining fraction",
                f"{100.0 * float(row['remaining_life_frac']):.0f}%",
                f"damage D = {float(row['damage']):.3f}",
                accent=ui.COLOURS["forest700"],
            ),
            unsafe_allow_html=True,
        )
        st.caption(
            "This slider is a what-if on the assumption. It never changes the stored results."
        )
else:
    st.caption("No batches remain at the end of this run; try another seed.")

st.write("")
st.markdown("## Learning loop (injected true decay rate)")
convergence = ui.learning_result(config.config_hash)
learning_figure = go.Figure()
learning_figure.add_trace(
    go.Scatter(
        x=list(range(len(convergence["estimates"]))),
        y=convergence["estimates"],
        mode="lines",
        name="estimated decay multiplier",
        line=dict(color=ui.COLOURS["forest700"], width=2),
    )
)
learning_figure.add_trace(
    go.Scatter(
        x=[0, len(convergence["estimates"]) - 1],
        y=[convergence["true_multiplier"]] * 2,
        mode="lines",
        name="injected true rate",
        line=dict(color=ui.COLOURS["critical"], width=2, dash="dash"),
    )
)
ui.chart_style(learning_figure, "Per-crop decay correction learned from dispatch rejects", "multiplier", height=300)
learning_figure.update_xaxes(title_text="dispatch observations")
st.plotly_chart(learning_figure, width="stretch")
st.caption(
    f"Estimate {convergence['final_estimate']:.3f} after "
    f"{convergence['batches']} dispatches, against the injected "
    f"{convergence['true_multiplier']:.3f}."
)
st.caption(
    f"{'Converged' if convergence['converged'] else 'Not converged'} within "
    f"{convergence['tolerance']}. This tests the loop; it is not field data."
)
