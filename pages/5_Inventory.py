"""Inventory: batches by risk, a CSV receipt intake, and a decisions export.

The intake does not invent a second shelf-life model: ``intake.py`` calls the same
``shelflife`` and ``slotting`` functions as the engine, so a predicted life and a
suggested slot here are the engine's own answers for the current room state. A
decision (accept, or override with a reason) is recorded and can be exported.
"""

from __future__ import annotations

import copy

import pandas as pd
import streamlit as st

import intake
import shelflife
import ui
from model import Batch

ui.page_setup("Inventory")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Inventory")
st.caption("Batches, rooms and energy only. A risk badge is always an icon and a word.")
ui.banner(scenario, seed, policy)

run = ui.get_run(scenario, policy, seed, config.config_hash)
state = ui.get_state(scenario, policy, seed, config.config_hash)
crops = state.crops
life_scale = float(config.get("life.life_scale"))
ambient_c = float(config.get("weather.mean_c"))
ripeness_damage = [float(value) for value in config.get("life.ripeness_damage")]


def record_decision(row: dict) -> None:
    st.session_state.setdefault("decisions", []).append(row)


# -- batches by risk ------------------------------------------------------
rows = []
for row in run["final_batches"]:
    crop = crops[row["crop"]]
    zone = state.zones[row["zone_id"]] if row["zone_id"] in state.zones else None
    temperature = zone.temp_c if zone is not None else ambient_c
    fraction = float(row["remaining_life_frac"])
    _colour, word, icon = ui.risk_style(fraction)
    rows.append(
        {
            "Batch": row["id"],
            "Crop": row["crop"],
            "Quantity (kg)": round(float(row["kg"]), 0),
            "Arrival (h)": round(float(row["arrival_h"]), 2),
            "Ripeness": int(row["ripeness"]),
            "Slot": row["slot_id"] or "staging",
            "Zone": row["zone_id"] or "-",
            "Remaining life (h)": round(
                shelflife.remaining_life_h(
                    float(row["damage"]), crop, temperature, life_scale
                ),
                1,
            ),
            "Risk": f"{icon} {word}",
        }
    )
frame = pd.DataFrame(rows)
if not frame.empty:
    frame = frame.sort_values("Remaining life (h)")

first, second, third = st.columns(3)
crop_filter = first.multiselect(
    "Crop", sorted(frame["Crop"].unique()) if not frame.empty else []
)
risk_filter = second.multiselect("Risk", ["⛔ Critical", "⚠️ Watch", "✅ Safe"])
zone_filter = third.multiselect(
    "Zone", sorted(frame["Zone"].unique()) if not frame.empty else []
)

shown = frame
if crop_filter:
    shown = shown[shown["Crop"].isin(crop_filter)]
if risk_filter:
    shown = shown[shown["Risk"].isin(risk_filter)]
if zone_filter:
    shown = shown[shown["Zone"].isin(zone_filter)]

st.dataframe(
    shown,
    hide_index=True,
    width="stretch",
    column_config={
        "Quantity (kg)": st.column_config.NumberColumn(format="%.0f"),
        "Arrival (h)": st.column_config.NumberColumn(format="%.1f"),
        "Remaining life (h)": st.column_config.NumberColumn(format="%.1f"),
    },
)
st.caption(
    f"{len(shown)} batch(es) shown. Remaining life is an estimate from the frozen "
    "Q10 model at the batch's current room temperature."
)

# -- receipts: CSV template, import, decisions ----------------------------
st.write("")
st.markdown("## Receipt intake (CSV)")
st.caption(
    "Download the template, fill one receipt per row, and upload it. Each row gets the "
    "engine's predicted life and suggested slot; the finished run is never re-simulated."
)

download, hint = st.columns([1, 2])
download.download_button(
    "Download the receipt template (CSV)",
    data=intake.template_frame().to_csv(index=False).encode("utf-8"),
    file_name="coolnest_receipts_template.csv",
    mime="text/csv",
)
hint.caption(
    "Columns: batch_id, crop (banana / papaya / tomato / okra), kg, ripeness (1-3), "
    "hours_since_harvest, supplier. Any other column is ignored."
)

