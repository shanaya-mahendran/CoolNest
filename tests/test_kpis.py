"""Gate G2: KPIs from the log alone, checked against hand arithmetic."""

from __future__ import annotations

import math

import pytest

import kpis


def _row(t, kind, kg=0.0, kwh=0.0, cost=0.0, period="", temp=math.nan):
    return (t, kind, "", "", "", kg, kwh, cost, period, 0, "", temp)


def test_kpis_match_hand_calculation():
    events = [
        _row(0.0, "arrival", kg=1000.0),
        _row(1.0, "spoil", kg=200.0),
        _row(2.0, "energy", kwh=10.0, cost=348.0, period="peak"),
        _row(3.0, "energy", kwh=30.0, cost=435.0, period="offpeak"),
        _row(4.0, "band_exposure", kg=1.5),
        _row(5.0, "override"),
        _row(6.0, "stage_change"),
    ]
    values = kpis.compute_kpis(events)
    assert values["received_kg"] == pytest.approx(1000.0)
    assert values["spoiled_kg"] == pytest.approx(200.0)
    assert values["spoilage_rate"] == pytest.approx(0.2)
    assert values["kwh"] == pytest.approx(40.0)
    assert values["cost_lkr"] == pytest.approx(783.0)
    assert values["kwh_per_tonne"] == pytest.approx(40.0)
    assert values["cost_per_tonne_lkr"] == pytest.approx(783.0)
    assert values["peak_share"] == pytest.approx(0.25)
    assert values["batch_hours_out_band"] == pytest.approx(1.5)
    assert values["overrides"] == 1
    assert values["stage_changes"] == 1


def test_empty_log_is_all_zeros():
    values = kpis.compute_kpis([])
    assert values["spoilage_rate"] == 0.0
    assert values["peak_share"] == 0.0
    assert values["cost_per_tonne_lkr"] == 0.0


def test_mean_ci_matches_the_t_interval():
    confidence = 0.95
    mean, low, high = kpis.mean_ci([1.0, 2.0, 3.0, 4.0, 5.0], confidence)
    t_value = 2.7764451051977987  # t(0.975, 4)
    standard_error = 1.5811388300841898 / math.sqrt(5)
    half_width = t_value * standard_error
    assert mean == pytest.approx(3.0)
    assert low == pytest.approx(3.0 - half_width)
    assert high == pytest.approx(3.0 + half_width)


def test_summary_rows_cover_every_kpi():
    runs = [
        {name: 1.0 for name in kpis.KPI_NAMES},
        {name: 3.0 for name in kpis.KPI_NAMES},
    ]
    rows = kpis.summarise_by_policy(runs, "P0", "A", 0.95)
    assert len(rows) == len(kpis.KPI_NAMES)
    for row in rows:
        assert row["mean"] == pytest.approx(2.0)
        assert row["ci_low"] <= row["mean"] <= row["ci_high"]
        assert row["n_seeds"] == 2
