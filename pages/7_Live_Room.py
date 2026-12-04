"""Live Room: the engine, stepped tick by tick, with an operator in the loop.

Every number on this page comes from ``Simulator.stream`` -- the same tick loop
that produces the result CSVs. The page only decides *when* to advance the clock
and records the operator's decisions with their reasons.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import policies
import ui
from liveroom import LiveSession

ui.page_setup("Live Room")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Live Room")
st.caption(
    "Pick a scenario and a seed, then run the room forward. Register a receipt, accept "
    "the engine's slot or override it with a reason, and place a buyer order to see the "
    "pick list and the temperatures respond. Same engine, same config, same draws."
)
ui.banner(scenario, seed, policy)

# One session per (scenario, seed, policy): changing any of them starts again.
session_key = f"{scenario}|{seed}|{policy}|{config.config_hash}"
if st.session_state.get("live_key") != session_key:
    st.session_state["live"] = LiveSession(config, scenario, int(seed), policy)
    st.session_state["live_key"] = session_key
    st.session_state["live_receipt"] = None
    st.session_state["live_order_preview"] = None
session: LiveSession = st.session_state["live"]

# -- controls first, so the clock drawn below is always the post-step time --
st.write("")
buttons = st.columns(6)
if buttons[0].button("Step 15 min", width="stretch"):
    session.step(1)
if buttons[1].button("Play 1 h", width="stretch"):
    session.step(int(round(1.0 / session.dt_h)))
if buttons[2].button("Play 6 h", width="stretch"):
    session.step(int(round(6.0 / session.dt_h)))
if buttons[3].button("Run to end", width="stretch"):
    session.run_to_end()
if buttons[4].button("Restart this seed", width="stretch"):
    st.session_state["live"] = LiveSession(config, scenario, int(seed), policy)
    st.session_state["live_receipt"] = None
    st.session_state["live_order_preview"] = None
    st.rerun()
buttons[5].caption("One tick is one 15-minute engine step.")

summary = session.summary()
clock = st.columns(5)
clock[0].metric("Simulated time", f"{session.elapsed_h:,.2f} h")
clock[1].metric("Tick", f"{max(0, session.tick + 1):,} / {session.total_ticks:,}")
clock[2].metric("In the room", f"{summary['stored']}")
clock[3].metric("Staged (no safe slot)", f"{summary['staged']}")
clock[4].metric("Clock state", "finished" if session.finished else "running")

if session.finished:
    st.success(
        "The run has reached its last tick. Register a receipt to see how live life "
        "estimation behaves at the end of the horizon, or restart the session."
    )

# -- read-outs ------------------------------------------------------------
cards = st.columns(5)
for column, (label, value, delta, accent) in zip(
    cards,
    (
        (
            "Batches in the room",
            f"{summary['stored']}",
            f"{summary['staged']} staged at ambient",
            ui.COLOURS["forest700"],
        ),
        (
            "Mean remaining life",
            f"{100.0 * summary['mean_life']:.0f}%",
            "stored batches only",
            ui.COLOURS["arctic500"],
        ),
        (
            "Mean zone temperature",
            f"{summary['zone_mean_temp']:.1f} °C",
            "average of this scenario's rooms",
            ui.COLOURS["navy700"],
        ),
        (
            "Electricity so far",
            ui.format_lkr(summary["cost"]),
            f"{summary['kwh']:,.0f} kWh at this tariff",
            ui.COLOURS["forest900"],
        ),
        (
            "Safety overrides",
            f"{summary['overrides']:.0f}",
            f"{summary['spoiled_kg']:,.0f} kg spoiled so far",
            ui.COLOURS["critical"] if summary["spoiled_kg"] else ui.COLOURS["safe"],
        ),
    ),
):
    column.markdown(
        ui.kpi_card(label, value, delta, accent=accent), unsafe_allow_html=True
    )

st.write("")
st.markdown("## Register a receipt")
st.caption(
    "The predicted life is the frozen Q10 model applied at the suggested slot's "
    "current temperature, after the hours already spent in ambient air. The suggested "
    "slot is the policy's own slotter, not a second rule."
)

with st.form("live-register"):
    fields = st.columns([1.2, 1, 1.2, 1.4])
    crop_choice = fields[0].selectbox("Crop", sorted(session.crops), key="live-crop")
    kg = fields[1].number_input(
        "Quantity (kg)", min_value=5.0, max_value=2000.0, value=300.0, step=5.0,
        key="live-kg",
    )
    ripeness = fields[2].radio("Ripeness", [1, 2, 3], horizontal=True, key="live-ripe")
    harvest = fields[3].slider(
        "Hours since harvest", 0, 72, 4, key="live-harvest"
    )
    register_pressed = st.form_submit_button("Predict life and suggest a slot", type="primary")

if register_pressed:
    st.session_state["live_receipt"] = session.register(
        crop_choice, float(kg), int(ripeness), float(harvest)
    )

receipt = st.session_state.get("live_receipt")
if receipt is not None:
    st.markdown(
        f"**Receipt {receipt.id}** · {receipt.crop} · {receipt.kg:,.0f} kg · "
        f"ripeness {receipt.ripeness} · {receipt.harvest_h:.0f} h since harvest"
    )
    pieces = st.columns(3)
    pieces[0].metric("Predicted life", f"{receipt.predicted_life_h:,.1f} h")
    pieces[1].metric(
        "Suggested slot", receipt.suggested_slot or "staging lane"
    )
    pieces[2].metric("Slot temperature", f"{receipt.stage_temp_c:.1f} °C")
    st.caption(f"Engine reasoning: {receipt.suggested_reason}")

    if receipt.status == "pending":
        accept, reject = st.columns(2)
        accept_label = (
            "Accept the suggested slot"
            if receipt.suggested_slot
            else "Accept: leave it on the staging lane"
        )
        if accept.button(accept_label, type="primary", key="live-accept"):
            session.accept(receipt)
            st.session_state["live_receipt"] = None
            st.success(
                f"{receipt.id} staged. The engine slots it on the next tick and will log "
                "the slot it chose."
            )
            st.rerun()
        with reject.expander("Override the slot (a reason is required)"):
            options = session.free_slot_ids()
            if options:
                wanted = st.selectbox("Place in slot", options, key="live-ovr-slot")
                why = st.text_input(
                    "Reason", key="live-ovr-why",
                    placeholder="for example: buyer collection from this door at 06:00",
                )
                if st.button("Override with this reason", key="live-ovr-go"):
                    try:
                        session.override(receipt, wanted, why)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state["live_receipt"] = None
                        st.warning(
                            f"{receipt.id} placed in {wanted} by override. That bypasses "
                            "the hard filter, so the guardrail counts any exposure it "
                            "causes."
                        )
                        st.rerun()
            else:
                st.caption("No free slot in any room.")
    else:
        st.info(
            f"This receipt was {receipt.status} into {receipt.slot_id or 'staging'}"
            f"{(' — ' + receipt.reason) if receipt.reason else ''}. Submit the form again "
            "for another receipt."
        )

# -- the room -------------------------------------------------------------
st.write("")
left, right = st.columns([7, 5])
with left:
    st.markdown("## Room right now")
    st.dataframe(
        pd.DataFrame(session.zone_rows()), hide_index=True, width="stretch"
    )
    temperatures = session.temperatures()
    if not temperatures.empty and temperatures["t_h"].nunique() > 1:
        figure = go.Figure()
        for zone_id in sorted(session.state.zones):
            zone_rows = temperatures[temperatures["zone_id"] == zone_id]
            if zone_rows.empty:
                continue
            figure.add_trace(
                go.Scatter(
                    x=zone_rows["t_h"],
                    y=zone_rows["temp_c"],
                    mode="lines",
                    name=f"{zone_id} · {session.state.zones[zone_id].name}",
                    line=dict(
                        color=ui.COLOURS["arctic500"]
                        if zone_id.endswith("1")
                        else ui.COLOURS["forest700"],
                        width=2,
                    ),
                )
            )
        ui.chart_style(
            figure, "Zone temperature, this session", "temperature (°C)", height=300
        )
        st.plotly_chart(figure, width="stretch")
    else:
        st.caption("Step the clock at least twice to draw the temperature trace.")

with right:
    st.markdown("## In the room")
    room_rows = []
    for batch in session.stored_batches():
        zone_id = session.state.slots[batch.slot_id].zone_id
        zone = session.state.zones[zone_id]
        crop = session.crops[batch.crop]
        inside = crop.safe_min_c <= zone.temp_c <= crop.safe_max_c
        room_rows.append(
            {
                "Batch": batch.id,
                "Crop": batch.crop,
                "kg": round(batch.kg, 0),
                "Zone": zone_id,
                "Life": f"{100.0 * (1.0 - batch.damage):.0f}%",
                "In band": "yes" if inside else "no",
            }
        )
    for batch in session.staged_batches():
        room_rows.append(
            {
                "Batch": batch.id,
                "Crop": batch.crop,
                "kg": round(batch.kg, 0),
                "Zone": "staging",
                "Life": f"{100.0 * (1.0 - batch.damage):.0f}%",
                "In band": "no",
            }
        )
    if room_rows:
        st.dataframe(
            pd.DataFrame(room_rows).sort_values("Life"), hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No batch in the room yet: step the clock so receipts can arrive.")

# -- buyer order ----------------------------------------------------------
st.write("")
st.markdown("## Buyer order")
st.caption(
    "The pick list below is the engine's own picker plan on the current state. Placing "
    "the order queues it, and the next tick dispatches it and logs the picks."
)
with st.form("live-order"):
    order_fields = st.columns([1.2, 1, 1.6])
    order_crop = order_fields[0].selectbox(
        "Crop", sorted(session.crops), key="live-order-crop"
    )
    order_kg = order_fields[1].number_input(
        "Quantity (kg)", min_value=10.0, max_value=3000.0, value=400.0, step=10.0,
        key="live-order-kg",
    )
    deadline = order_fields[2].slider(
        "Pickup deadline (h from now)", 4, 72, 24, key="live-order-deadline"
    )
    preview_pressed = st.form_submit_button("Show the pick list")

if preview_pressed:
    rows, covered, _order = session.preview_order(
        order_crop, float(order_kg), float(deadline)
    )
    st.session_state["live_order_preview"] = {
        "crop": order_crop,
        "kg": float(order_kg),
        "deadline": float(deadline),
        "rows": rows,
        "covered": covered,
    }

preview = st.session_state.get("live_order_preview")
if preview:
    if preview["rows"]:
        st.dataframe(
            pd.DataFrame(preview["rows"]), hide_index=True, width="stretch"
        )
        shortfall = preview["kg"] - preview["covered"]
        if shortfall > 0.5:
            st.warning(
                f"Only {preview['covered']:,.0f} kg of {preview['kg']:,.0f} kg "
                f"{preview['crop']} is in stock; {shortfall:,.0f} kg would wait for "
                "stock to arrive before the deadline."
            )
        else:
            st.success(f"The stock covers all {preview['covered']:,.0f} kg.")
    else:
        st.warning(f"No {preview['crop']} in stock to pick.")
    if st.button("Place this order", type="primary", key="live-order-place"):
        order = session.place_order(
            preview["crop"], preview["kg"], preview["deadline"]
        )
        st.session_state["live_order_preview"] = None
        st.success(
            f"{order.id} queued for {preview['crop']} {order.kg:,.0f} kg, deadline "
            f"{order.deadline_h:.1f} h. Step the clock to dispatch it."
        )
        st.rerun()

picks = session.manual_order_picks()
if picks:
    st.markdown("### Picks logged for your orders")
    st.dataframe(pd.DataFrame(picks), hide_index=True, width="stretch")

# -- decisions ------------------------------------------------------------
st.write("")
st.markdown("## Decision log (this session)")
decisions = session.decision_frame()
if decisions.empty:
    st.caption(
        "No decision yet. Accept or override a receipt, or place an order, and it is "
        "recorded here with its reason. The KPIs never read this table: it is the "
        "audit trail of who decided what, and why."
    )
else:
    st.dataframe(decisions, hide_index=True, width="stretch")
    st.download_button(
        "Download the decision log (CSV)",
        data=decisions.to_csv(index=False).encode("utf-8"),
        file_name=f"coolnest_live_decisions_{scenario}_seed{seed}_{policy}.csv",
        mime="text/csv",
    )

st.caption(
    f"Engine: scenario {scenario}, seed {seed}, {policies.POLICY_LABELS[policy]}, "
    f"config hash {config.config_hash}. The session advances the same generator that "
    "`run_demo.py` drains, so a run stepped to the end matches that run tick for tick."
)
