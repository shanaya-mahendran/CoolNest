"""Gate G2/G4: diverse thresholds respond gradually, P3h switches together."""

from __future__ import annotations

import numpy as np
import pytest

import agents
from conftest import build_state, make_slots, make_zone
from model import Batch


def test_thresholds_spread_linearly(config):
    thresholds = agents.build_agents(config, "spread")
    expected = np.linspace(
        float(config.get("agents.theta_min")), float(config.get("agents.theta_max")), 5
    )
    assert np.allclose(thresholds, expected)


def test_p3h_uses_identical_thresholds(config):
    thresholds = agents.build_agents(config, "identical")
    assert np.allclose(thresholds, float(config.get("agents.theta_p3h")))


def test_spread_responds_gradually_identical_switches_together(config):
    spread = agents.build_agents(config, "spread")
    identical = agents.build_agents(config, "identical")
    spread_outputs, identical_outputs = set(), set()
    for stimulus in (0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6):
        spread_votes = agents.on_votes(spread, stimulus, 1.0, False, 4.0)
        identical_votes = agents.on_votes(identical, stimulus, 1.0, False, 4.0)
        spread_outputs.add(agents.stages_from_votes(spread_votes, 5, 2))
        identical_outputs.add(agents.stages_from_votes(identical_votes, 5, 2))
    assert 1 in spread_outputs, "some stimuli must switch only the first stage"
    assert 1 not in identical_outputs, "identical thresholds switch both stages together"


def test_tariff_factor_shifts_the_ladder(config):
    thresholds = agents.build_agents(config, "spread")
    offpeak = agents.on_votes(thresholds, 0.9, 0.5, False, 4.0)
    peak = agents.on_votes(thresholds, 0.9, 1.2, False, 4.0)
    assert peak < offpeak, "the peak tariff must suppress cooling votes"


def test_stochastic_variant_is_bounded(config):
    thresholds = agents.build_agents(config, "spread")
    votes = agents.on_votes(thresholds, 1.1, 1.0, True, 4.0)
    assert 0 <= votes <= len(thresholds)


def test_safety_override_fires_for_a_batch_near_its_limit(config, crop_table):
    zone = make_zone("zone1", 8.0, 11.0, 9.5)
    slots = make_slots("zone1", 1, 2)
    batch = Batch(
        id="b1", crop="okra", kg=10.0, arrival_h=0.0, ripeness=1, damage=0.95
    )
    batch.slot_id = "zone1-r0c0"
    batch.status = "stored"
    state = build_state(config, crop_table, {"zone1": zone}, slots, batches=[batch])
    fired, reason = agents.safety_override(state, zone)
    assert fired
    assert "limit" in reason


def test_safety_override_fires_near_the_band_top(config, crop_table):
    zone = make_zone("zone1", 8.0, 11.0, 9.5)
    zone.temp_c = 10.8
    slots = make_slots("zone1", 1, 1)
    state = build_state(config, crop_table, {"zone1": zone}, slots)
    fired, reason = agents.safety_override(state, zone)
    assert fired
    assert "band top" in reason


def test_safety_override_quiet_in_normal_operation(config, crop_table):
    zone = make_zone("zone1", 8.0, 11.0, 9.5)
    slots = make_slots("zone1", 1, 1)
    batch = Batch(
        id="b1", crop="okra", kg=10.0, arrival_h=0.0, ripeness=1, damage=0.1
    )
    batch.slot_id = "zone1-r0c0"
    batch.status = "stored"
    state = build_state(config, crop_table, {"zone1": zone}, slots, batches=[batch])
    fired, _ = agents.safety_override(state, zone)
    assert not fired