upload = st.file_uploader("Upload a receipts CSV", type=["csv"])

if upload is not None:
    try:
        raw = pd.read_csv(upload)
    except Exception as error:  # noqa: BLE001 - the message is shown to the user
        st.error(f"That file is not readable as CSV: {error}")
        raw = None
    if raw is not None:
        receipts, errors = intake.validate_receipts(raw, set(crops))
        for message in errors:
            st.error(message)
        if receipts.empty:
            st.warning("No row in that file passed the template check.")
        else:
            preview = intake.preview(state, policy, receipts)
            st.success(
                f"{len(preview)} receipt(s) accepted by the template check"
                + (f"; {len(errors)} row(s) rejected" if errors else "")
                + "."
            )
            edited = st.data_editor(
                preview,
                hide_index=True,
                width="stretch",
                num_rows="fixed",
                disabled=[
                    "batch_id",
                    "crop",
                    "kg",
                    "ripeness",
                    "hours_since_harvest",
                    "supplier",
                    "predicted_life_h",
                    "suggested_slot",
                    "slot_temp_c",
                    "why",
                ],
                column_config={
                    "decision": st.column_config.SelectboxColumn(
                        "decision", options=["Accept suggested slot", "Override"]
                    ),
                    "override_slot": st.column_config.TextColumn(
                        "override slot", help="required only for an override"
                    ),
                    "reason": st.column_config.TextColumn(
                        "reason", help="required for an override"
                    ),
                },
                key="receipt-editor",
            )
            if st.button("Record these decisions", type="primary"):
                free_ids = {slot.id for slot in state.free_slots()}
                recorded = 0
                for _index, row in edited.iterrows():
                    if row["decision"] == "Override":
                        slot_id = str(row["override_slot"]).strip()
                        why = str(row["reason"]).strip()
                        if not why:
                            st.error(
                                f"{row['batch_id']}: an override needs a reason; the row "
                                "was not recorded."
                            )
                            continue
                        if slot_id not in free_ids:
                            st.error(
                                f"{row['batch_id']}: {slot_id or '(empty)'} is not a free "
                                "slot in this run."
                            )
                            continue
                        life_h, _damage = intake.predicted_life(
                            state,
                            str(row["crop"]),
                            int(row["ripeness"]),
                            float(row["hours_since_harvest"]),
                            state.zones[state.slots[slot_id].zone_id].temp_c,
                        )
                        record_decision(
                            {
                                "source": "csv import",
                                "batch": row["batch_id"],
                                "crop": row["crop"],
                                "kg": float(row["kg"]),
                                "decision": "override",
                                "slot": slot_id,
                                "predicted_life_h": round(life_h, 1),
                                "reason": why,
                                "scenario": scenario,
                                "seed": seed,
                                "policy": policy,
                            }
                        )
                        recorded += 1
                    else:
                        record_decision(
                            {
                                "source": "csv import",
                                "batch": row["batch_id"],
                                "crop": row["crop"],
                                "kg": float(row["kg"]),
                                "decision": "accept",
                                "slot": row["suggested_slot"],
                                "predicted_life_h": float(row["predicted_life_h"]),
                                "reason": "suggested slot accepted",
                                "scenario": scenario,
                                "seed": seed,
                                "policy": policy,
                            }
                        )
                        recorded += 1
                st.toast(f"{recorded} decision(s) recorded.")
            st.caption(
                "The suggestions are computed on a scratch copy of the current room, so "
                "two rows never claim the same slot. Recording a decision does not change "
                "the finished run: the Live Room is where a receipt enters a running engine."
            )

