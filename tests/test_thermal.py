"""Gate G2: one lumped zone model, the tariff periods and the compressor COP."""

from __future__ import annotations

import math

import pytest

import thermal


def _step(temp, outside, ua=700.0, capacity=20160000.0, q_cool=0.0, q_load=0.0, dt_s=900.0):
    return thermal.zone_temperature_step(
        temp_c=temp,
        dt_s=dt_s,
        outside_c=outside,
        ua_w_per_k=ua,
        thermal_capacity_j_per_k=capacity,
        q_load_w=q_load,
        q_cool_w=q_cool,
    )


def test_zone_drifts_to_outside_with_cooling_off():
    temp = 9.5
    outside = 28.5
    for _ in range(400):
        temp = _step(temp, outside)
    assert abs(temp - outside) < 0.5


def test_analytic_step_matches_hand_calculation():
    ua = 700.0
    capacity = 20160000.0
    tau_s = capacity / ua  # 8 h
    temp = _step(9.5, 28.5, ua=ua, capacity=capacity, dt_s=tau_s)
    assert temp == pytest.approx(28.5 + (9.5 - 28.5) / math.e)


def test_hysteresis_thermostat_holds_the_band():
    temp = 9.5
    outside = 28.5
    stages = 0
    temperatures = []
    for _ in range(96 * 7):  # one week of 15-minute ticks
        if temp >= 10.0:
            stages = 2
        elif temp <= 9.0:
            stages = 0
        q_cool = thermal.q_cool([10000.0, 10000.0], stages)
        temp = _step(temp, outside, q_cool=q_cool, q_load=250.0)
        temperatures.append(temp)
    assert 8.0 <= min(temperatures)
    assert max(temperatures) <= 11.0
    assert 8.5 <= sum(temperatures) / len(temperatures) <= 10.5


def test_hard_limits():
    assert thermal.hard_floor_c(8.0, [7.0, 10.0]) == pytest.approx(10.0)
    assert thermal.hard_floor_c(8.0, []) == pytest.approx(8.0)
    assert thermal.hard_ceiling_c(11.0, [15.0, 13.0]) == pytest.approx(11.0)
    assert thermal.hard_ceiling_c(14.0, [15.0, 13.0]) == pytest.approx(13.0)


def test_tariff_periods_and_factor(config):
    assert thermal.tariff_period(19.0, config) == "peak"
    assert thermal.tariff_period(19.5, config) == "peak"
    assert thermal.tariff_period(12.0, config) == "day"
    assert thermal.tariff_period(2.0, config) == "offpeak"
    assert thermal.tariff_factor(19.0, config, "base") == pytest.approx(1.2)
    assert thermal.tariff_factor(19.0, config, "stress") == pytest.approx(2.0)
    assert thermal.tariff_factor(12.0, config, "base") == pytest.approx(1.0)
    assert thermal.tariff_factor(2.0, config, "base") == pytest.approx(0.5)
    assert thermal.tariff_factor(19.0, config, "flat") == pytest.approx(1.0)


def test_cop_and_energy(config):
    assert thermal.cop(20.0, config) > thermal.cop(40.0, config)
    assert thermal.cop(40.0, config) >= 1.2
    assert thermal.energy_kwh(2000.0, 900.0) == pytest.approx(0.5)


def test_door_heat_is_an_impulse():
    warmed = thermal.add_door_heat(9.5, 900000.0, 20160000.0)
    assert warmed == pytest.approx(9.5 + 900000.0 / 20160000.0)


def test_outside_temperature_shape(config):
    hot = thermal.outside_temperature(15.0, config)
    cold = thermal.outside_temperature(3.0, config)
    assert hot > cold
    assert abs(hot - cold) < 10.0
