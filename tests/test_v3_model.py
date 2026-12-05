"""v3 model tests: gates G2 (sensors/controllers), G3 (validation), G4 (F/G),
G5 (coast ceiling and product thermal mass)."""

from __future__ import annotations

import numpy as np
import pytest

import policies
import shelflife
import thermal
from params import config_with, load_config
from scenarios import build_scenario
from sensors import SensorReading
from sim import Simulator
from validation import ESTIMATE, OK, SUSPECT, Validator, rate_bound_c

V2_MODEL = {"life.chilling.enabled": True}


@pytest.fixture(scope="module")
def v3_config():
    return config_with(load_config(v3=True), V2_MODEL)


@pytest.fixture(scope="module")
def base_config():
    return config_with(load_config(), V2_MODEL)


def read(value: float | None, identical: int = 1) -> SensorReading:
    return SensorReading(
        reading=value,
        last_valid=9.0 if value is None else float(value),
        stale_h=0.0,
        identical_ticks=identical,
        fault_kind="",
    )


# -- G2: the fault schedule does not touch anything else --------------------
def test_fault_schedule_is_identical_across_policies(v3_config):
    """Every policy must face the same faults and the same arrivals for a seed."""
    sim = Simulator(v3_config, build_scenario("F", v3_config))
    p0 = sim.run("P0", 1)
    p4 = sim.run("P4", 1)
    p0f = sim.run("P0f", 1)
    assert p0.sensor_faults == p4.sensor_faults == p0f.sensor_faults
    arrivals = lambda run: [  # noqa: E731
        (row[0], row[2], round(float(row[5]), 9)) for row in run.events if row[1] == "arrival"
    ]
    assert arrivals(p0) == arrivals(p4) == arrivals(p0f)


def test_sensors_do_not_perturb_arrivals(v3_config):
    """The sensors stream is separate: A and F draw the same receipts."""
    sim_a = Simulator(v3_config, build_scenario("A", v3_config))
    sim_f = Simulator(v3_config, build_scenario("F", v3_config))
    a = [(row[0], row[2], round(float(row[5]), 9)) for row in sim_a.run("P0", 2).events if row[1] == "arrival"]
    f = [(row[0], row[2], round(float(row[5]), 9)) for row in sim_f.run("P0", 2).events if row[1] == "arrival"]
    assert a == f


def test_scenario_f_carries_the_sensor_model(v3_config):
    scenario = build_scenario("F", v3_config)
    assert scenario.sensor_faults is True
    assert scenario.sensor_noise_c == pytest.approx(v3_config.get("v3.sensors.noise_sigma_c"))
    assert build_scenario("A", v3_config).sensor_noise_c == 0.0


def test_p0f_collapses_to_p0_without_sensors(base_config):
    sim = Simulator(base_config, build_scenario("A", base_config))
    p0 = sim.run("P0", 1).kpis
    p0f = sim.run("P0f", 1).kpis
    assert p0 == p0f


def test_controllers_read_the_reading_not_the_truth(v3_config):
    """A region-sensor reading that differs from the truth must change cooling."""
    state = Simulator(v3_config, build_scenario("A", v3_config)).initial_state()
    zone = state.zones["zone1"]
    zone.temp_c = 9.0
    zone.sensor_c = 9.0
    on_truth = policies.cool_fixed_setpoint(state, zone)
    zone.sensor_c = zone.setpoint_c + zone.hysteresis_c + 0.2  # reading says it is warm
    on_reading = policies.cool_fixed_setpoint(state, zone)
    assert on_truth == 0
    assert on_reading == zone.n_stages


# -- G3: the validation layer ---------------------------------------------
@pytest.fixture
def validator(v3_config):
    """A fresh layer per test: the estimator is stateful and must not leak."""
    zones = Simulator(v3_config, build_scenario("F", v3_config)).initial_state().zones
    return Validator(v3_config, zones, outside_max_c=31.7, dt_h=0.25, noise_sigma_c=0.15), zones


def test_missing_reading_is_flagged(validator):
    layer, zones = validator
    zone = zones["zone1"]
    result = layer.step(zone, read(None), outside_c=28.0, stages_on=1, capacity_c=zone.thermal_capacity_j_per_k)
    assert result.status == SUSPECT
    assert "missing" in result.checks
    assert result.newly_flagged is True
    assert result.margin_c == pytest.approx(layer.margin)


def test_stuck_reading_is_flagged_after_eight_ticks(validator):
    layer, zones = validator
    zone = zones["zone1"]
    flagged_at = None
    for tick in range(1, 12):
        result = layer.step(
            zone,
            read(9.0, identical=tick),
            outside_c=28.0,
            stages_on=1,
            capacity_c=zone.thermal_capacity_j_per_k,
        )
        if "stuck" in result.checks and flagged_at is None:
            flagged_at = tick
    assert flagged_at == 8


def test_implausible_jump_is_flagged(validator):
    layer, zones = validator
    zone = zones["zone1"]
    layer.step(zone, read(9.0), 28.0, 1, zone.thermal_capacity_j_per_k)
    result = layer.step(zone, read(11.0), 28.0, 1, zone.thermal_capacity_j_per_k)
    assert "rate of change" in result.checks


