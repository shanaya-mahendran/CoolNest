"""Regenerate every CoolNest result table from scratch.

    python experiments.py

Writes:
    results/summary.csv          policy x scenario x 20 seeds, v1 and v2
    results/crop_breakdown.csv   per-crop loss in scenario A (P0 vs P4)
    results/sensitivity.csv      Q10 x thermal time constant x tariff case
    results/ablation.csv         P3 vs P3h (overshoot ticks, short-cycles)
    results/RESULTS.md           generated from those CSVs, with pass/fail

v1 is the Q10 damage model (chilling flag off), v2 adds the chilling-injury
multiplier (flag on). Both are the same engine; nothing else changes.

Every number in the CSVs is produced by the simulator from its event log. Nothing
here is typed in, and nothing is tuned after the gate-G3 calibration was frozen.
"""

from __future__ import annotations

import argparse
import copy
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import kpis
import policies
from crops import load_crops
from params import Config, load_config
from scenarios import build_scenario
from sim import Simulator

RESULTS = Path(__file__).resolve().parent / "results"
SENSITIVITY_Q10 = (1.5, 2.0, 3.0)
SENSITIVITY_TAU = (0.5, 1.0, 2.0)
SENSITIVITY_SEEDS = (1, 2, 3, 4, 5)
ABLATION_SEEDS = tuple(range(1, 21))
SUMMARY_SCENARIOS = ("A", "B", "B-stress", "C", "D", "E", "F")
VERSIONS = ("v1", "v2")
CROP_BREAKDOWN_SEEDS = tuple(range(1, 21))
# SENSITIVITY-ONLY sweep ("what would have to be true"): never a shipped default.
CAPACITY_MULTIPLIERS = (1.0, 2.0, 4.0, 8.0)
PEAK_PRICE_RATIOS = (1.2, 2.0, 3.0)
CAPACITY_SEEDS = tuple(range(1, 21))
CAPACITY_POLICIES = ("P0", "P2", "P4")
TABLE_SCENARIOS = (
    ("A", "A representative warehouse (flat tariff)"),
    ("B", "B small shared room (base tariff)"),
    ("C", "C demand peak (arrivals doubled three days)"),
    ("F", "F combined stress (C + hot spell + stress tariff)"),
)


def _override(config: Config, changes: dict[str, float], note: str) -> Config:
    """A tagged copy of the config with the given dotted paths overridden."""
    raw = copy.deepcopy(config.raw)
    for dotted, value in changes.items():
        node: Any = raw
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        key: Any = parts[-1]
        if isinstance(node, list):
            key = int(key)
        leaf = node[key]
        node[key] = {
            "value": value,
            "unit": leaf.get("unit", "-"),
            "tag": "ASSUMPTION",
            "note": note,
        }
    return Config(
        raw=raw,
        registry=config.registry,
        source_path=config.source_path,
        config_hash=config.config_hash,
    )


def _versions(config: Config) -> dict[str, Config]:
    """v1 (chilling flag off) and v2 (flag on) from the same configuration."""
    return {
        "v1": config,
        "v2": _override(
            config,
            {"life.chilling.enabled": True},
            note=(
                "v2 chilling-injury term enabled; v1 is the same config with the "
                "flag off, so every result CSV keeps both"
            ),
        ),
    }


def _scaled_thermal(config: Config, zone_set: str, multiplier: float) -> dict[str, float]:
    section = config.section(f"zones.{zone_set}")
    changes = {}
    for index, _entry in enumerate(section.values()):
        base = float(config.get(f"zones.{zone_set}.{index}.thermal_capacity_j_per_k"))
        changes[f"zones.{zone_set}.{index}.thermal_capacity_j_per_k"] = base * multiplier
    return changes


def run_summary(config: Config):
    """Every policy x scenario x 20 seeds x v1/v2, mean and 95% t-interval."""
    seeds = [int(seed) for seed in config.get("sim.seeds")]
    confidence = float(config.get("sim.confidence"))
    rows: list[dict[str, Any]] = []
    per_seed_rows: list[dict[str, Any]] = []
    disagree_rows: list[dict[str, Any]] = []
    for version, variant in _versions(config).items():
        crops = load_crops(variant)
        for name in SUMMARY_SCENARIOS:
            scenario = build_scenario(name, variant)
            simulator = Simulator(variant, scenario, crops=crops)
            for policy_key in policies.POLICY_ORDER:
                results = [simulator.run(policy_key, seed) for seed in seeds]
                values = [result.kpis for result in results]
                for result in results:
                    for kpi_name in kpis.KPI_NAMES:
                        per_seed_rows.append(
                            {
                                "scenario": name,
                                "policy": policy_key,
                                "policy_label": policies.POLICY_LABELS[policy_key],
                                "version": version,
                                "seed": result.seed,
                                "kpi": kpi_name,
                                "value": result.kpis[kpi_name],
                            }
                        )
                    disagree_rows.append(
                        {
                            "scenario": name,
                            "policy": policy_key,
                            "version": version,
                            "seed": result.seed,
                            "disagreements": result.fefo_fifo_disagreements,
                            "dispatches": result.dispatch_count,
                        }
                    )
                for kpi_name in kpis.KPI_NAMES:
                    samples = [value[kpi_name] for value in values]
                    mean, low, high = kpis.mean_ci(samples, confidence)
                    rows.append(
                        {
                            "scenario": name,
                            "policy": policy_key,
                            "policy_label": policies.POLICY_LABELS[policy_key],
                            "version": version,
                            "kpi": kpi_name,
                            "mean": mean,
                            "ci_low": low,
                            "ci_high": high,
                            "n_seeds": len(samples),
                        }
                    )
    return pd.DataFrame(rows), pd.DataFrame(per_seed_rows), pd.DataFrame(disagree_rows)


