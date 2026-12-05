"""Slotting and picking engine.

Slotting: hard filter first, then score.

Hard filter (engine safety rules, the same for every policy):
  * the crop's safe band must overlap the zone's band (routing rule);
  * the zone's *realised mean* temperature, measured in a P0 reference pass,
    must lie inside the crop's safe band (never store a crop outside its band);
  * an ethylene producer may not sit in an adjacent slot to a sensitive crop.

Score for a remaining slot (higher is better):
  score = w_urgency * urgency + w_door * door_fit - w_compat * band_penalty
  urgency = accumulated damage (low remaining life near the door)

`first_free` slotting is the baseline: the first free slot in slot order with no
rules at all. Picking is FIFO or remaining-life FEFO, then buyer deadline.
"""

from __future__ import annotations

from crops import band_overlap
from model import Batch, Order, Slot, State
from params import Config

FIFO = "fifo"
FEFO = "fefo"


def ethylene_blocked(state: State, batch: Batch, slot: Slot) -> tuple[bool, str]:
    """Hard rule: producers may not sit in an adjacent slot to a sensitive crop."""
    crop = state.crops[batch.crop]
    producer_classes = {str(v).lower() for v in state.config.get("slotting.producer_classes")}
    sensitive_classes = {str(v).lower() for v in state.config.get("slotting.sensitive_classes")}
    batch_is_producer = crop.ethylene_producer.lower() in producer_classes
    batch_is_sensitive = crop.ethylene_sensitive.lower() in sensitive_classes
    for neighbour_id in sorted(state.adjacency.get(slot.id, set())):
        occupant = state.slot_occupant(neighbour_id)
        if occupant is None:
            continue
        other = state.crops[occupant.crop]
        if batch_is_producer and other.ethylene_sensitive.lower() in sensitive_classes:
            return True, f"ethylene producer next to sensitive {other.name}"
        if batch_is_sensitive and other.ethylene_producer.lower() in producer_classes:
            return True, f"sensitive crop next to ethylene producer {other.name}"
    return False, ""


def slot_is_compatible(state: State, batch: Batch, slot: Slot) -> tuple[bool, str]:
    """Full hard filter: band overlap, realised mean, then ethylene separation."""
    zone = state.zone(slot.zone_id)
    crop = state.crops[batch.crop]
    minimum = float(state.config.get("slotting.physical_min_overlap_c"))
    if band_overlap(zone.band, crop.band) < minimum:
        return (
            False,
            f"zone {zone.id} band {zone.band_min_c:.0f}-{zone.band_max_c:.0f} C does not "
            f"overlap the {crop.name} band {crop.safe_min_c:.0f}-{crop.safe_max_c:.0f} C",
        )
    if not state.zone_inside_crop_band(zone, crop):
        return (
            False,
            f"zone {zone.id} realised mean {zone.filter_temp_c:.1f} C "
            f"(setpoint {zone.setpoint_c:.1f} C) outside the {crop.name} band "
            f"{crop.safe_min_c:.0f}-{crop.safe_max_c:.0f} C",
        )
    blocked, reason = ethylene_blocked(state, batch, slot)
    if blocked:
        return False, reason
    return True, ""


def physically_possible_slots(state: State, batch: Batch) -> list[Slot]:
    """Engine rule for every policy: a crop only goes where its band overlaps.

    Storing okra in a 13 C room is not a policy choice, it is a mistake: the
    safe band and the zone band must share at least a small overlap. This rule is
    what makes P0's "any free slot" mean "any free physically safe slot".
    """
    crop = state.crops[batch.crop]
    minimum = float(state.config.get("slotting.physical_min_overlap_c"))
    out: list[Slot] = []
    for slot in state.free_slots():
        zone = state.zone(slot.zone_id)
        if band_overlap(zone.band, crop.band) >= minimum:
            out.append(slot)
    return out


def compatible_slots(state: State, batch: Batch) -> list[tuple[Slot, str]]:
    out: list[tuple[Slot, str]] = []
    for slot in state.free_slots():
        ok, reason = slot_is_compatible(state, batch, slot)
        if ok:
            out.append((slot, reason))
    return out


def score_slot(state: State, batch: Batch, slot: Slot) -> float:
    """Higher is better: urgency near the door, minus the compatibility penalty."""
    zone = state.zone(slot.zone_id)
    crop = state.crops[batch.crop]
    weights = state.config.section("slotting")
    w_urgency = float(weights["urgency_weight"]["value"])
    w_door = float(weights["door_weight"]["value"])
    w_compat = float(weights["compatibility_weight"]["value"])
    max_distance = max(1, max(s.door_distance for s in state.slots.values()))
    # Urgency uses the believed damage: a policy acts on what it knows (WP2).
    urgency = min(1.0, max(0.0, batch.belief))
    door_fit = 1.0 - slot.door_distance / max_distance
    penalty = state.band_penalty(zone, crop)
    return w_urgency * urgency + w_door * door_fit - w_compat * penalty