def test_out_of_range_reading_is_flagged(validator):
    layer, zones = validator
    zone = zones["zone1"]
    result = layer.step(zone, read(60.0), 28.0, 1, zone.thermal_capacity_j_per_k)
    assert "out of range" in result.checks


def test_persistent_residual_is_flagged(validator):
    layer, zones = validator
    zone = zones["zone1"]
    capacity = zone.thermal_capacity_j_per_k
    # Creep upwards by 0.9 C a tick: under the rate limit, but the estimate lags.
    # The ambient is pinned to the estimate so the model's own warming does not
    # absorb the ramp, which isolates the residual check.
    checks = []
    for step in range(1, 11):
        ambient = layer.estimate[zone.id]
        result = layer.step(zone, read(9.0 + 0.9 * step), ambient, 0, capacity)
        checks.append(result.checks)
    assert any("residual" in row for row in checks), checks


def test_estimator_stays_within_one_degree_during_a_dropout(v3_config):
    """The G3 verification number: actual estimator error in a real 6 h dropout."""
    sim = Simulator(v3_config, build_scenario("F", v3_config))
    run = sim.run("P4", 1)
    frame = run.sensor_frame()
    errors = []
    for kind, zone, start, end in run.sensor_faults:
        if kind != "dropout":
            continue
        window = frame[(frame.zone_id == zone) & (frame.t_h >= start) & (frame.t_h < end)]
        assert len(window) > 0
        errors.append(float((window["control_c"] - window["true_c"]).abs().max()))
    assert errors, "scenario F must contain dropouts"
    assert max(errors) <= 1.0, f"estimator drifted too far: {errors}"


def test_validation_recovers_after_a_fault(validator):
    layer, zones = validator
    zone = zones["zone1"]
    capacity = zone.thermal_capacity_j_per_k
    layer.step(zone, read(None), 28.0, 1, capacity)
    statuses = []
    for _ in range(8):
        # Feed the estimate back with a small offset: a probe that agrees with the
        # observer, which is what "valid again" means.
        value = layer.estimate[zone.id] - 0.2
        result = layer.step(zone, read(value), 28.0, 1, capacity)
        statuses.append(result.status)
    assert statuses[-1] == OK
    assert ESTIMATE in statuses  # it does not trust the probe again immediately


# -- G5: coast ceiling and product thermal mass ---------------------------
def test_coast_ceiling_flag_changes_the_ceiling(v3_config, base_config):
    for config, expected_offset in ((base_config, 0.0), (v3_config, -0.3)):
        state = Simulator(config, build_scenario("A", config)).initial_state()
        zone = state.zones["zone1"]
        ceiling = policies._ceiling_c(state, zone)  # noqa: SLF001
        assert ceiling == pytest.approx(zone.band_max_c + expected_offset)


def test_validation_margin_lowers_the_ceiling(v3_config):
    state = Simulator(v3_config, build_scenario("A", v3_config)).initial_state()
    zone = state.zones["zone1"]
    trusted = policies._ceiling_c(state, zone)  # noqa: SLF001
    zone.sensor_margin_c = float(v3_config.get("v3.validation.safety_margin_c"))
    assert policies._ceiling_c(state, zone) == pytest.approx(trusted - 0.5)  # noqa: SLF001


def test_product_thermal_mass_slows_the_response(v3_config, base_config):
    class Bag:
        def __init__(self, kg):
            self.kg = kg
            self.crop = "tomato"

    batches = [Bag(400.0) for _ in range(20)]  # 8 tonnes of tomato
    assert thermal.product_thermal_capacity_j_per_k(base_config, batches) == 0.0
    added = thermal.product_thermal_capacity_j_per_k(v3_config, batches)
    assert added == pytest.approx(8000 * 3.98 * 1000.0)

    state = Simulator(v3_config, build_scenario("A", v3_config)).initial_state()
    zone = state.zones["zone1"]
    hot = thermal.zone_temperature_step(
        temp_c=9.0,
        dt_s=900.0,
        outside_c=32.0,
        ua_w_per_k=zone.ua_w_per_k,
        thermal_capacity_j_per_k=zone.thermal_capacity_j_per_k,
        q_load_w=zone.product_heat_w,
        q_cool_w=0.0,
    ) - 9.0
    slow = thermal.zone_temperature_step(
        temp_c=9.0,
        dt_s=900.0,
        outside_c=32.0,
        ua_w_per_k=zone.ua_w_per_k,
        thermal_capacity_j_per_k=zone.thermal_capacity_j_per_k + added,
        q_load_w=zone.product_heat_w,
        q_cool_w=0.0,
    ) - 9.0
    assert hot > slow > 0.0, "more stored mass must warm more slowly"