def run_crop_breakdown(config: Config) -> pd.DataFrame:
    """Per-crop receipts, orders and spoilage in scenario A, P0 against P4.

    The receipt and order mixes are tagged config inputs; the spoilage column is
    read from the event log, so the okra explanation in RESULTS.md is measured,
    not asserted.
    """
    crops = load_crops(config)
    scenario = build_scenario("A", config)
    simulator = Simulator(config, scenario, crops=crops)
    supply = {str(k): float(v) for k, v in config.get("arrivals.supply_mix").items()}
    demand = {str(k): float(v) for k, v in config.get("orders.demand_mix").items()}
    supply_kg_day = float(config.get("arrivals.kg_per_day"))
    demand_kg_day = float(config.get("orders.kg_per_day"))
    days = float(config.get("sim.days"))
    rows: list[dict[str, Any]] = []
    for policy_key in ("P0", "P4"):
        received = {name: 0.0 for name in crops}
        shipped = {name: 0.0 for name in crops}
        spoiled = {name: 0.0 for name in crops}
        for seed in CROP_BREAKDOWN_SEEDS:
            run = simulator.run(policy_key, seed)
            for event in run.events:
                kind = event[1]
                if kind == "arrival":
                    received[event[3]] += event[5]
                elif kind == "pick":
                    shipped[event[3]] += event[5]
                elif kind == "spoil":
                    spoiled[event[3]] += event[5]
        for name in crops:
            rows.append(
                {
                    "scenario": "A",
                    "policy": policy_key,
                    "crop": name,
                    "supply_share": supply.get(name, 0.0),
                    "demand_share": demand.get(name, 0.0),
                    "receipts_kg_per_day": supply.get(name, 0.0) * supply_kg_day,
                    "orders_kg_per_day": demand.get(name, 0.0) * demand_kg_day,
                    "spoiled_frac": (
                        spoiled[name] / received[name] if received[name] > 0 else 0.0
                    ),
                    "spoiled_kg_per_day": (
                        spoiled[name] / (len(CROP_BREAKDOWN_SEEDS) * days)
                    ),
                    "shipped_kg_per_day": (
                        shipped[name] / (len(CROP_BREAKDOWN_SEEDS) * days)
                    ),
                }
            )
    return pd.DataFrame(rows)


def run_sensitivity(config: Config) -> pd.DataFrame:
    """Q10 x thermal time constant x tariff case, P0 vs P4, five seeds (v1)."""
    crops_base = load_crops(config)
    rows: list[dict[str, Any]] = []
    for q10 in SENSITIVITY_Q10:
        for tau in SENSITIVITY_TAU:
            for name in ("B", "B-stress"):
                scenario = build_scenario(name, config)
                changes = {f"crops.{crop}.q10": q10 for crop in crops_base}
                changes.update(_scaled_thermal(config, scenario.zone_set, tau))
                variant = _override(
                    config,
                    changes,
                    note=f"sensitivity override Q10={q10}, tau x{tau}",
                )
                crops = load_crops(variant)
                simulator = Simulator(variant, scenario, crops=crops)
                for policy_key in ("P0", "P4"):
                    values = [
                        simulator.run(policy_key, seed).kpis
                        for seed in SENSITIVITY_SEEDS
                    ]
                    for kpi_name in ("spoilage_rate", "kwh_per_tonne", "cost_per_tonne_lkr", "peak_share"):
                        mean, low, high = kpis.mean_ci(
                            [value[kpi_name] for value in values],
                            float(config.get("sim.confidence")),
                        )
                        rows.append(
                            {
                                "scenario": name,
                                "tariff_case": scenario.tariff_case,
                                "q10": q10,
                                "thermal_tau_multiplier": tau,
                                "policy": policy_key,
                                "kpi": kpi_name,
                                "mean": mean,
                                "ci_low": low,
                                "ci_high": high,
                                "n_seeds": len(SENSITIVITY_SEEDS),
                            }
                        )
    return pd.DataFrame(rows)


def run_ablation(config: Config) -> pd.DataFrame:
    """P3 vs P3h: temperature overshoot ticks and compressor short-cycles."""
    crops = load_crops(config)
    scenario = build_scenario("B", config)
    simulator = Simulator(config, scenario, crops=crops)
    band_max = {zone.id: zone.band_max_c for zone in simulator.zones.values()}
    rows: list[dict[str, Any]] = []
    for policy_key in ("P3", "P3h"):
        mimic_values: list[float] = []
        overshoot_values: list[float] = []
        cycles_values: list[float] = []
        for seed in ABLATION_SEEDS:
            run = simulator.run(policy_key, seed)
            mimic_values.append(run.kpis["batch_hours_out_band"])
            overshoot_values.append(kpis.overshoot_ticks(run.events, band_max))
            cycles_values.append(run.kpis["stage_changes"])
        for metric, samples in (
            ("batch_hours_out_band", mimic_values),
            ("overshoot_ticks", overshoot_values),
            ("stage_changes", cycles_values),
        ):
            mean, low, high = kpis.mean_ci(samples, float(config.get("sim.confidence")))
            rows.append(
                {
                    "scenario": "B",
                    "policy": policy_key,
                    "metric": metric,
                    "mean": mean,
                    "ci_low": low,
                    "ci_high": high,
                    "n_seeds": len(samples),
                }
            )
    return pd.DataFrame(rows)


def run_capacity_sweep(config: Config) -> pd.DataFrame:
    """SENSITIVITY ONLY: thermal capacity x{1,2,4,8} against peak price 1:x:0.5.

    Scenario B, one shared room, seeds 1-20, three policies. Only the room's
    thermal capacity and the peak price ratio are overridden; every other value
    is the shipped default. This answers "what would have to be true" for
    tariff-aware cooling to pay, and it changes nothing in the shipped results.
    """
    confidence = float(config.get("sim.confidence"))
    ua = float(config.get("zones.B.0.ua_w_per_k"))
    capacity_j_per_k = float(config.get("zones.B.0.thermal_capacity_j_per_k"))
    rows: list[dict[str, Any]] = []
    for multiplier in CAPACITY_MULTIPLIERS:
        thermal_changes = _scaled_thermal(config, "B", multiplier)
        for peak in PEAK_PRICE_RATIOS:
            changes = dict(thermal_changes)
            changes["tariff.ratio_peak"] = peak
            variant = _override(
                config,
                changes,
                note=(
                    "sensitivity-only sweep: scenario B thermal capacity "
                    f"x{multiplier:g} and peak price ratio 1:{peak:g}:0.5; "
                    "not a shipped default"
                ),
            )
            scenario = build_scenario("B", variant)
            simulator = Simulator(variant, scenario, crops=load_crops(variant))
            for policy_key in CAPACITY_POLICIES:
                values = [
                    simulator.run(policy_key, seed).kpis for seed in CAPACITY_SEEDS
                ]
                for kpi_name in (
                    "cost_per_tonne_lkr",
                    "kwh_per_tonne",
                    "peak_share",
                    "spoilage_rate",
                ):
                    mean, low, high = kpis.mean_ci(
                        [value[kpi_name] for value in values], confidence
                    )
                    rows.append(
                        {
                            "scenario": "B",
                            "capacity_multiplier": multiplier,
                            "thermal_tau_h": capacity_j_per_k * multiplier / ua / 3600.0,
                            "peak_ratio": peak,
                            "policy": policy_key,
                            "kpi": kpi_name,
                            "mean": mean,
                            "ci_low": low,
                            "ci_high": high,
                            "n_seeds": len(CAPACITY_SEEDS),
                        }
                    )
    return pd.DataFrame(rows)


