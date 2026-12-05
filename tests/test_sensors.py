"""Tests for the WP1 sensor model and fault generator (gate G2)."""

from __future__ import annotations

import numpy as np
import pytest

from params import load_config
from sensors import DROPOUT, FAULT_TYPES, SPIKE, STUCK, SensorSuite, fault_schedule


def sensor_rng(seed: int) -> np.random.Generator:
    """The fourth SeedSequence child: the sensors stream.

    ``spawn(4)[3]`` is the new stream. Children 0-2 stay exactly what v2 used,
    which is why adding it cannot move an arrival, door or order draw.
    """
    return np.random.default_rng(np.random.SeedSequence(int(seed)).spawn(4)[3])


@pytest.fixture(scope="module")
def config():
    return load_config()


def make_suite(config, sigma=0.15, faults=(), zones=("zone1",), temp=9.0, dt=0.25):
    return SensorSuite(
        config,
        noise_sigma_c=sigma,
        faults=tuple(faults),
        initial_temps={zone: temp for zone in zones},
        dt_h=dt,
    )


def run_ticks(suite, config, ticks, temp=9.0, seed=1, start=0.0):
    rng = sensor_rng(seed)
    out = {}
    for index in range(ticks):
        t_h = start + index * suite.dt_h
        truth = {zone: temp for zone in suite._last_valid}  # noqa: SLF001 - test helper
        out[t_h] = suite.step(t_h, truth, rng)
    return out


# -- fault schedule ---------------------------------------------------------
def test_schedule_has_one_of_each_fault_per_zone(config):
    zones = ["zone1", "zone2", "zone3"]
    faults = fault_schedule(config, zones, sensor_rng(1), 0.0, 14.0)
    assert len(faults) == len(zones) * len(FAULT_TYPES)
    for zone in zones:
        kinds = sorted(f.kind for f in faults if f.zone_id == zone)
        assert kinds == sorted(FAULT_TYPES)


def test_schedule_windows_never_overlap(config):
    faults = fault_schedule(config, ["zone1"], sensor_rng(7), 0.0, 14.0)
    ordered = sorted(faults, key=lambda f: f.start_h)
    for earlier, later in zip(ordered, ordered[1:]):
        assert earlier.end_h <= later.start_h, (earlier, later)


def test_schedule_is_deterministic_and_seed_dependent(config):
    first = fault_schedule(config, ["zone1"], sensor_rng(3), 0.0, 14.0)
    second = fault_schedule(config, ["zone1"], sensor_rng(3), 0.0, 14.0)
    other = fault_schedule(config, ["zone1"], sensor_rng(4), 0.0, 14.0)
    assert first == second
    assert first != other


def test_schedule_honours_configured_lengths(config):
    faults = {f.kind: f for f in fault_schedule(config, ["zone1"], sensor_rng(2), 0.0, 14.0)}
    assert faults[DROPOUT].duration_h == pytest.approx(config.get("v3.sensors.dropout_h"))
    assert faults[STUCK].duration_h == pytest.approx(config.get("v3.sensors.stuck_h"))
    assert faults[SPIKE].duration_h == pytest.approx(config.get("v3.sensors.spike_window_h"))


# -- readings ---------------------------------------------------------------
def test_noise_free_sensor_reports_the_truth(config):
    suite = make_suite(config, sigma=0.0)
    rng = sensor_rng(1)
    reading = suite.step(0.0, {"zone1": 9.25}, rng)["zone1"]
    assert reading.reading == pytest.approx(9.25)
    assert reading.stale_h == 0.0
    assert suite.active is False


def test_dropout_returns_no_reading_and_goes_stale(config):
    fault = [f for f in fault_schedule(config, ["zone1"], sensor_rng(1), 0.0, 14.0) if f.kind == DROPOUT][0]
    suite = make_suite(config, faults=[fault])
    ticks = int(round((fault.duration_h + 2.0) / 0.25))
    out = run_ticks(suite, config, ticks, start=fault.start_h)
    inside = [row["zone1"] for t_h, row in out.items() if fault.contains(t_h)]
    assert inside, "the dropout window must be inside the sampled range"
    assert all(row.reading is None for row in inside)
    assert inside[-1].stale_h >= 1.0  # past P0f's fail-safe threshold
    # It recovers: after the window the reading comes back.
    after = [row["zone1"] for t_h, row in out.items() if t_h >= fault.end_h]
    assert after and after[0].reading is not None


def test_stuck_reading_is_frozen(config):
    fault = [f for f in fault_schedule(config, ["zone1"], sensor_rng(1), 0.0, 14.0) if f.kind == STUCK][0]
    suite = make_suite(config, faults=[fault])
    rng = sensor_rng(1)
    values = []
    for index in range(int(round((fault.end_h + 1.0) / 0.25)) + 1):
        t_h = index * 0.25
        truth = 9.0 if not fault.contains(t_h) else 9.0 + index  # truth moves on
        values.append((t_h, suite.step(t_h, {"zone1": truth}, rng)["zone1"]))
    inside = [row.reading for t_h, row in values if fault.contains(t_h) and row.reading is not None]
    assert len(set(inside)) == 1, "a stuck sensor repeats one value for the whole window"
    assert any(row.identical_ticks >= 8 for t_h, row in values if fault.contains(t_h))


def test_spike_window_produces_offsets_of_the_configured_size(config):
    fault = [f for f in fault_schedule(config, ["zone1"], sensor_rng(1), 0.0, 14.0) if f.kind == SPIKE][0]
    suite = make_suite(config, sigma=0.0, faults=[fault], temp=9.0)
    rng = sensor_rng(1)
    offsets = []
    for index in range(int(round(fault.end_h / 0.25)) + 1):
        t_h = index * 0.25
        reading = suite.step(t_h, {"zone1": 9.0}, rng)["zone1"].reading
        if reading is not None:
            offsets.append(round(reading - 9.0, 9))
    spiked = [value for value in offsets if abs(value) > 1e-9]
    assert spiked, "the spike window must actually spike at least once"
    assert all(abs(abs(value) - config.get("v3.sensors.spike_magnitude_c")) < 1e-9 for value in spiked)


def test_sensor_noise_matches_sigma(config):
    suite = make_suite(config, sigma=0.15)
    rng = sensor_rng(5)
    values = []
    for index in range(4000):
        values.append(suite.step(index * 0.25, {"zone1": 9.0}, rng)["zone1"].reading)
    sigma = float(np.std(np.asarray(values, dtype=float), ddof=1))
    assert sigma == pytest.approx(0.15, abs=0.01)


def test_suite_without_faults_reports_valid_every_tick(config):
    suite = make_suite(config, sigma=0.0)
    out = run_ticks(suite, config, 20)
    assert all(row["zone1"].fault_kind == "" for row in out.values())
    assert all(row["zone1"].reading is not None for row in out.values())
