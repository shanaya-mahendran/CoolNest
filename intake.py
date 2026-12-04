"""Receipt intake: template, CSV validation and engine-backed suggestions.

The Inventory page lets an operator import receipts from a CSV. Nothing here
invents a rule: the predicted life comes from the frozen ``shelflife`` model and
the suggested slot comes from the policy's own slotter in ``slotting``, on a
scratch copy of the room so two rows never claim the same slot.

A finished run is not re-simulated by an import: the preview answers "if this
receipt arrived in the current room, here is what the engine would say". The Live
Room is where a receipt enters a running engine.
"""

from __future__ import annotations

import copy

import pandas as pd

import policies
import shelflife
from model import Batch, State

TEMPLATE_COLUMNS: tuple[str, ...] = (
    "batch_id",
    "crop",
    "kg",
    "ripeness",
    "hours_since_harvest",
    "supplier",
)
REQUIRED_COLUMNS: tuple[str, ...] = (
    "batch_id",
    "crop",
    "kg",
    "ripeness",
    "hours_since_harvest",
)
MAX_KG = 5000.0
MAX_HARVEST_H = 240.0


def template_frame() -> pd.DataFrame:
    """The template a user downloads: two example rows, the required columns."""
    return pd.DataFrame(
        [
            {
                "batch_id": "R0001",
                "crop": "okra",
                "kg": 300,
                "ripeness": 2,
                "hours_since_harvest": 6,
                "supplier": "Colombo wholesale",
            },
            {
                "batch_id": "R0002",
                "crop": "tomato",
                "kg": 400,
                "ripeness": 1,
                "hours_since_harvest": 10,
                "supplier": "Kandy depot",
            },
        ],
        columns=list(TEMPLATE_COLUMNS),
    )


def validate_receipts(
    raw: pd.DataFrame, crop_names: set[str] | tuple[str, ...]
) -> tuple[pd.DataFrame, list[str]]:
    """Rows that pass the template check, and one message per rejected row.

    Nothing is guessed or coerced silently: a missing column rejects the file, and
    an unknown crop, a non-numeric mass, a mass outside 0-5000 kg, a ripeness
    outside 1-3 or a harvest age outside 0-240 h rejects that row by line number.
    """
    missing = [name for name in REQUIRED_COLUMNS if name not in raw.columns]
    if missing:
        return pd.DataFrame(), [f"missing column(s): {', '.join(missing)}"]
    known = {str(name).strip().lower() for name in crop_names}
    kept: list[dict] = []
    errors: list[str] = []
    for index, row in raw.iterrows():
        line = index + 2  # the header is line 1
        crop_name = str(row["crop"]).strip().lower()
        if crop_name not in known:
            errors.append(f"line {line}: unknown crop {crop_name!r}")
            continue
        try:
            kg = float(row["kg"])
        except (TypeError, ValueError):
            errors.append(f"line {line}: kg {row['kg']!r} is not a number")
            continue
        if not 0.0 < kg <= MAX_KG:
            errors.append(f"line {line}: kg {kg:g} is outside 0-{MAX_KG:g}")
            continue
        try:
            ripeness = int(row["ripeness"])
            harvest_h = float(row["hours_since_harvest"])
        except (TypeError, ValueError):
            errors.append(
                f"line {line}: ripeness or hours_since_harvest is not a number"
            )
            continue
        if ripeness not in (1, 2, 3):
            errors.append(f"line {line}: ripeness {ripeness} is not 1-3")
            continue
        if not 0.0 <= harvest_h <= MAX_HARVEST_H:
            errors.append(
                f"line {line}: hours_since_harvest {harvest_h:g} is outside "
                f"0-{MAX_HARVEST_H:g}"
            )
            continue
        kept.append(
            {
                "batch_id": str(row["batch_id"]).strip() or f"R{line:04d}",
                "crop": crop_name,
                "kg": kg,
                "ripeness": ripeness,
                "hours_since_harvest": harvest_h,
                "supplier": str(row.get("supplier", "")).strip(),
            }
        )
    return pd.DataFrame(kept, columns=list(TEMPLATE_COLUMNS)), errors


def predicted_life(state: State, crop_name: str, ripeness: int, harvest_h: float, temp_c: float):
    """(hours of life left, damage) for a receipt at ``temp_c``.

    Ripeness damage plus the damage the batch already took in ambient air, then
    the frozen Q10 model at the storage temperature.
    """
    crop = state.crops[crop_name]
    ripeness_damage = [float(value) for value in state.config.get("life.ripeness_damage")]
    ambient_c = float(state.config.get("weather.mean_c"))
    damage = shelflife.initial_damage(int(ripeness), ripeness_damage)
    damage += shelflife.damage_increment(crop, ambient_c, float(harvest_h), state.life_scale)
    damage = min(0.999, damage)
    return shelflife.remaining_life_h(damage, crop, float(temp_c), state.life_scale), damage


def suggest_slot(scratch: State, batch: Batch, policy_key: str) -> tuple[str, str, float]:
    """The policy's own slotter: (slot id, reason, temperature at that slot)."""
    slotter = policies.slotter_for(policies.get_policy(policy_key))
    slot_id, reason = slotter(scratch, batch)
    ambient_c = float(scratch.config.get("weather.mean_c"))
    if slot_id is None:
        return "", reason, ambient_c
    zone_id = scratch.slots[slot_id].zone_id
    temperature = scratch.zones[zone_id].temp_c
    batch.slot_id = slot_id
    batch.status = "stored"
    scratch.batches[batch.id] = batch
    return slot_id, reason, temperature


def preview(state: State, policy_key: str, receipts: pd.DataFrame) -> pd.DataFrame:
    """Life and slot for every validated receipt, computed on a scratch room."""
    scratch = copy.copy(state)
    scratch.batches = dict(state.batches)
    ripeness_damage = [float(value) for value in state.config.get("life.ripeness_damage")]
    rows: list[dict] = []
    for _index, row in receipts.reset_index(drop=True).iterrows():
        batch = Batch(
            id=str(row["batch_id"]),
            crop=str(row["crop"]),
            kg=float(row["kg"]),
            arrival_h=state.t_h,
            ripeness=int(row["ripeness"]),
            damage=shelflife.initial_damage(int(row["ripeness"]), ripeness_damage),
            status="staged",
        )
        slot_id, reason, temperature = suggest_slot(scratch, batch, policy_key)
        life_h, _damage = predicted_life(
            state,
            str(row["crop"]),
            int(row["ripeness"]),
            float(row["hours_since_harvest"]),
            temperature,
        )
        rows.append(
            {
                "batch_id": str(row["batch_id"]),
                "crop": str(row["crop"]),
                "kg": round(float(row["kg"]), 0),
                "ripeness": int(row["ripeness"]),
                "hours_since_harvest": round(float(row["hours_since_harvest"]), 1),
                "supplier": str(row["supplier"]),
                "predicted_life_h": round(life_h, 1),
                "suggested_slot": slot_id or "staging",
                "slot_temp_c": round(temperature, 1),
                "why": reason,
                "decision": "Accept suggested slot",
                "override_slot": "",
                "reason": "",
            }
        )
    return pd.DataFrame(rows)
