"""Gate G2: hard filters, urgency ordering and FEFO picking."""

from __future__ import annotations

import pytest

import slotting
from conftest import build_state, make_slots, make_zone
from model import Batch, Order


def _batch(batch_id, crop, kg=100.0, damage=0.0, ripeness=1, arrival=0.0):
    return Batch(
        id=batch_id,
        crop=crop,
        kg=kg,
        arrival_h=arrival,
        ripeness=ripeness,
        damage=damage,
    )


def _two_zone_state(config, crop_table):
    zone1 = make_zone("zone1", 8.0, 11.0, 9.5)
    zone2 = make_zone("zone2", 12.0, 14.0, 13.0)
    slots = {**make_slots("zone1", 1, 3), **make_slots("zone2", 2, 3)}
    return build_state(
        config, crop_table, {"zone1": zone1, "zone2": zone2}, slots
    )


def test_chilling_sensitive_crop_is_never_slotted_below_its_band(config, crop_table):
    state = _two_zone_state(config, crop_table)
    banana = _batch("b1", "banana")
    ok, reason = slotting.slot_is_compatible(state, banana, state.slot("zone1-r0c0"))
    assert not ok
    compatible = slotting.compatible_slots(state, banana)
    assert compatible, "banana must have a safe slot in the mild zone"
    assert all(slot.zone_id == "zone2" for slot, _ in compatible)
    assert reason, "the blocked slot must explain itself"


def test_okra_is_never_slotted_in_the_mild_zone(config, crop_table):
    state = _two_zone_state(config, crop_table)
    okra = _batch("o1", "okra")
    ok, _ = slotting.slot_is_compatible(state, okra, state.slot("zone2-r0c0"))
    assert not ok
    ok, _ = slotting.slot_is_compatible(state, okra, state.slot("zone1-r0c0"))
    assert ok


def test_ethylene_producers_never_neighbour_sensitive_crops(config, crop_table):
    state = _two_zone_state(config, crop_table)
    banana = _batch("b1", "banana", damage=0.0)
    slot_id, _ = slotting.slot_fefo_rules(state, banana)
    assert slot_id is not None
    banana.slot_id = slot_id
    state.batches[banana.id] = banana
    papaya = _batch("p1", "papaya")
    compatible = [slot.id for slot, _ in slotting.compatible_slots(state, papaya)]
    assert compatible, "papaya must still have a non-adjacent slot"
    for neighbour in state.adjacency[slot_id]:
        assert neighbour not in compatible


def test_near_spoilage_is_picked_first(config, crop_table):
    state = _two_zone_state(config, crop_table)
    old = _batch("t-old", "tomato", damage=0.9, arrival=0.0)
    fresh = _batch("t-new", "tomato", damage=0.05, arrival=10.0)
    for batch in (old, fresh):
        state.batches[batch.id] = batch
        batch.slot_id = slotting.slot_first_free(state, batch)[0]
    order = Order("o1", "tomato", 50.0, arrival_h=0.0, deadline_h=24.0)
    plan = slotting.pick_order_fefo(state, order)
    assert plan[0][0] == "t-old"
    fifo_plan = slotting.pick_order_fifo(state, order)
    assert fifo_plan[0][0] == "t-old"  # FIFO follows arrival here


def test_urgency_places_near_spoilage_nearer_the_door(config, crop_table):
    state = _two_zone_state(config, crop_table)
    old = _batch("t-old", "tomato", damage=0.9)
    fresh = _batch("t-new", "tomato", damage=0.05)
    old_slot, _ = slotting.slot_fefo_rules(state, old)
    state.batches[old.id] = old
    old.slot_id = old_slot
    old.status = "stored"
    fresh_slot, _ = slotting.slot_fefo_rules(state, fresh)
    assert state.slot(old_slot).door_distance <= state.slot(fresh_slot).door_distance


def test_no_safe_slot_is_reported(config, crop_table):
    zone1 = make_zone("zone1", 8.0, 11.0, 9.5)
    slots = make_slots("zone1", 1, 2)
    state = build_state(config, crop_table, {"zone1": zone1}, slots)
    slot_id, reason = slotting.slot_fefo_rules(state, _batch("b1", "banana"))
    assert slot_id is None
    assert "no safe slot" in reason


def test_full_room_reports_no_free_slot(config, crop_table):
    zone2 = make_zone("zone2", 12.0, 14.0, 13.0)
    slots = make_slots("zone2", 1, 1)
    state = build_state(config, crop_table, {"zone2": zone2}, slots)
    first = _batch("t1", "tomato")
    state.batches[first.id] = first
    first.slot_id = "zone2-r0c0"
    first.status = "stored"
    slot_id, reason = slotting.slot_first_free(state, _batch("t2", "tomato"))
    assert slot_id is None
    assert "no physically safe slot" in reason


def test_hard_filter_uses_the_realised_mean_not_the_setpoint(config, crop_table):
    """A room set at 13 C that runs at 12 C is a 12 C room for the produce."""
    zone = make_zone("zone1", 11.0, 13.0, 13.0, realised_mean=12.0)
    slots = make_slots("zone1", 1, 2)
    state = build_state(config, crop_table, {"zone1": zone}, slots)
    ok, _ = slotting.slot_is_compatible(
        state, _batch("t1", "tomato"), state.slot("zone1-r0c0")
    )
    assert ok


def test_realised_mean_above_the_crop_band_is_rejected(config, crop_table):
    """A 13 C setpoint that runs at 13.3 C may not store tomato or papaya."""
    zone = make_zone("zone1", 12.0, 14.0, 13.0, realised_mean=13.3)
    slots = make_slots("zone1", 1, 2)
    state = build_state(config, crop_table, {"zone1": zone}, slots)
    ok, reason = slotting.slot_is_compatible(
        state, _batch("t1", "tomato"), state.slot("zone1-r0c0")
    )
    assert not ok
    assert "13.3" in reason


def test_engine_design_gives_every_arriving_crop_a_room(short_config):
    """Gate G2 spec fix: every crop arriving in a scenario has a room."""
    from crops import load_crops
    from scenarios import build_scenario
    from sim import Simulator

    crops = load_crops(short_config)
    for name in ("A", "B", "C", "D", "E", "F"):
        scenario = build_scenario(name, short_config)
        simulator = Simulator(short_config, scenario, crops=crops)
        means = simulator.zone_means(1)
        mix = scenario.supply_mix or short_config.get("arrivals.supply_mix")
        for crop_name in mix:
            if float(mix[crop_name]) <= 0:
                continue
            crop = crops[crop_name]
            homes = [
                zone_id
                for zone_id, mean in means.items()
                if crop.safe_min_c <= mean <= crop.safe_max_c
            ]
            assert homes, (
                f"scenario {name}: {crop_name} "
                f"{crop.safe_min_c:.0f}-{crop.safe_max_c:.0f} C has no room in "
                f"{ {z: round(m, 2) for z, m in means.items()} }"
            )


def test_pick_order_partial_shipment(config, crop_table):
    state = _two_zone_state(config, crop_table)
    batch = _batch("t1", "tomato", kg=40.0, damage=0.5)
    state.batches[batch.id] = batch
    batch.slot_id = slotting.slot_first_free(state, batch)[0]
    order = Order("o1", "tomato", 100.0, arrival_h=0.0, deadline_h=24.0)
    plan = slotting.pick_order_fefo(state, order)
    assert len(plan) == 1
    assert plan[0][0] == "t1"
    assert plan[0][1] == pytest.approx(40.0)
