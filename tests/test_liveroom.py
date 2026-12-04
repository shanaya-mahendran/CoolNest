"""Tests for the Live Room session: the stepped run must be the same run.

The page steers a generator instead of calling ``Simulator.run``. These tests
pin the equivalence, so the "same engine" claim is checked rather than asserted,
and check that an operator decision actually reaches the engine's own log.
"""

from __future__ import annotations

import pytest

import kpis
from liveroom import LiveSession
from scenarios import build_scenario
from sim import Simulator


@pytest.fixture(scope="module")
def scenario_b(config):
    return build_scenario("B", config)


@pytest.mark.parametrize("policy_key", ["P0", "P4"])
def test_stepping_to_the_end_matches_one_shot_run(config, scenario_b, policy_key):
    simulator = Simulator(config, scenario_b)
    one_shot = simulator.run(policy_key, 1)
    session = LiveSession(config, "B", 1, policy_key)
    session.run_to_end()
    assert session.finished
    assert session.result is not None
    assert len(session.events) == len(one_shot.events)
    for kpi_name, value in one_shot.kpis.items():
        assert session.result.kpis[kpi_name] == pytest.approx(value, abs=1e-9)
        assert kpis.compute_kpis(session.events)[kpi_name] == pytest.approx(
            value, abs=1e-9
        )


def test_receipt_is_slotted_by_the_engine_on_the_next_tick(config, scenario_b):
    session = LiveSession(config, "B", 1, "P4")
    session.step(24)
    receipt = session.register("tomato", 250.0, 1, 2.0)
    assert receipt.predicted_life_h > 0.0
    session.accept(receipt)
    events = session.step(1)
    slots = [row for row in events if row[1] == "slot" and row[2] == receipt.id]
    assert slots, "the engine did not log a slot for the accepted receipt"
    assert not [row for row in events if row[1] == "staged" and row[2] == receipt.id]


def test_override_places_the_batch_and_requires_a_reason(config, scenario_b):
    session = LiveSession(config, "B", 1, "P4")
    session.step(24)
    receipt = session.register("tomato", 200.0, 1, 1.0)
    with pytest.raises(ValueError):
        session.override(receipt, session.free_slot_ids()[0], "   ")
    chosen = session.free_slot_ids()[0]
    session.override(receipt, chosen, "buyer collects from this door")
    batch = session.state.batches[receipt.id]
    assert batch.slot_id == chosen
    assert batch.status == "stored"
    assert session.decisions[-1].reason == "buyer collects from this door"


def test_buyer_order_is_dispatched_by_the_engine_picker(config, scenario_b):
    session = LiveSession(config, "B", 1, "P4")
    session.step(40)
    rows, covered, _order = session.preview_order("tomato", 300.0, 24.0)
    if not rows:
        pytest.skip("no tomato stock in this seed yet")
    order = session.place_order("tomato", 300.0, 24.0)
    session.step(1)
    picks = session.manual_order_picks()
    assert picks, "the engine logged no pick for the operator's order"
    assert all(pick["order"] == order.id for pick in picks)
    assert sum(pick["kg"] for pick in picks) <= 300.0 + 1e-6
