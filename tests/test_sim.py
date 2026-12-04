"""Gate G2/G4: a 14-day run completes, is reproducible, and KPIs trace to the log."""

from __future__ import annotations

import pytest

import policies
from scenarios import build_scenario
from sim import Simulator


@pytest.fixture(scope="module")
def fourteen_day_p0(config):
    simulator = Simulator(config, build_scenario("A", config))
    return simulator.run("P0", 1)


def test_fourteen_day_p0_run_completes(fourteen_day_p0):
    events = fourteen_day_p0.events
    arrivals = [event for event in events if event[1] == "arrival"]
    picks = [event for event in events if event[1] == "pick"]
    temperatures = [event for event in events if event[1] == "temperature"]
    energies = [event for event in events if event[1] == "energy"]
    assert arrivals and picks and temperatures and energies
    # one temperature line per zone per tick; scenario A has three rooms
    assert len(temperatures) == 14 * 96 * len(fourteen_day_p0.final_temps)
    values = fourteen_day_p0.kpis
    assert 0.0 < values["spoilage_rate"] < 1.0
    assert values["kwh"] > 0
    assert values["cost_lkr"] > 0
    assert 0.0 <= values["peak_share"] <= 1.0
    assert values["batch_hours_out_band"] >= 0.0


def test_same_seed_same_output(short_config):
    simulator = Simulator(short_config, build_scenario("A", short_config))
    first = simulator.run("P4", 7)
    second = simulator.run("P4", 7)
    assert first.kpis == second.kpis
    assert first.events == second.events


def test_policies_see_identical_arrivals(short_config):
    simulator = Simulator(short_config, build_scenario("B", short_config))
    runs = [simulator.run(key, 2) for key in policies.POLICY_ORDER]
    arrivals = [[event for event in run.events if event[1] == "arrival"] for run in runs]
    assert all(table == arrivals[0] for table in arrivals[1:])


def test_guardrail_kpi_is_the_log_exposure(short_config):
    simulator = Simulator(short_config, build_scenario("A", short_config))
    run = simulator.run("P0", 3)
    exposure = sum(event[5] for event in run.events if event[1] == "band_exposure")
    assert run.kpis["batch_hours_out_band"] == pytest.approx(exposure)


def test_throughput_assumption_is_documented_and_consistent(config):
    batches = float(config.get("arrivals.batches_per_day"))
    midpoint = 0.5 * (
        float(config.get("arrivals.kg_min")) + float(config.get("arrivals.kg_max"))
    )
    assert midpoint * batches == pytest.approx(
        float(config.get("arrivals.kg_per_day")), rel=0.05
    )
    order_midpoint = 0.5 * (
        float(config.get("orders.kg_min")) + float(config.get("orders.kg_max"))
    )
    assert order_midpoint * float(config.get("orders.orders_per_day")) == pytest.approx(
        float(config.get("orders.kg_per_day")), rel=0.05
    )


def test_events_frame_has_the_log_schema(fourteen_day_p0):
    frame = fourteen_day_p0.events_frame
    assert list(frame.columns) == list(
        (
            "t_h",
            "type",
            "batch_id",
            "crop",
            "zone_id",
            "kg",
            "kwh",
            "cost_lkr",
            "period",
            "stages_on",
            "detail",
            "temp_c",
        )
    )
    assert len(frame) == len(fourteen_day_p0.events)