def slot_first_free(state: State, batch: Batch) -> tuple[str | None, str]:
    """P0 baseline: FIFO, any free physically safe slot. No other rules."""
    free = physically_possible_slots(state, batch)
    if not free:
        return None, "no physically safe slot"
    return free[0].id, "first free physically safe slot"


def slot_fefo_rules(state: State, batch: Batch) -> tuple[str | None, str]:
    """P1/P4: remaining-life FEFO plus compatibility rules, by score."""
    candidates = compatible_slots(state, batch)
    if not candidates:
        return None, "no safe slot"
    # Deterministic order first, then highest score: an equal score always goes to
    # the slot nearest the door, never to whichever slot the dict yielded last.
    ordered = sorted(
        candidates,
        key=lambda pair: (pair[0].door_distance, pair[0].row, pair[0].col, pair[0].id),
    )
    best_slot, _reason = ordered[0]
    best_score = score_slot(state, batch, best_slot)
    for slot, _reason in ordered[1:]:
        value = score_slot(state, batch, slot)
        if value > best_score + 1e-9:
            best_slot, best_score = slot, value
    return best_slot.id, "best compatible slot by urgency and door distance (equal scores go nearest the door)"


def slot_random_free(state: State, batch: Batch) -> tuple[str | None, str]:
    """P0m mixed storage: a random free slot in any room, no crop awareness.

    The pick is deterministic (seeded by the batch id and the current tick) so
    every run with the same seed reproduces the same slot choice, but the choice
    ignores crop bands, realised means and ethylene separation: crops can end up
    in any room, which is the point of the baseline.
    """
    free = state.free_slots()
    if not free:
        return None, "no free slot (mixed storage)"
    import random

    numeric = 0
    for ch in batch.id:
        if ch.isdigit():
            numeric = numeric * 10 + int(ch)
    rng = random.Random(numeric * 7919 + int(round(state.t_h * 100.0)))
    chosen = free[rng.randrange(len(free))]
    return chosen.id, "random free slot (mixed storage, not crop-aware)"


SLOTTERS = {
    "first_free": slot_first_free,
    "random_free": slot_random_free,
    "fefo_rules": slot_fefo_rules,
}


def pick_order(
    state: State,
    order: Order,
    mode: str,
) -> list[tuple[str, float]]:
    """Shipping plan for one buyer order: list of (batch_id, kg to ship)."""
    stock = [
        b
        for b in state.batches.values()
        if b.slot_id is not None and b.status == "stored" and b.crop == order.crop
    ]
    if mode == FEFO:
        # lowest remaining life first: damage is 1 - remaining-life fraction,
        # read from the belief (with perfect records that is the truth).
        stock.sort(key=lambda b: (-b.belief, b.arrival_h, b.id))
    else:
        stock.sort(key=lambda b: (b.arrival_h, b.id))
    remaining = float(order.kg)
    plan: list[tuple[str, float]] = []
    for batch in stock:
        if remaining <= 0:
            break
        take = min(batch.kg, remaining)
        if take <= 0:
            continue
        plan.append((batch.id, take))
        remaining -= take
    return plan


def pick_order_fifo(state: State, order: Order) -> list[tuple[str, float]]:
    return pick_order(state, order, FIFO)


def pick_order_fefo(state: State, order: Order) -> list[tuple[str, float]]:
    """Lowest remaining life first, then the buyer deadline."""
    stock = [
        b
        for b in state.batches.values()
        if b.slot_id is not None and b.status == "stored" and b.crop == order.crop
    ]
    stock.sort(key=lambda b: (-b.belief, order.deadline_h, b.arrival_h, b.id))
    remaining = float(order.kg)
    plan: list[tuple[str, float]] = []
    for batch in stock:
        if remaining <= 0:
            break
        take = min(batch.kg, remaining)
        if take <= 0:
            continue
        plan.append((batch.id, take))
        remaining -= take
    return plan


PICKERS = {
    FIFO: pick_order_fifo,
    FEFO: pick_order_fefo,
}


def config_weight(config: Config, key: str) -> float:  # pragma: no cover - small helper
    return float(config.get(f"slotting.{key}"))