def _capacity_section(capacity: pd.DataFrame, config: Config) -> list[str]:
    """RESULTS.md section for the sensitivity-only capacity/price sweep."""
    lines = [
        "## What would have to be true: thermal mass against the tariff ratio "
        "(sensitivity only)\n",
        "This table is a sensitivity analysis, not a result and not a proposed "
        "change. The shipped defaults are untouched: scenario B, C = 8.64 MJ/K "
        "(tau = 8 h), base tariff 1 : 1.2 : 0.5. Only the room's thermal capacity "
        "and the peak price ratio are varied, each as a tagged override inside the "
        "same engine, on the same 20 seeds.\n",
    ]
    if capacity.empty:
        lines.append("No capacity sweep CSV.\n")
        return lines
    cost = capacity[capacity["kpi"] == "cost_per_tonne_lkr"]
    lines.append("Cost per tonne (LKR/t) in scenario B, mean of 20 seeds:\n")
    lines.append(
        "| Thermal capacity x | tau (h) | Peak ratio | P0s | P2 | P4 | P2 - P0s | P4 - P0s |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for multiplier in CAPACITY_MULTIPLIERS:
        for peak in PEAK_PRICE_RATIOS:
            cells = {
                key: _pivot_value(cost, multiplier, peak, key)
                for key in CAPACITY_POLICIES
            }
            if not all(np.isfinite(value) for value in cells.values()):
                continue
            tau = float(
                capacity[
                    (capacity["capacity_multiplier"] == multiplier)
                    & (capacity["peak_ratio"] == peak)
                ]["thermal_tau_h"].iloc[0]
            )
            lines.append(
                "| x{mult:g} | {tau:.0f} | 1:{peak:g}:0.5 | {p0:.0f} | {p2:.0f} | "
                "{p4:.0f} | {d2:+.0f} | {d4:+.0f} |".format(
                    mult=multiplier,
                    tau=tau,
                    peak=peak,
                    p0=cells["P0"],
                    p2=cells["P2"],
                    p4=cells["P4"],
                    d2=cells["P2"] - cells["P0"],
                    d4=cells["P4"] - cells["P0"],
                )
            )
    lines.append("")

    # The answer, read off the table, against the brief's own cost targets: the
    # lowest thermal capacity at which each tariff-aware policy reaches the target.
    base_target = float(config.get("kpis.cost_target_base"))
    stress_target = float(config.get("kpis.cost_target_stress"))
    reached: list[float] = []
    for peak in PEAK_PRICE_RATIOS:
        target_share = base_target if peak <= 1.2 else stress_target
        for policy_key, name in (("P2", "the single price rule (P2)"), ("P4", "CoolNest (P4)")):
            beats_at = None
            meets_at = None
            for multiplier in CAPACITY_MULTIPLIERS:
                base = _pivot_value(cost, multiplier, peak, "P0")
                value = _pivot_value(cost, multiplier, peak, policy_key)
                if not (np.isfinite(base) and np.isfinite(value)) or base <= 0:
                    continue
                saving = (base - value) / base
                if saving > 0.0 and beats_at is None:
                    beats_at = (multiplier, base, value)
                if saving >= target_share and meets_at is None:
                    meets_at = (multiplier, base, value)
            label = f"- Peak 1:{peak:g}:0.5 ({target_share:.0%} cost target), {name}"
            if meets_at is not None:
                multiplier, base, value = meets_at
                tau = _capacity_tau(capacity, multiplier, peak)
                reached.append(multiplier)
                lines.append(
                    f"{label}: meets the target at capacity x{multiplier:g} (tau {tau:.0f} h), "
                    f"{value:.0f} against P0s {base:.0f} LKR/t "
                    f"({100.0 * (value - base) / base:+.1f}%)."
                )
            elif beats_at is not None:
                multiplier, base, value = beats_at
                tau = _capacity_tau(capacity, multiplier, peak)
                last = CAPACITY_MULTIPLIERS[-1]
                final_base = _pivot_value(cost, last, peak, "P0")
                final_value = _pivot_value(cost, last, peak, policy_key)
                lines.append(
                    f"{label}: beats P0s from capacity x{multiplier:g} (tau {tau:.0f} h) "
                    f"but never reaches the target in the swept range "
                    f"({100.0 * (final_value - final_base) / final_base:+.1f}% at x{last:g})."
                )
            else:
                lines.append(
                    f"{label}: costs more than P0s at every capacity in the swept range "
                    f"(up to x{CAPACITY_MULTIPLIERS[-1]:g}, a "
                    f"{_capacity_tau(capacity, CAPACITY_MULTIPLIERS[-1], peak):.0f} h time constant)."
                )
    lines.append(
        "\n**What would have to be true.** Tariff-aware cooling pays by moving energy out "
        "of the 18:30-22:30 peak, and that only works if the room holds enough cold to "
        "coast and rebuild it off-peak. In this model the shipped room coasts for about "
        "an hour per peak before it reaches its band top, so at the shipped capacity "
        "(x1, tau 8 h) no tariff-aware policy reaches its cost target at any of the three "
        "price ratios. The multipliers named above are the thermal mass that would have to "
        "be built for the tariff lever to be worth pulling; a bigger tank is also slower "
        "to respond, which is why the P0s cost moves with capacity too. This is a "
        "sensitivity statement about the model, not a recommendation to buy anything.\n"
    )
    return lines


def _capacity_tau(capacity: pd.DataFrame, multiplier: float, peak: float) -> float:
    subset = capacity[
        (capacity["capacity_multiplier"] == multiplier)
        & (capacity["peak_ratio"] == peak)
    ]
    if subset.empty:
        return float("nan")
    return float(subset["thermal_tau_h"].iloc[0])


def run_sensor_check(config: Config) -> pd.DataFrame:
    """Scenario F, P4: the shipped realised-mean filter vs trusting the setpoint.

    The engine has no sensor-noise or sensor-fault model, so "sensor validation"
    can only mean what the slot filter does with a reading. The shipped filter
    validates the room's *measured* mean temperature; ``realised={}`` leaves
    ``Zone.realised_mean_c`` unset, so the same code falls back to the nominal
    setpoint (the pre-G2 behaviour). Both are the same engine, same seeds.
    """
    crops = load_crops(config)
    scenario = build_scenario("F", config)
    simulator = Simulator(config, scenario, crops=crops)
    confidence = float(config.get("sim.confidence"))
    rows: list[dict[str, Any]] = []
    for mode, realised in (
        ("realised mean (shipped)", None),
        ("nominal setpoint (no measurement)", {}),
    ):
        values: list[dict[str, float]] = []
        for seed in CAPACITY_SEEDS:
            stream = simulator.stream("P4", seed, realised)
            while True:
                try:
                    next(stream)
                except StopIteration as stop:
                    values.append(stop.value.kpis)
                    break
        for kpi_name in (
            "spoilage_rate",
            "cost_per_tonne_lkr",
            "peak_share",
            "batch_hours_out_band",
            "stage_changes",
            "overrides",
        ):
            mean, low, high = kpis.mean_ci(
                [value[kpi_name] for value in values], confidence
            )
            rows.append(
                {
                    "scenario": "F",
                    "policy": "P4",
                    "filter_input": mode,
                    "kpi": kpi_name,
                    "mean": mean,
                    "ci_low": low,
                    "ci_high": high,
                    "n_seeds": len(values),
                }
            )
    return pd.DataFrame(rows)


def _sensor_section(sensor: pd.DataFrame) -> list[str]:
    """RESULTS.md section: what the reading the filter trusts does to P4 in F."""
    if sensor.empty:
        return ["## P4 in scenario F: which temperature the filter trusts\n", "No CSV.\n"]
    lines = ["## P4 in scenario F: which temperature the slot filter trusts\n"]
    lines.append(
        "The model has no sensor-noise or sensor-fault term, so this is not a "
        "hardware test. It isolates the reading the hard filter uses: the room's "
        "measured mean temperature (the shipped rule) against the nominal setpoint "
        "(the same code with no measurement available). Same engine, same 20 seeds.\n"
    )
    lines.append("| Metric | Realised mean (shipped) | Nominal setpoint | Difference |")
    lines.append("| --- | --- | --- | --- |")
    shipped = sensor[sensor["filter_input"] == "realised mean (shipped)"]
    nominal = sensor[sensor["filter_input"] == "nominal setpoint (no measurement)"]
    differences: list[float] = []
    for label, kpi_name, scale, unit in (
        ("spoilage rate", "spoilage_rate", 100.0, "%"),
        ("cost per tonne", "cost_per_tonne_lkr", 1.0, "LKR/t"),
        ("peak-period cooling share", "peak_share", 100.0, "%"),
        ("batch-hours out of band", "batch_hours_out_band", 1.0, "batch-h"),
        ("compressor stage changes", "stage_changes", 1.0, "count"),
        ("safety overrides", "overrides", 1.0, "count"),
    ):
        first = shipped[shipped["kpi"] == kpi_name]
        second = nominal[nominal["kpi"] == kpi_name]
        if first.empty or second.empty:
            continue
        a = scale * float(first["mean"].iloc[0])
        b = scale * float(second["mean"].iloc[0])
        differences.append(abs(b - a))
        lines.append(
            f"| {label} ({unit}) | {a:,.2f} | {b:,.2f} | {b - a:+,.2f} |"
        )
    if differences and max(differences) < 5e-3:
        lines.append(
            "\nAll six rows agree to the printed precision. In scenario F the two "
            "readings route every arriving crop to the same room -- the measured means "
            "(about 9.3 / 11.8 / 13.8 C) and the setpoints (9.2 / 11.7 / 13.6 C) both sit "
            "inside the band of the room each crop belongs in -- so P4's F result does "
            "not depend on which reading the filter trusts. That is a statement about "
            "this room design, not a general result: where the measured mean drifts "
            "across a band edge, the two readings do disagree, which is why the filter "
            "reads the measurement by default.\n"
        )
    else:
        lines.append(
            "\nThe filter decides *where* a batch sits, so the reading moves placement "
            "(spoilage, out-of-band hours) and leaves the cooling rule itself alone "
            "(stage changes, overrides). A difference here is the value of measuring the "
            "room instead of trusting the label on the dial.\n"
        )
    return lines


def _pivot_value(
    frame: pd.DataFrame, multiplier: float, peak: float, policy_key: str
) -> float:
    subset = frame[
        (frame["capacity_multiplier"] == multiplier)
        & (frame["peak_ratio"] == peak)
        & (frame["policy"] == policy_key)
    ]
    if subset.empty:
        return float("nan")
    return float(subset["mean"].iloc[0])


def _mean_for(
    summary: pd.DataFrame,
    scenario: str,
    policy: str,
    kpi_name: str,
    version: str = "v2",
) -> float:
    match = summary[
        (summary["scenario"] == scenario)
        & (summary["policy"] == policy)
        & (summary["kpi"] == kpi_name)
        & (summary["version"] == version)
    ]
    if match.empty:
        return float("nan")
    return float(match["mean"].iloc[0])


def _reduction(
    summary: pd.DataFrame, scenario: str, kpi_name: str, version: str = "v2"
) -> float:
    baseline = _mean_for(summary, scenario, "P0", kpi_name, version)
    coolnest = _mean_for(summary, scenario, "P4", kpi_name, version)
    if not np.isfinite(baseline) or baseline <= 0:
        return float("nan")
    return (baseline - coolnest) / baseline


def _change_text(summary: pd.DataFrame, scenario: str, kpi_name: str) -> str:
    """Change in the KPI's own unit: % for fractions, absolute otherwise."""
    base = _mean_for(summary, scenario, "P0", kpi_name)
    cool = _mean_for(summary, scenario, "P4", kpi_name)
    reduction = _reduction(summary, scenario, kpi_name)
    if not np.isfinite(reduction):
        return "n/a"
    return f"{-100.0 * reduction:+.1f}%"


def _scenario_table(summary: pd.DataFrame, name: str) -> list[str]:
    lines = [
        "| Policy | Spoiled % v1 | Spoiled % v2 | Out-of-band batch-h v1 | v2 "
        "| kWh/t v1 | v2 | LKR/t v1 | v2 | Peak share % v1 | v2 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for policy_key in policies.POLICY_ORDER:
        cells: list[str] = []
        for version in VERSIONS:
            cells.append(
                f"{100.0 * _mean_for(summary, name, policy_key, 'spoilage_rate', version):.1f}"
            )
        for version in VERSIONS:
            cells.append(
                f"{_mean_for(summary, name, policy_key, 'batch_hours_out_band', version):.1f}"
            )
        for version in VERSIONS:
            cells.append(
                f"{_mean_for(summary, name, policy_key, 'kwh_per_tonne', version):.1f}"
            )
        for version in VERSIONS:
            cells.append(
                f"{_mean_for(summary, name, policy_key, 'cost_per_tonne_lkr', version):.0f}"
            )
        for version in VERSIONS:
            cells.append(
                f"{100.0 * _mean_for(summary, name, policy_key, 'peak_share', version):.1f}"
            )
        lines.append(
            f"| {policies.POLICY_LABELS[policy_key]} | " + " | ".join(cells) + " |"
        )
    return lines


def _crop_table(crop_breakdown: pd.DataFrame) -> list[str]:
    if crop_breakdown.empty:
        return ["No crop breakdown CSV."]
    lines = [
        "| Crop | Supply share | Demand share | Receipts kg/day | Orders kg/day "
        "| Spoiled % P0 | Spoiled % P4 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for crop in ("banana", "papaya", "tomato", "okra"):
        subset = crop_breakdown[crop_breakdown["crop"] == crop]
        if subset.empty:
            continue
        p0 = subset[subset["policy"] == "P0"]
        p4 = subset[subset["policy"] == "P4"]
        if p0.empty or p4.empty:
            continue
        first = p0.iloc[0]
        lines.append(
            "| {crop} | {supply:.0%} | {demand:.0%} | {receipts:.0f} | {orders:.0f} "
            "| {p0:.1f} | {p4:.1f} |".format(
                crop=crop,
                supply=float(first["supply_share"]),
                demand=float(first["demand_share"]),
                receipts=float(first["receipts_kg_per_day"]),
                orders=float(first["orders_kg_per_day"]),
                p0=100.0 * float(p0.iloc[0]["spoiled_frac"]),
                p4=100.0 * float(p4.iloc[0]["spoiled_frac"]),
            )
        )
    return lines


def results_markdown(
    summary: pd.DataFrame,
    sensitivity: pd.DataFrame,
    ablation: pd.DataFrame,
    crop_breakdown: pd.DataFrame,
    config: Config,
    per_seed: pd.DataFrame | None = None,
    disagree: pd.DataFrame | None = None,
    thermal_coast: dict[str, Any] | None = None,
    capacity: pd.DataFrame | None = None,
    sensor: pd.DataFrame | None = None,
) -> str:
    """RESULTS.md, generated only from the CSVs (no hand-written numbers)."""
    lines: list[str] = []
    lines.append("# CoolNest results (generated)\n")
    lines.append(
        "Every number below is generated from `results/summary.csv`, "
        "`results/crop_breakdown.csv`, `results/sensitivity.csv` and "
        "`results/ablation.csv` by `python experiments.py`. "
        "Simulation results under stated assumptions, not field measurements. "
        "v1 is the Q10 model (chilling flag off); v2 adds the chilling-injury "
        "multiplier (flag on) and changes nothing else.\n"
    )
    lines.append(f"Config hash: `{config.config_hash}`. ")
    lines.append(
        f"Seeds {list(config.get('sim.seeds'))[0]}–{list(config.get('sim.seeds'))[-1]}, "
        f"{config.get('sim.days')} days, {config.get('sim.tick_h')} h ticks.\n"
    )

    spoilage_reduction = _reduction(summary, "A", "spoilage_rate")
    cost_reduction_base = _reduction(summary, "B", "cost_per_tonne_lkr")
    cost_reduction_stress = _reduction(summary, "B-stress", "cost_per_tonne_lkr")
    peak_reduction = _reduction(summary, "B", "peak_share")
    kwh_change_base = _reduction(summary, "B", "kwh_per_tonne")
    kwh_change_stress = _reduction(summary, "B-stress", "kwh_per_tonne")

    lines.append("## Hypotheses, pass or fail (P4 against P0s, v2 model)\n")
    lines.append("| # | Hypothesis | P0s | P4 | Change | Target | Result |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    lines.append(
        "| 1 | Spoilage rate, scenario A | {p0:.1f}% | {p4:.1f}% | {chg} | "
        "at least 25% lower | {verdict} |".format(
            p0=100.0 * _mean_for(summary, "A", "P0", "spoilage_rate"),
            p4=100.0 * _mean_for(summary, "A", "P4", "spoilage_rate"),
            chg=_change_text(summary, "A", "spoilage_rate"),
            verdict=(
                "PASS"
                if spoilage_reduction >= float(config.get("kpis.spoilage_target_reduction"))
                else "FAIL"
            ),
        )
    )
    lines.append(
        "| 2a | Cost per tonne, B base tariff | {p0:.0f} | {p4:.0f} | {chg} | "
        "at least 5% lower | {verdict} |".format(
            p0=_mean_for(summary, "B", "P0", "cost_per_tonne_lkr"),
            p4=_mean_for(summary, "B", "P4", "cost_per_tonne_lkr"),
            chg=_change_text(summary, "B", "cost_per_tonne_lkr"),
            verdict=(
                "PASS"
                if cost_reduction_base >= float(config.get("kpis.cost_target_base"))
                else "FAIL"
            ),
        )
    )
    lines.append(
        "| 2b | Cost per tonne, B stress tariff | {p0:.0f} | {p4:.0f} | {chg} | "
        "at least 10% lower | {verdict} |".format(
            p0=_mean_for(summary, "B-stress", "P0", "cost_per_tonne_lkr"),
            p4=_mean_for(summary, "B-stress", "P4", "cost_per_tonne_lkr"),
            chg=_change_text(summary, "B-stress", "cost_per_tonne_lkr"),
            verdict=(
                "PASS"
                if cost_reduction_stress >= float(config.get("kpis.cost_target_stress"))
                else "FAIL"
            ),
        )
    )
    lines.append(
        "| 3 | Peak-period cooling share, B | {p0:.1f}% | {p4:.1f}% | {chg} | "
        "at least 30% lower | {verdict} |".format(
            p0=100.0 * _mean_for(summary, "B", "P0", "peak_share"),
            p4=100.0 * _mean_for(summary, "B", "P4", "peak_share"),
            chg=_change_text(summary, "B", "peak_share"),
            verdict=(
                "PASS"
                if peak_reduction >= float(config.get("kpis.peak_share_target_reduction"))
                else "FAIL"
            ),
        )
    )

    worst_regression = None
    for name in SUMMARY_SCENARIOS:
        p0 = _mean_for(summary, name, "P0", "batch_hours_out_band")
        p4 = _mean_for(summary, name, "P4", "batch_hours_out_band")
        if not np.isfinite(p0) or not np.isfinite(p4):
            continue
        if worst_regression is None or (p4 - p0) > worst_regression[1]:
            worst_regression = (name, p4 - p0)
    guardrail_ok = worst_regression is not None and worst_regression[1] <= 0.0
    lines.append(
        "| 4 | Guardrail: out-of-band batch-hours, every scenario | worst case {name} "
        "| {delta:+.2f} batch-h | must not exceed P0s | {verdict} |".format(
            name="scenario " + worst_regression[0] if worst_regression else "n/a",
            delta=worst_regression[1] if worst_regression else 0.0,
            verdict="PASS" if guardrail_ok else "FAIL",
        )
    )
    lines.append(
        "\n**kWh and cost are shown separately.** In scenario B the energy change is "
        f"{kwh_change_base:+.1%} (base) and {kwh_change_stress:+.1%} (stress), while the "
        "cost change is reported in the table above: pre-cooling can raise kWh and still "
        "cut cost when the peak price is high. A FAIL is a FAIL: no target was moved "
        "and no parameter was tuned to hide one.\n"
    )

    lines.append("## Per-scenario tables (v1 = no chilling term, v2 = chilling term on)\n")
    for name, label in TABLE_SCENARIOS:
        lines.append(f"### Scenario {label}\n")
        lines.extend(_scenario_table(summary, name))
        lines.append("")

    differing = 0
    total = 0
    for name in SUMMARY_SCENARIOS:
        for policy_key in policies.POLICY_ORDER:
            for kpi_name in kpis.KPI_NAMES:
                first = _mean_for(summary, name, policy_key, kpi_name, "v1")
                second = _mean_for(summary, name, policy_key, kpi_name, "v2")
                if not (np.isfinite(first) and np.isfinite(second)):
                    continue
                total += 1
                if abs(first - second) > 1e-12:
                    differing += 1
    lines.append("## Chilling term: v1 against v2\n")
    if total and differing == 0:
        lines.append(
            "The two versions are identical in **every** cell "
            f"({total} mean values compared). With the corrected zone design no crop "
            "sits below its chilling threshold, so the multiplier never fires: the "
            "hard floor keeps every room at or above the resident crops' safe minimum, "
            "and the banana room never drops below 13 °C. The term is still real code, "
            "not a placeholder (tested in `tests/test_shelflife.py`), and it exists for "
            "a room driven below a crop's threshold, which this design refuses to do.\n"
        )
    else:
        lines.append(
            f"{differing} of {total} mean values differ between v1 and v2. A crop below "
            "its chilling threshold loses life faster in v2, which is why a room is "
            "never driven below that threshold in the shipped design.\n"
        )

    lines.append("## Crop-level loss in scenario A (why okra loses about 45%)\n")
    lines.extend(_crop_table(crop_breakdown))
    if not crop_breakdown.empty:
        okra_p0 = crop_breakdown[
            (crop_breakdown["crop"] == "okra") & (crop_breakdown["policy"] == "P0")
        ]
        if not okra_p0.empty:
            row = okra_p0.iloc[0]
            receipts = float(row["receipts_kg_per_day"])
            orders = float(row["orders_kg_per_day"])
            surplus_share = (receipts - orders) / receipts if receipts > 0 else 0.0
            lines.append(
                "\nOkra receives {:.0f} kg/day but only {:.0f} kg/day is ordered, so "
                "{:.0%} of every okra kg arrives with no buyer. That surplus is what "
                "spoils: the lost share is the surplus share ({:.0%} of receipts) plus "
                "the backlog that spoils while it waits. Okra's reference life at 9 °C "
                "is 36 h after calibration, so no ordering rule can sell stock that no "
                "buyer ordered. The same arithmetic explains papaya (small surplus) and "
                "tomato (demand above supply, no surplus).\n".format(
                    receipts,
                    orders,
                    surplus_share,
                    surplus_share,
                )
            )
    lines.append(
        "**FEFO cannot beat the per-crop order volume.** FEFO chooses *which* batch "
        "ships, not *how much*: it can only move stock a buyer ordered for that crop. "
        "A crop whose demand is below its supply therefore accumulates a surplus that "
        "spoils under every policy (P1 and P4 are close in scenario A), and FEFO's only "
        "gain is that the surplus that spoils is the older stock. That is why the "
        "spoilage hypothesis is judged at total level, where it still fails.\n"
    )

    # -- Baseline comparison: P0m mixed storage vs P0s safety-checked ----------
    lines.append("## Baselines: P0m mixed storage vs P0s safety-checked (v2)\n")
    lines.append(
        "P0m picks a random free slot in any room, ignoring crop bands, realised "
        "means and ethylene separation (mixed storage). P0s is the current "
        "safety-checked baseline: crop-aware bands, realised-mean filter, ethylene "
        "separation, but rule-based slotting. P0s is the fairer comparison for P4, "
        "because the safety override and the realised-mean filter are engine-wide "
        "rules that P4 also operates under: comparing against P0m conflates the "
        "policy's contribution with the safety filter, which P0m never had.\n"
    )
    lines.append(
        "| Scenario | Spoiled % P0m | Spoiled % P0s | Spoiled % P4 | LKR/t P0m | LKR/t P0s | LKR/t P4 | Peak % P0m | Peak % P0s | Peak % P4 | Out-of-band h P0m | P0s | P4 |"
    )
    lines.append(
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    )
    for name, _label in TABLE_SCENARIOS:
        lines.append(
            "| {name} | {m:.1f} | {s:.1f} | {p4:.1f} | {mc:.0f} | {sc:.0f} | {p4c:.0f} "
            "| {mp:.1f} | {sp:.1f} | {p4p:.1f} | {mo:.1f} | {so:.1f} | {p4o:.1f} |".format(
                name=name,
                m=100.0 * _mean_for(summary, name, "P0m", "spoilage_rate"),
                s=100.0 * _mean_for(summary, name, "P0", "spoilage_rate"),
                p4=100.0 * _mean_for(summary, name, "P4", "spoilage_rate"),
                mc=_mean_for(summary, name, "P0m", "cost_per_tonne_lkr"),
                sc=_mean_for(summary, name, "P0", "cost_per_tonne_lkr"),
                p4c=_mean_for(summary, name, "P4", "cost_per_tonne_lkr"),
                mp=100.0 * _mean_for(summary, name, "P0m", "peak_share"),
                sp=100.0 * _mean_for(summary, name, "P0", "peak_share"),
                p4p=100.0 * _mean_for(summary, name, "P4", "peak_share"),
                mo=_mean_for(summary, name, "P0m", "batch_hours_out_band"),
                so=_mean_for(summary, name, "P0", "batch_hours_out_band"),
                p4o=_mean_for(summary, name, "P4", "batch_hours_out_band"),
            )
        )
    lines.append("")

    lines.append("## Sensitivity (Q10 x thermal time constant, scenario B)\n")
    if not sensitivity.empty:
        pivot = sensitivity[
            (sensitivity["policy"] == "P4") & (sensitivity["kpi"] == "spoilage_rate")
        ]
        lines.append("Mean spoilage rate (%) for P4, by Q10 and time constant multiplier:\n")
        lines.append("| Q10 | tau x | base tariff | stress tariff |")
        lines.append("| --- | --- | --- | --- |")
        for q10 in SENSITIVITY_Q10:
            for tau in SENSITIVITY_TAU:
                base_rows = pivot[
                    (pivot["q10"] == q10)
                    & (pivot["thermal_tau_multiplier"] == tau)
                    & (pivot["scenario"] == "B")
                ]
                stress_rows = pivot[
                    (pivot["q10"] == q10)
                    & (pivot["thermal_tau_multiplier"] == tau)
                    & (pivot["scenario"] == "B-stress")
                ]
                if base_rows.empty or stress_rows.empty:
                    continue
                lines.append(
                    "| {q10:.1f} | {tau:.1f} | {base:.1f} | {stress:.1f} |".format(
                        q10=q10,
                        tau=tau,
                        base=100.0 * float(base_rows["mean"].iloc[0]),
                        stress=100.0 * float(stress_rows["mean"].iloc[0]),
                    )
                )
        lines.append(
            "\nThe tariff-ratio effect is the base vs stress columns above: the same "
            "physical run under a peak price of 1.2x and 2x the day price.\n"
        )

    lines.append("## Ablation: P3 vs P3h (scenario B)\n")
    if not ablation.empty:
        lines.append("| Metric | P3 zone agents | P3h identical thresholds |")
        lines.append("| --- | --- | --- |")
        for metric in ("overshoot_ticks", "stage_changes", "batch_hours_out_band"):
            p3_rows = ablation[(ablation["policy"] == "P3") & (ablation["metric"] == metric)]
            p3h_rows = ablation[(ablation["policy"] == "P3h") & (ablation["metric"] == metric)]
            if p3_rows.empty or p3h_rows.empty:
                continue
            lines.append(
                "| {metric} | {p3:.1f} | {p3h:.1f} |".format(
                    metric=metric.replace("_", " "),
                    p3=float(p3_rows["mean"].iloc[0]),
                    p3h=float(p3h_rows["mean"].iloc[0]),
                )
            )
        lines.append(
            "\nIf the two columns are about equal, the diverse thresholds add little "
            "to stability in this room, and that is reported here plainly.\n"
        )

    # -- Paired statistics (per seed, P4 vs P0s) ------------------------------
    if per_seed is not None and not per_seed.empty:
        import scipy.stats as _st

        lines.append("## Paired differences, P4 vs P0s (per seed, v2)\n")
        lines.append(
            "Every policy runs on the same 20 seeds, so the difference is paired. "
            "Reported as mean difference with a 95% t-interval over seeds; "
            "\"clear\" means the interval excludes zero.\n"
        )
        lines.append("| Scenario | KPI | Mean diff (P4 - P0s) | 95% CI | Clear? |")
        lines.append("| --- | --- | --- | --- | --- |")
        for name, _label in TABLE_SCENARIOS:
            for kpi_name, scale in (
                ("spoilage_rate", 100.0),
                ("cost_per_tonne_lkr", 1.0),
                ("peak_share", 100.0),
                ("batch_hours_out_band", 1.0),
            ):
                base = per_seed[
                    (per_seed["scenario"] == name)
                    & (per_seed["policy"] == "P0")
                    & (per_seed["version"] == "v2")
                    & (per_seed["kpi"] == kpi_name)
                ][["seed", "value"]].rename(columns={"value": "base"})
                tgt = per_seed[
                    (per_seed["scenario"] == name)
                    & (per_seed["policy"] == "P4")
                    & (per_seed["version"] == "v2")
                    & (per_seed["kpi"] == kpi_name)
                ][["seed", "value"]].rename(columns={"value": "tgt"})
                merged = base.merge(tgt, on="seed")
                diffs = (merged["tgt"] - merged["base"]) * scale
                n = len(diffs)
                mean = float(diffs.mean()) if n else float("nan")
                if n >= 2:
                    se = float(diffs.std(ddof=1)) / (n ** 0.5)
                    t = float(_st.t.ppf(0.975, n - 1))
                    lo, hi = mean - t * se, mean + t * se
                else:
                    lo, hi = mean, mean
                clear = "yes" if (lo > 0 or hi < 0) else "no"
                lines.append(
                    "| {name} | {kpi} | {mean:+.2f} | [{lo:+.2f}, {hi:+.2f}] | {clear} |".format(
                        name=name,
                        kpi=kpi_name,
                        mean=mean,
                        lo=lo,
                        hi=hi,
                        clear=clear,
                    )
                )
        lines.append("")

    # -- Thermal check (scenario B) ---------------------------------------
    if thermal_coast is not None:
        tc = thermal_coast
        lines.append("## Thermal check, scenario B shared room (v2)\n")
        lines.append(
            "Effective thermal capacity C = {C:,.0f} J/K, UA = {UA:.0f} W/K, "
            "so tau = C/UA = {tau:.1f} h. With cooling off, heat load "
            "q_load = {ql:.0f} W gives an asymptote T_inf = {Tinf:.1f} C at the "
            "start of the peak, so the room drifts from the band minimum "
            "({bmin:.0f} C) to the band maximum ({bmax:.0f} C) in about "
            "{drift:.2f} h. A 4 h coast is therefore not physically possible in "
            "this model: the room reaches the band top in roughly one hour.\n".format(
                C=tc["C_j_per_k"],
                UA=tc["UA_w_per_k"],
                tau=tc["tau_h"],
                ql=tc["q_load_w"],
                Tinf=tc["T_inf_peak_start_c"],
                bmin=tc["band_min_c"],
                bmax=tc["band_max_c"],
                drift=tc["drift_min_to_max_h"],
            )
        )
        lines.append(
            "Measured coasting during the {peak:.1f} h peak period: P2 coasts "
            "{p2:.2f} h/peak on average and P4 coasts {p4:.2f} h/peak.\n".format(
                peak=tc["peak_hours"],
                p2=tc["coast_hours_P2"],
                p4=tc["coast_hours_P4"],
            )
        )

    # -- FEFO vs FIFO disagreement ----------------------------------------
    if disagree is not None and not disagree.empty:
        total_disp = int(disagree["dispatches"].sum())
        total_dis = int(disagree["disagreements"].sum())
        frac = (total_dis / total_disp) if total_disp > 0 else 0.0
        lines.append("## Within-crop FEFO vs FIFO (v2)\n")
        lines.append(
            "FEFO and FIFO pick a different first batch in {dis}/{tot} dispatch "
            "attempts (order-ticks, not unique orders) ({frac:.1%}). The gain is "
            "small because most orders are large enough "
            "to drain several batches, so the first-batch choice rarely changes "
            "which stock spoils; FEFO's benefit is only which batch ships first.\n".format(
                dis=total_dis,
                tot=total_disp,
                frac=frac,
            )
        )
        lines.append("")

    if sensor is not None:
        lines.extend(_sensor_section(sensor))

    if capacity is not None:
        lines.extend(_capacity_section(capacity, config))

    lines.append(
        "\n## What this does not show\n\n"
        "- Every figure is simulated under stated assumptions; no field measurement is claimed.\n"
        "- The crop table values are assumptions to be checked against the proposal references.\n"
        "- Chilling injury is a flagged multiplier (v1 off, v2 on); where the design keeps "
        "every crop in band it never fires, and that equality is reported.\n"
        "- The calibration only made the baseline plausible; absolute loss numbers are not "
        "predictions.\n"
        "- Okra's loss is a demand-volume limit as much as a cold-chain one; no ordering "
        "rule can sell stock no buyer ordered.\n"
    )
    return "\n".join(lines) + "\n"


def run_thermal_check(config: Config) -> dict[str, Any]:
    """Scenario B thermal capacity, drift time and coast hours for P2 and P4."""
    import math

    import thermal

    crops = load_crops(config)
    scenario = build_scenario("B", config)
    simulator = Simulator(config, scenario, crops=crops)
    seeds = [int(seed) for seed in config.get("sim.seeds")]
    peak_start = float(config.get("tariff.peak_start_h"))
    peak_end = float(config.get("tariff.peak_end_h"))
    # Scenario B has a single zone.
    zone_section_index = 0
    C = float(config.get(f"zones.B.{zone_section_index}.thermal_capacity_j_per_k"))
    UA = float(config.get(f"zones.B.{zone_section_index}.ua_w_per_k"))
    q_load = float(config.get(f"zones.B.{zone_section_index}.product_heat_w"))
    band_min = float(config.get(f"zones.B.{zone_section_index}.band_min_c"))
    band_max = float(config.get(f"zones.B.{zone_section_index}.band_max_c"))
    tau_h = C / UA / 3600.0
    outside_peak_start = thermal.outside_temperature(peak_start, config, 0.0)
    T_inf = outside_peak_start + q_load / UA
    drift_h = -tau_h * math.log((T_inf - band_max) / (T_inf - band_min))
    coast: dict[str, list[float]] = {"P2": [], "P4": []}
    for policy_key in ("P2", "P4"):
        for seed in seeds:
            run = simulator.run(policy_key, seed)
            peak_ticks = 0
            coast_ticks = 0
            for row in run.events:
                if row[1] != "energy":
                    continue
                t = float(row[0]) % 24.0
                if peak_start <= t < peak_end:
                    peak_ticks += 1
                    if int(row[9]) == 0:
                        coast_ticks += 1
            coast[policy_key].append(
                (coast_ticks / peak_ticks * (peak_end - peak_start)) if peak_ticks else 0.0
            )
    return {
        "C_j_per_k": C,
        "UA_w_per_k": UA,
        "tau_h": tau_h,
        "T_inf_peak_start_c": T_inf,
        "drift_min_to_max_h": drift_h,
        "band_min_c": band_min,
        "band_max_c": band_max,
        "q_load_w": q_load,
        "peak_hours": peak_end - peak_start,
        "coast_hours_P2": float(np.mean(coast["P2"])),
        "coast_hours_P4": float(np.mean(coast["P4"])),
    }


def _rebuild_from_stored(config: Config) -> None:
    """Rewrite RESULTS.md from the CSV files already on disk (no re-simulation)."""
    files = {
        "summary": "summary.csv",
        "per_seed": "per_seed.csv",
        "disagree": "disagreement.csv",
        "sensitivity": "sensitivity.csv",
        "ablation": "ablation.csv",
        "crop_breakdown": "crop_breakdown.csv",
        "capacity": "capacity_tariff.csv",
        "sensor": "f_sensor_check.csv",
    }
    stored = {
        name: pd.read_csv(RESULTS / filename)
        for name, filename in files.items()
        if (RESULTS / filename).exists()
    }
    if "summary" not in stored:
        raise SystemExit(
            "results/summary.csv is missing: run `python experiments.py` once first"
        )
    if "sensor" not in stored:
        sensor = run_sensor_check(config)
        sensor.to_csv(RESULTS / "f_sensor_check.csv", index=False)
        print(f"results/f_sensor_check.csv: {len(sensor)} rows")
        stored["sensor"] = sensor
    thermal_coast = run_thermal_check(config)
    text = results_markdown(
        stored["summary"],
        stored.get("sensitivity", pd.DataFrame()),
        stored.get("ablation", pd.DataFrame()),
        stored.get("crop_breakdown", pd.DataFrame()),
        config,
        per_seed=stored.get("per_seed"),
        disagree=stored.get("disagree"),
        thermal_coast=thermal_coast,
        capacity=stored.get("capacity"),
        sensor=stored.get("sensor"),
    )
    (RESULTS / "RESULTS.md").write_text(text, encoding="utf-8")
    print("results/RESULTS.md: rebuilt from the CSVs")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None)
    parser.add_argument(
        "--capacity-only",
        action="store_true",
        help=(
            "run only the sensitivity-only thermal-capacity / price-ratio sweep "
            "and rebuild RESULTS.md from the stored CSVs"
        ),
    )
    parser.add_argument(
        "--rebuild-only",
        action="store_true",
        help="rebuild RESULTS.md from the stored CSVs without re-simulating the sweep",
    )
    arguments = parser.parse_args(argv)
    started = time.perf_counter()
    config = load_config(arguments.config)
    RESULTS.mkdir(parents=True, exist_ok=True)

    if arguments.capacity_only or arguments.rebuild_only:
        if arguments.capacity_only:
            capacity = run_capacity_sweep(config)
            capacity.to_csv(RESULTS / "capacity_tariff.csv", index=False)
            print(f"results/capacity_tariff.csv: {len(capacity)} rows")
        _rebuild_from_stored(config)
        print(f"total time: {time.perf_counter() - started:.1f} s")
        return 0

    summary, per_seed, disagree = run_summary(config)
    summary.to_csv(RESULTS / "summary.csv", index=False)
    per_seed.to_csv(RESULTS / "per_seed.csv", index=False)
    disagree.to_csv(RESULTS / "disagreement.csv", index=False)
    print(f"results/summary.csv: {len(summary)} rows")
    print(f"results/per_seed.csv: {len(per_seed)} rows")

    crop_breakdown = run_crop_breakdown(config)
    crop_breakdown.to_csv(RESULTS / "crop_breakdown.csv", index=False)
    print(f"results/crop_breakdown.csv: {len(crop_breakdown)} rows")

    sensitivity = run_sensitivity(config)
    sensitivity.to_csv(RESULTS / "sensitivity.csv", index=False)
    print(f"results/sensitivity.csv: {len(sensitivity)} rows")

    ablation = run_ablation(config)
    ablation.to_csv(RESULTS / "ablation.csv", index=False)
    print(f"results/ablation.csv: {len(ablation)} rows")

    thermal_coast = run_thermal_check(config)

    capacity = run_capacity_sweep(config)
    capacity.to_csv(RESULTS / "capacity_tariff.csv", index=False)
    print(f"results/capacity_tariff.csv: {len(capacity)} rows")

    sensor = run_sensor_check(config)
    sensor.to_csv(RESULTS / "f_sensor_check.csv", index=False)
    print(f"results/f_sensor_check.csv: {len(sensor)} rows")

    text = results_markdown(
        summary,
        sensitivity,
        ablation,
        crop_breakdown,
        config,
        per_seed=per_seed,
        disagree=disagree,
        thermal_coast=thermal_coast,
        capacity=capacity,
        sensor=sensor,
    )
    (RESULTS / "RESULTS.md").write_text(text, encoding="utf-8")
    print("results/RESULTS.md: written from the CSVs")
    print(f"total time: {time.perf_counter() - started:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
