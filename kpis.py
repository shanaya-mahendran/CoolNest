"""KPIs, computed only from the simulator event log.

Event tuple schema (EVENT_COLUMNS):
    t_h, type, batch_id, crop, zone_id, kg, kwh, cost_lkr, period, stages_on, detail

``kg`` carries the mass for arrival / pick / spoil events, and the counted
batch-hours for ``band_exposure`` events (documented in the Assumptions page).
No KPI is typed in anywhere: they all come from this table.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats

EVENT_COLUMNS: tuple[str, ...] = (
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

KPI_NAMES: dict[str, str] = {
    "spoilage_rate": "Spoilage rate (kg lost before dispatch / kg received)",
    "kwh_per_tonne": "Electricity used (kWh per tonne received)",
    "cost_per_tonne_lkr": "Electricity cost (LKR per tonne received)",
    "peak_share": "Share of cooling energy in the peak period",
    "batch_hours_out_band": "Guardrail: batch-hours outside the crop safe band",
    "overrides": "Safety overrides fired",
    "stage_changes": "Compressor stage changes (short-cycling count)",
    "unmet_kg": "Demand not dispatched (kg)",
}

# Column name and display scale for the stored 20-seed table. Spoilage and peak
# share are fractions in the CSV, so both are shown as percentages.
KPI_COLUMNS: dict[str, tuple[str, float]] = {
    "spoilage_rate": ("Spoiled %", 100.0),
    "kwh_per_tonne": ("kWh/t", 1.0),
    "cost_per_tonne_lkr": ("LKR/t", 1.0),
    "peak_share": ("Peak share %", 100.0),
    "batch_hours_out_band": ("Out-of-band batch-h", 1.0),
    "overrides": ("Overrides", 1.0),
    "stage_changes": ("Stage changes", 1.0),
    "unmet_kg": ("Unmet kg", 1.0),
}


def compute_kpis(events: list[tuple], received_kg_hint: float | None = None) -> dict[str, float]:
    """Every KPI from the event log. No other input is used."""
    received = 0.0
    spoiled = 0.0
    kwh = 0.0
    cost = 0.0
    peak_kwh = 0.0
    band_hours = 0.0
    overrides = 0
    stage_changes = 0
    unmet = 0.0
    for row in events:
        kind = row[1]
        if kind == "arrival":
            received += row[5]
        elif kind == "spoil":
            spoiled += row[5]
        elif kind == "energy":
            kwh += row[6]
            cost += row[7]
            if row[8] == "peak":
                peak_kwh += row[6]
        elif kind == "band_exposure":
            band_hours += row[5]
        elif kind == "override":
            overrides += 1
        elif kind == "stage_change":
            stage_changes += 1
        elif kind == "order_expired":
            unmet += row[5]
    tonnes = received / 1000.0
    return {
        "received_kg": received,
        "spoiled_kg": spoiled,
        "kwh": kwh,
        "cost_lkr": cost,
        "peak_kwh": peak_kwh,
        "spoilage_rate": (spoiled / received) if received > 0 else 0.0,
        "kwh_per_tonne": (kwh / tonnes) if tonnes > 0 else 0.0,
        "cost_per_tonne_lkr": (cost / tonnes) if tonnes > 0 else 0.0,
        "peak_share": (peak_kwh / kwh) if kwh > 0 else 0.0,
        "batch_hours_out_band": band_hours,
        "overrides": float(overrides),
        "stage_changes": float(stage_changes),
        "unmet_kg": unmet,
    }


def overshoot_ticks(events: list[tuple], band_max_by_zone: dict[str, float]) -> int:
    """Zone-ticks where the zone temperature sits above its band top.

    Read only from the temperature events of the log; the band top is a static
    scenario parameter, not a simulation result.
    """
    count = 0
    for row in events:
        if row[1] != "temperature":
            continue
        band_max = band_max_by_zone.get(row[4])
        if band_max is not None and row[-1] > band_max + 1e-12:
            count += 1
    return count


def mean_ci(values: list[float], confidence: float) -> tuple[float, float, float]:
    """Mean and 95% t-interval (mean, low, high) over independent seeds."""
    array = np.asarray([float(v) for v in values], dtype=float)
    n = len(array)
    if n == 0:
        raise ValueError("no values to aggregate")
    mean = float(array.mean())
    if n < 2:
        return mean, mean, mean
    standard_error = float(array.std(ddof=1)) / math.sqrt(n)
    t_value = float(stats.t.ppf((1.0 + confidence) / 2.0, n - 1))
    half_width = t_value * standard_error
    return mean, mean - half_width, mean + half_width


def summarise_by_policy(
    runs: list[dict[str, float]],
    policy_key: str,
    scenario: str,
    confidence: float,
) -> list[dict[str, float | str]]:
    """Rows for results/summary.csv: mean and interval per (policy, scenario, KPI)."""
    rows: list[dict[str, float | str]] = []
    for kpi in KPI_NAMES:
        values = [run[kpi] for run in runs]
        mean, low, high = mean_ci(values, confidence)
        rows.append(
            {
                "scenario": scenario,
                "policy": policy_key,
                "kpi": kpi,
                "mean": mean,
                "ci_low": low,
                "ci_high": high,
                "n_seeds": len(values),
            }
        )
    return rows
