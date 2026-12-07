"""Gate G4: the six policy entries, exact labels and one engine path."""

from __future__ import annotations

import pytest

import policies
from scenarios import build_scenario
from sim import Simulator


def test_labels_are_exact():
    # v3 adds P0f and P4nv; the audit adds P1f (P1 plus P0f's fail-safe).
    assert [policies.POLICY_LABELS[key] for key in policies.POLICY_ORDER] == [
        "P0m mixed storage",
        "P0s safety-checked baseline",
        "P0f fail-safe heuristic",
        "P1 rules",
        "P1f rules + fail-safe",
        "P2 price rule",
        "P3 zone agents",
        "P3h ablation",
        "P4 CoolNest",
        "P4nv no sensor validation",
    ]


def test_policy_entries_match_the_fixed_table():
    expected = {
        "P0m": ("random_free", "fifo", "fixed_setpoint"),
        "P0": ("first_free", "fifo", "fixed_setpoint"),
        "P0f": ("first_free", "fifo", "fixed_setpoint_failsafe"),
        "P1": ("fefo_rules", "fefo", "fixed_setpoint"),
        "P1f": ("fefo_rules", "fefo", "fixed_setpoint_failsafe"),
        "P2": ("first_free", "fifo", "price_threshold"),
        "P3": ("first_free", "fifo", "agents_spread"),
        "P3h": ("first_free", "fifo", "agents_identical"),
        "P4": ("fefo_rules", "fefo", "agents_spread"),
        "P4nv": ("fefo_rules", "fefo", "agents_spread"),
    }
    assert set(expected) == set(policies.POLICY_ORDER)
    for key, expected_functions in expected.items():
        policy = policies.get_policy(key)
        assert (policy.slotting, policy.picking, policy.cooling) == expected_functions
        assert policy.label == policies.POLICY_LABELS[key]


def test_p3_and_p3h_differ_only_in_cooling():
    p3 = policies.get_policy("P3")
    p3h = policies.get_policy("P3h")
    assert (p3.slotting, p3.picking) == (p3h.slotting, p3h.picking)
    assert p3.cooling != p3h.cooling
    assert p3.cooling == "agents_spread" and p3h.cooling == "agents_identical"


def test_unknown_policy_fails_loudly():
    # P5 exists as a v4 policy entry; use a key that is genuinely absent.
    with pytest.raises(KeyError):
        policies.get_policy("P9")


def test_every_policy_runs_through_the_same_engine(short_config):
    simulator = Simulator(short_config, build_scenario("A", short_config))
    for key in policies.POLICY_ORDER:
        run = simulator.run(key, 1)
        assert run.policy == key
        assert run.kpis["received_kg"] > 0
        assert run.kpis["kwh"] >= 0
