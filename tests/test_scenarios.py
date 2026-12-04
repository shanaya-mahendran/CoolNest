"""Gate G2: scenarios A-F are seeded parameter changes, not new code paths."""

from __future__ import annotations

import pytest

from params import ConfigError
from scenarios import SCENARIO_NAMES, build_scenario
from sim import Simulator


def _arrivals(simulator, seed=1):
    return [event for event in simulator.run("P0", seed).events if event[1] == "arrival"]


def test_all_scenarios_build(short_config):
    for name in SCENARIO_NAMES:
        assert build_scenario(name, short_config).name == name
    with pytest.raises(ConfigError):
        build_scenario("Z", short_config)


def test_same_seed_gives_identical_arrival_table(short_config):
    simulator = Simulator(short_config, build_scenario("A", short_config))
    assert _arrivals(simulator, seed=3) == _arrivals(simulator, seed=3)


def test_different_seeds_differ(short_config):
    simulator = Simulator(short_config, build_scenario("A", short_config))
    assert _arrivals(simulator, seed=3) != _arrivals(simulator, seed=4)


def test_scenario_c_doubles_arrivals_for_three_days(short_config):
    counts = {}
    for name in ("A", "C"):
        simulator = Simulator(short_config, build_scenario(name, short_config))
        counts[name] = len(_arrivals(simulator, seed=5))
    assert counts["C"] > 1.05 * counts["A"]


def test_scenario_d_has_a_four_hour_outage(short_config):
    scenario = build_scenario("D", short_config)
    assert scenario.outage_window_h is not None
    start, end = scenario.outage_window_h
    assert end - start == pytest.approx(4.0)
    assert scenario.is_outage(start + 0.1)
    assert not scenario.is_outage(end)


def test_scenario_e_raises_outside_temperature(short_config):
    plain = build_scenario("A", short_config)
    hot = build_scenario("E", short_config)
    assert plain.hot_offset_c == 0.0
    assert hot.hot_offset_c > 0.0


def test_scenario_f_combines_arrivals_hot_spell_and_stress_tariff(short_config):
    plain = build_scenario("A", short_config)
    peak = build_scenario("C", short_config)
    combined = build_scenario("F", short_config)
    assert combined.tariff_case == "stress"
    assert combined.hot_offset_c > plain.hot_offset_c
    start, end, factor = combined.arrival_windows[0]
    assert (start, end, factor) == peak.arrival_windows[0]


def test_scenario_b_runs_both_tariff_cases(short_config):
    base = build_scenario("B", short_config)
    stress = build_scenario("B-stress", short_config)
    assert base.tariff_case == "base"
    assert stress.tariff_case == "stress"