# -- one batch, by hand ---------------------------------------------------
st.write("")
with st.expander("Register one batch by hand", expanded=False):
    st.caption("Same functions, same answers as the CSV path.")
    with st.form("register-batch"):
        crop_choice = st.selectbox("Crop", sorted(crops))
        kg = st.number_input(
            "Quantity (kg)", min_value=5.0, max_value=2000.0, value=200.0, step=5.0
        )
        harvest = st.slider("Hours since harvest", 0, 72, 6)
        ripeness = st.radio("Ripeness", [1, 2, 3], horizontal=True, index=0)
        submitted = st.form_submit_button("Estimate life and slot", type="primary")

    if submitted:
        scratch = copy.copy(state)
        scratch.batches = dict(state.batches)
        candidate = Batch(
            id=f"H{len(st.session_state.get('decisions', [])) + 1:03d}",
            crop=crop_choice,
            kg=float(kg),
            arrival_h=state.t_h,
            ripeness=int(ripeness),
            damage=shelflife.initial_damage(int(ripeness), ripeness_damage),
            status="staged",
        )
        slot_id, reason, temperature = intake.suggest_slot(scratch, candidate, policy)
        life_h, damage = intake.predicted_life(
            state, crop_choice, int(ripeness), float(harvest), temperature
        )
        st.session_state["manual_receipt"] = {
            "batch": candidate.id,
            "crop": crop_choice,
            "kg": float(kg),
            "ripeness": int(ripeness),
            "hours": float(harvest),
            "slot": slot_id,
            "temperature": temperature,
            "life_h": life_h,
            "why": reason,
        }

    manual = st.session_state.get("manual_receipt")
    if manual:
        st.info(
            f"{manual['batch']} · {manual['crop']} · {manual['kg']:,.0f} kg: about "
            f"{manual['life_h']:,.1f} h of life at {manual['temperature']:.1f} °C. "
            f"Suggested slot: {manual['slot'] or 'the staging lane'} ({manual['why']}). "
            "This is an estimate, not a measurement."
        )
        choice = st.radio(
            "Decision",
            ["Accept suggested slot", "Override"],
            horizontal=True,
            key="manual-decision",
        )
        reason = st.text_input("Reason (required for an override)", key="manual-reason")
        override_slot = ""
        if choice == "Override":
            free_ids = [slot.id for slot in state.free_slots()]
            override_slot = (
                st.selectbox("Override slot", free_ids, key="manual-slot")
                if free_ids
                else ""
            )
        if st.button("Record this decision", key="manual-record"):
            if choice == "Override" and not reason.strip():
                st.error("An override needs a reason.")
            elif choice == "Override" and not override_slot:
                st.error("No free slot to override into.")
            else:
                slot_id = (
                    manual["slot"] if choice.startswith("Accept") else override_slot
                )
                life_h = manual["life_h"]
                if choice == "Override":
                    life_h, _damage = intake.predicted_life(
                        state,
                        manual["crop"],
                        manual["ripeness"],
                        manual["hours"],
                        state.zones[state.slots[slot_id].zone_id].temp_c,
                    )
                record_decision(
                    {
                        "source": "manual",
                        "batch": manual["batch"],
                        "crop": manual["crop"],
                        "kg": manual["kg"],
                        "decision": (
                            "accept" if choice.startswith("Accept") else "override"
                        ),
                        "slot": slot_id,
                        "predicted_life_h": round(life_h, 1),
                        "reason": reason.strip() or "suggested slot accepted",
                        "scenario": scenario,
                        "seed": seed,
                        "policy": policy,
                    }
                )
                st.session_state["manual_receipt"] = None
                st.toast("Decision recorded.")

# -- decisions ------------------------------------------------------------
st.write("")
st.markdown("## Decisions")
decisions = st.session_state.get("decisions", [])
if not decisions:
    st.caption(
        "No decision recorded yet. Accept a suggestion or override one with a reason, and "
        "it appears here ready to export."
    )
else:
    decisions_frame = pd.DataFrame(decisions)
    st.dataframe(decisions_frame, hide_index=True, width="stretch")
    st.download_button(
        "Export the decisions (CSV)",
        data=decisions_frame.to_csv(index=False).encode("utf-8"),
        file_name=f"coolnest_decisions_{scenario}_seed{seed}_{policy}.csv",
        mime="text/csv",
    )
    st.caption(
        "The export is the audit trail: who decided what, for which batch, in which slot, "
        "and why. It is not an input to any KPI."
    )