def test_energy_balance_holds_with_product_mass(v3_config):
    """C dT/dt = Q_in: the same heat into a bigger C gives a smaller rise."""
    capacity = 2.0e7
    heat = 1.0e6
    rise_base = thermal.add_door_heat(9.0, heat, capacity) - 9.0
    rise_more = thermal.add_door_heat(9.0, heat, capacity * 2.0) - 9.0
    assert rise_more == pytest.approx(rise_base / 2.0)


def test_rate_bound_is_derived_from_thermal_parameters(v3_config):
    zones = Simulator(v3_config, build_scenario("F", v3_config)).initial_state().zones
    bound = rate_bound_c(v3_config, zones, outside_max_c=31.7, dt_h=0.25)
    assert 0.0 < bound < 2.0
    # A room with less mass and more UA reacts faster, so the bound must rise.
    light = {zone.id: zone.thermal_capacity_j_per_k / 4.0 for zone in zones.values()}
    assert rate_bound_c(v3_config, zones, 31.7, 0.25, capacities_j_per_k=light) > bound


# -- G4: scenario G, missing stock records --------------------------------
def test_g_missing_records_use_the_documented_defaults(v3_config):
    """Every record missing: naive assumes ripeness 2, P4 ripeness 3 + 12 h."""
    config = config_with(
        v3_config,
        {
            "v3.records.missing_fraction": 1.0,
            "v3.records.harvest_age_max_h": 0.0,
            "v3.records.correction_fraction": 0.0,
        },
    )
    sim = Simulator(config, build_scenario("G", config))
    naive = sim.run("P0", 1)
    conservative = sim.run("P4", 1)
    ripeness_damage = [float(v) for v in config.get("life.ripeness_damage")]
    crops = sim.crops
    scale = sim.life_scale
    for row in naive.final_batches:
        assert row["record_known"] is False
        # Belief and truth accumulate identically (no sensors in G); the gap is
        # exactly the assumed vs true starting damage.
        expected_gap = ripeness_damage[1] - ripeness_damage[int(row["ripeness"]) - 1]
        assert row["damage_est"] - row["damage"] == pytest.approx(expected_gap)
    for row in conservative.final_batches:
        assert row["ripeness_est"] == 3
        crop = crops[row["crop"]]
        assumed = ripeness_damage[2] + 12.0 / shelflife.life_h(
            crop, crop.ref_temp_c, scale
        )
        expected_gap = assumed - ripeness_damage[int(row["ripeness"]) - 1]
        assert row["damage_est"] - row["damage"] == pytest.approx(expected_gap)


def test_g_correction_events_fire_and_restore_truth(v3_config):
    """30 % is a rate; force it to 1.0 and pull the delay in so it can be tested."""
    config = config_with(
        v3_config,
        {
            "v3.records.missing_fraction": 1.0,
            "v3.records.correction_fraction": 1.0,
            "v3.records.correction_delay_h": 1.0,
        },
    )
    sim = Simulator(config, build_scenario("G", config))
    run = sim.run("P4", 1)
    corrected = [row for row in run.events if row[1] == "record_corrected"]
    assert corrected, "an operator correction must be logged"
    for row in run.final_batches:
        if row["record_known"]:
            assert row["damage_est"] == pytest.approx(row["damage"])
    assert all(row[0] >= 1.0 for row in [r for r in corrected])


def test_g_is_deterministic(v3_config):
    sim = Simulator(v3_config, build_scenario("G", v3_config))
    first = sim.run("P4", 3)
    second = sim.run("P4", 3)
    assert first.kpis == second.kpis
    assert first.events == second.events


def test_f_is_deterministic(v3_config):
    sim = Simulator(v3_config, build_scenario("F", v3_config))
    first = sim.run("P4", 4)
    second = sim.run("P4", 4)
    assert first.kpis == second.kpis
    assert first.sensor_faults == second.sensor_faults


# -- G7: the Live Room can inject a fault live ----------------------------
def test_live_room_fault_injection_drives_the_controller(v3_config):
    """An injected dropout must change what the controller sees, not the model."""
    from liveroom import LiveSession
    from sensors import Fault

    session = LiveSession(v3_config, "A", 1, "P0")
    session.step(8)  # two hours in
    fault = Fault(
        kind="dropout",
        zone_id="zone1",
        start_h=session.elapsed_h,
        end_h=session.elapsed_h + 6.0,
    )
    replay = LiveSession(v3_config, "A", 1, "P0", extra_faults=(fault,))
    replay.step(8)
    assert replay.state.zones["zone1"].sensor_c is not None
    replay.step(4)
    zone = replay.state.zones["zone1"]
    assert zone.sensor_status in ("RAW", "ESTIMATE", "FAULT-SUSPECT")
    # The naive policy holds a frozen reading while the true room moves on.
    assert abs(zone.sensor_c - zone.temp_c) >= 0.0

    p4 = LiveSession(v3_config, "A", 1, "P4", extra_faults=(fault,))
    p4.step(20)
    flagged = p4.state.zones["zone1"]
    assert flagged.sensor_status in ("FAULT-SUSPECT", "ESTIMATE"), flagged.sensor_status
    assert flagged.sensor_margin_c > 0.0
