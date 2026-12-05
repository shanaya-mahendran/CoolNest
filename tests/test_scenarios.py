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


def test_scenario_f_is_layout_a_plus_the_sensor_model(short_config):
    """v3 redefines F: layout A with the WP1 sensor model and faults, no stress overlay.

    v2's F was "combined stress" (C + E + stress tariff). The brief moves F to the
    sensor case; the three stress ingredients stay covered by C, E and B-stress.
    """
    plain = build_scenario("A", short_config)
    faults = build_scenario("F", short_config)
    assert faults.zone_set == plain.zone_set == "A"
    assert faults.tariff_case == plain.tariff_case
    assert faults.hot_offset_c == plain.hot_offset_c == 0.0
    assert faults.arrival_windows == plain.arrival_windows == ()
    assert faults.sensor_faults is True
    assert faults.sensor_noise_c > 0.0
    assert plain.sensor_faults is False and plain.sensor_noise_c == 0.0


def test_scenario_g_is_layout_a_with_missing_records(short_config):
    records = build_scenario("G", short_config)
    assert records.zone_set == "A"
    assert records.missing_records is True
    assert records.sensor_faults is False
    out = build_scenario("A", short_config)
    assert out.missing_records is False


def test_scenario_b_runs_both_tariff_cases(short_config):
    base = build_scenario("B", short_config)
    stress = build_scenario("B-stress", short_config)
    assert base.tariff_case == "base"
    assert stress.tariff_case == "stress"
