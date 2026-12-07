"""Storage Map: the slotting engine made visible, with glyphs and words."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import policies
import shelflife
import slotting
import ui
from model import Batch

ui.page_setup("Storage Map")
config = ui.get_config()
scenario, seed, policy = ui.sidebar()

st.markdown("# Storage Map")
st.caption("Where risk sits, which slots are blocked and where the next batch should go.")
ui.banner(scenario, seed, policy)
st.caption(
    "Rooms hold near their band floor by design: cooling stops at the residents' "
    "minimum temperature, and the zero-excursion result depends on rooms whose bands "
    "sit inside the crop bands."
)

state = ui.get_state(scenario, policy, seed, config.config_hash)
comparison_policy = "P4" if policy != "P4" else "P0"
comparison_state = ui.get_state(scenario, comparison_policy, seed, config.config_hash)

view = st.radio(
    "Layout",
    ["Side by side", f"{policies.POLICY_LABELS[policy]} only"],
    horizontal=True,
)
st.caption(
    f"Side by side puts {policies.POLICY_LABELS[comparison_policy]} on the left and "
    f"{policies.POLICY_LABELS[policy]} on the right."
)

CROP_INITIALS = {"banana": "B", "papaya": "P", "tomato": "T", "okra": "O"}


def grid(state, zone_id: str) -> str:
    zone = state.zone(zone_id)
    slots = [slot for slot in state.slots.values() if slot.zone_id == zone_id]
    rows = max(slot.row for slot in slots) + 1
    cols = max(slot.col for slot in slots) + 1
    occupants = {
        batch.slot_id: batch for batch in state.batches.values() if batch.slot_id
    }
    used = sum(1 for slot in slots if slot.id in occupants)
    html = [
        f"<div class='cn-zone-head'><strong>{zone.name}</strong> · {zone.temp_c:.1f} °C"
        f"<div class='cn-zone-meta'>band {zone.band_min_c:.0f}-{zone.band_max_c:.0f} °C · "
        f"{used}/{len(slots)} slots in use</div></div>"
    ]
    cells: list[str] = []
    # Build exactly rows x cols cells from the grid coordinates, never from the
    # order a dict happens to yield, so no stray cell can appear.
    for row in range(rows):
        for col in range(cols):
            batch = occupants.get(f"{zone_id}-r{row}c{col}")
            if batch is None:
                background, label, icon = "#FFFFFF", "·", ""
                border = "1px solid #D5E0DB"
            else:
                fraction = shelflife.remaining_life_fraction(batch.damage)
                colour, _word, icon = ui.risk_style(fraction)
                background = colour
                label = f"{CROP_INITIALS.get(batch.crop, '?')} {100.0 * fraction:.0f}%"
                border = "1px solid #D5E0DB"
            text_colour = (
                "#FFFFFF" if background == ui.COLOURS["critical"] else "#12261E"
            )
            cells.append(
                f"<div class='cn-slot' style='background:{background};color:{text_colour};border:{border};'>"
                f"{icon} {label}</div>"
            )
    html.append(
        f"<div style='display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));gap:5px;'>"
        + "".join(cells)
        + "</div>"
    )
    return "<div style='margin-bottom:16px;'>" + "".join(html) + "</div>"


if view == "Side by side":
    left, right = st.columns(2)
    for column, shown_state, shown_policy in (
        (left, comparison_state, comparison_policy),
        (right, state, policy),
    ):
        with column:
            st.markdown(f"#### {policies.POLICY_LABELS[shown_policy]}")
            for zone_id in sorted(shown_state.zones):
                st.markdown(grid(shown_state, zone_id), unsafe_allow_html=True)
else:
    for zone_id in sorted(state.zones):
        st.markdown(grid(state, zone_id), unsafe_allow_html=True)

st.markdown(
    "<div class='cn-legend'>"
    "<span>✅ Safe · 50%+ life</span>"
    "<span>⚠️ Watch · 20-50%</span>"
    "<span>⛔ Critical · under 20%</span>"
    "<span>◻ Empty slots are white</span>"
    "<br>Colour is always paired with an icon and a word.</div>",
    unsafe_allow_html=True,
)

st.write("")
st.markdown("## Slot recommendation")
st.caption("Choose a batch; the map greys out hard-rule blocks and ranks the rest by score.")

crop_names = sorted(state.crops)
first, second, third = st.columns([2, 1, 1])
crop_choice = first.selectbox("Crop", crop_names)
ripeness = second.selectbox("Ripeness", [1, 2, 3], index=0)
kg = third.number_input("Quantity (kg)", min_value=10.0, max_value=1000.0, value=200.0, step=10.0)

ripeness_damage = [float(value) for value in config.get("life.ripeness_damage")]
candidate = Batch(
    id="candidate",
    crop=crop_choice,
    kg=float(kg),
    arrival_h=state.t_h,
    ripeness=int(ripeness),
    damage=shelflife.initial_damage(int(ripeness), ripeness_damage),
)

compatible = slotting.compatible_slots(state, candidate)
scored = sorted(
    (
        (slot, slotting.score_slot(state, candidate, slot))
        for slot, _reason in compatible
    ),
    key=lambda pair: (-pair[1], pair[0].door_distance, pair[0].id),
)

if scored:
    st.success(f"{len(scored)} compatible slot(s).")
    st.caption(
        f"Best: {scored[0][0].id} (score {scored[0][1]:.2f}, "
        f"door distance {scored[0][0].door_distance})."
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Slot": slot.id,
                    "Zone": slot.zone_id,
                    "Door distance": slot.door_distance,
                    "Score": round(score, 3),
                }
                for slot, score in scored[:10]
            ]
        ),
        hide_index=True,
        width="stretch",
    )
else:
    st.warning(
        "No safe slot. The batch goes to the staging lane at ambient temperature; "
        "a supervisor must decide."
    )

blocked = []
for slot in state.free_slots():
    ok, reason = slotting.slot_is_compatible(state, candidate, slot)
    if not ok:
        blocked.append({"Slot": slot.id, "Blocked because": reason})
if blocked:
    st.caption(
        f"{len(blocked)} blocked slot(s); the first {min(12, len(blocked))} are shown with why."
    )
    st.dataframe(pd.DataFrame(blocked[:12]), hide_index=True, width="stretch")
