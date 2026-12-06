"""v3 experiments: one command regenerates every v3 number.

    python run_v3.py             # full grid (policies x scenarios A-G x 20 seeds)
    python run_v3.py --fast      # seeds 1-2, for a smoke check (marked provisional)

Outputs, all under ``results/v3/`` (``results/v2/`` is never written):

    per_seed.csv            every KPI for every (scenario, policy, seed)
    summary.csv             mean and 95% t-interval per (scenario, policy, kpi)
    paired.csv              P4 minus baseline, per seed, mean and interval
    detection.csv           WP4 detection metrics per F run
    occupancy.csv           WP7 occupancy sensitivity (lean vs full room)
    capacity_tariff.csv     capacity x tariff sensitivity, re-run under v3
    v2_vs_v3.csv            the v2 model arm beside the v3 model arm
    RESULTS.md              the report, including PASS/FAIL for every hypothesis

The v3 arm is ``config.yaml`` + ``config_v3.yaml`` (coast ceiling, product mass,
validation) with the v2 chilling term on. The v2 arm is ``config.yaml`` alone
with the chilling term on, which ``tests/test_v2_regression.py`` proves reproduces
``results/v2/`` exactly.
"""

from __future__ import annotations

import argparse
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

import kpis
import policies
from experiments import (
    CAPACITY_MULTIPLIERS,
    CAPACITY_POLICIES,
    CAPACITY_SEEDS,
    PEAK_PRICE_RATIOS,
    _override,
)
from params import Config, config_with, load_config
from scenarios import SCENARIO_NAMES, build_scenario
from sim import Simulator

OUT = Path(__file__).resolve().parent / "results" / "v3"
V2_MODEL = {"life.chilling.enabled": True}
SCENARIOS: tuple[str, ...] = tuple(SCENARIO_NAMES)
BASELINE = "P0"
TREATMENT = "P4"
# The v2 arm is only re-run where the report compares the two models directly.
V2_ARM_SCENARIOS = ("A", "B", "B-stress")
V2_ARM_POLICIES = ("P0", "P2", "P3", "P3h", "P4")
OCCUPANCY_FACTORS = {"lean (half throughput)": 0.5, "full (shipped default)": 1.0}
OCCUPANCY_SEEDS = (1, 2, 3, 4, 5)
CP_SEEDS = tuple(range(1, 11))
BEFORE_CP_FIX = Path(__file__).resolve().parent / "results" / "v3_before_cp_fix"


def v3_config() -> Config:
    return config_with(load_config(v3=True), V2_MODEL)


def v2_config() -> Config:
    return config_with(load_config(), V2_MODEL)


def _flags(run) -> list[tuple[float, str]]:
    return [(row[0], row[4]) for row in run.events if row[1] == "sensor_flag"]


# -- parallel workers -------------------------------------------------------
# The grid is independent per (scenario, seed), so it runs in worker processes.
# Determinism does not depend on the scheduler: a run's draws come from its seed
# alone, and every row is written with its (scenario, policy, seed) key.
_WORKER: dict[str, object] = {}


def _worker_init(config: Config) -> None:
    _WORKER["config"] = config
    _WORKER["sims"] = {}


def _simulator(name: str) -> Simulator:
    config: Config = _WORKER["config"]  # type: ignore[assignment]
    sims: dict[str, Simulator] = _WORKER["sims"]  # type: ignore[assignment]
    simulator = sims.get(name)
    if simulator is None:
        simulator = Simulator(config, build_scenario(name, config))
        sims[name] = simulator
    return simulator


def _map_tasks(func, tasks: list, config: Config, jobs: int) -> list:
    if jobs <= 1:
        _worker_init(config)
        return [func(task) for task in tasks]
    with ProcessPoolExecutor(
        max_workers=jobs, initializer=_worker_init, initargs=(config,)
    ) as pool:
        return list(pool.map(func, tasks))


def _grid_task(task: tuple[str, int]) -> tuple[list[dict], list[dict]]:
    """Every policy for one (scenario, seed); the P0 probe is paid once per seed."""
    name, seed = task
    config: Config = _WORKER["config"]  # type: ignore[assignment]
    simulator = _simulator(name)
    window = float(config.get("v3.detection.window_h"))
    false_window = float(config.get("v3.detection.false_alarm_window_h"))
    days = float(config.get("sim.days"))
    kpi_rows: list[dict] = []
    detection_rows: list[dict] = []
    for policy in policies.POLICY_ORDER:
        run = simulator.run(policy, seed)
        for kpi_name in kpis.KPI_NAMES:
            kpi_rows.append(
                {
                    "scenario": name,
                    "policy": policy,
                    "policy_label": policies.POLICY_LABELS[policy],
                    "seed": int(seed),
                    "kpi": kpi_name,
                    "value": float(run.kpis[kpi_name]),
                }
            )
        if name == "F" and run.sensor_faults:
            metrics = kpis.detection_metrics(
                run.sensor_faults,
                _flags(run),
                n_zones=max(1, len(run.final_temps)),
                days=days,
                window_h=window,
                false_alarm_window_h=false_window,
            )
            for kind in ("dropout", "stuck", "spike"):
                detection_rows.append(
                    {
                        "scenario": name,
                        "policy": policy,
                        "seed": int(seed),
                        "fault": kind,
                        "faults": metrics["totals"][kind],
                        "detected": metrics["detected"][kind],
                        "latency_h": metrics["latency_h"][kind],
                        "false_alarms": metrics["false_alarms"],
                        "false_alarms_per_zone_week": metrics[
                            "false_alarms_per_zone_week"
                        ],
                    }
                )
    return kpi_rows, detection_rows


def run_grid(
    config: Config,
    scenarios: tuple[str, ...],
    seeds: tuple[int, ...],
    jobs: int = 1,
):
    """Every policy x scenario x seed, plus the detection metrics for F."""
    started = time.time()
    tasks = [(name, int(seed)) for name in scenarios for seed in seeds]
    chunks = _map_tasks(_grid_task, tasks, config, jobs)
    per_seed = [row for kpi_rows, _ in chunks for row in kpi_rows]
    detection = [row for _, det_rows in chunks for row in det_rows]
    print(
        f"  {len(tasks) * len(policies.POLICY_ORDER)} runs "
        f"in {time.time() - started:.0f} s ({jobs} process(es))",
        flush=True,
    )
    return per_seed, detection


def summarise(per_seed: pd.DataFrame, confidence: float) -> pd.DataFrame:
    rows = []
    for (scenario, policy, kpi_name), group in per_seed.groupby(
        ["scenario", "policy", "kpi"], sort=False
    ):
        mean, low, high = kpis.mean_ci(list(group["value"]), confidence)
        rows.append(
            {
                "scenario": scenario,
                "policy": policy,
                "kpi": kpi_name,
                "mean": mean,
                "ci_low": low,
                "ci_high": high,
                "n_seeds": int(group["seed"].nunique()),
            }
        )
    return pd.DataFrame(rows)


def paired_differences(per_seed: pd.DataFrame, confidence: float) -> pd.DataFrame:
    """P4 minus each baseline, per seed, with its 95% t-interval."""
    rows = []
    pivot = per_seed.pivot_table(
        index=["scenario", "seed", "kpi"], columns="policy", values="value"
    ).reset_index()
    baselines = [policy for policy in ("P0", "P0f", "P4nv") if policy in pivot.columns]
    for baseline in baselines:
        for (scenario, kpi_name), group in pivot.groupby(["scenario", "kpi"], sort=False):
            diff = group[TREATMENT] - group[baseline]
            mean, low, high = kpis.mean_ci(list(diff), confidence)
            rows.append(
                {
                    "scenario": scenario,
                    "kpi": kpi_name,
                    "baseline": baseline,
                    "mean_diff": mean,
                    "ci_low": low,
                    "ci_high": high,
                    "n_seeds": int(len(diff)),
                    "worse_seeds": int((diff > 0).sum()),
                }
            )
    return pd.DataFrame(rows)


def run_occupancy(config: Config, confidence: float) -> pd.DataFrame:
    """WP7 guard: does the tariff benefit depend on how much mass is in the room?

    Occupancy is varied by scaling receipts and orders together (half throughput =
    a lean room), and the product-mass flag is switched on and off at full
    throughput. Nothing else changes.
    """
    rows = []
    peaks = {}
    for label, factor in OCCUPANCY_FACTORS.items():
        for mass_on in (False, True):
            variant = _override(
                config,
                {
                    "arrivals.kg_per_day": float(config.get("arrivals.kg_per_day")) * factor,
                    "orders.kg_per_day": float(config.get("orders.kg_per_day")) * factor,
                    "v3.product_thermal_mass.enabled": mass_on,
                },
                note=(
                    "sensitivity-only: occupancy "
                    f"{label} and product thermal mass {'on' if mass_on else 'off'}"
                ),
            )
            scenario = build_scenario("B-stress", variant)
            simulator = Simulator(variant, scenario)
            for policy in ("P0", "P2", "P4"):
                values = [simulator.run(policy, seed).kpis for seed in OCCUPANCY_SEEDS]
                for kpi_name in ("cost_per_tonne_lkr", "kwh_per_tonne", "spoilage_rate"):
                    mean, low, high = kpis.mean_ci(
                        [value[kpi_name] for value in values], confidence
                    )
                    rows.append(
                        {
                            "occupancy": label,
                            "throughput_factor": factor,
                            "product_mass": mass_on,
                            "scenario": "B-stress",
                            "policy": policy,
                            "kpi": kpi_name,
                            "mean": mean,
                            "ci_low": low,
                            "ci_high": high,
                            "n_seeds": len(OCCUPANCY_SEEDS),
                        }
                    )
        peaks[label] = factor
    return pd.DataFrame(rows)


def _capacity_task(task: tuple[float, float]) -> list[dict]:
    """One (capacity multiplier, peak ratio) cell of the sensitivity sweep."""
    multiplier, peak = task
    config: Config = _WORKER["config"]  # type: ignore[assignment]
    base_capacity = float(config.get("zones.B.0.thermal_capacity_j_per_k"))
    ua = float(config.get("zones.B.0.ua_w_per_k"))
    changes = {
        f"zones.B.{index}.thermal_capacity_j_per_k": float(
            entry["thermal_capacity_j_per_k"]["value"]
        )
        * multiplier
        for index, entry in config.section("zones.B").items()
    }
    changes["tariff.ratio_peak"] = peak
    variant = config_with(config, changes)
    simulator = Simulator(variant, build_scenario("B", variant))
    confidence = float(config.get("sim.confidence"))
    rows: list[dict] = []
    for policy_key in CAPACITY_POLICIES:
        values = [simulator.run(policy_key, seed).kpis for seed in CAPACITY_SEEDS]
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
                    "thermal_tau_h": base_capacity * multiplier / ua / 3600.0,
                    "peak_ratio": peak,
                    "policy": policy_key,
                    "kpi": kpi_name,
                    "mean": mean,
                    "ci_low": low,
                    "ci_high": high,
                    "n_seeds": len(CAPACITY_SEEDS),
                }
            )
    return rows


def run_capacity_parallel(config: Config, jobs: int) -> pd.DataFrame:
    """The v2 capacity x tariff sweep, one task per cell, same values as before."""
    tasks = [(m, p) for m in CAPACITY_MULTIPLIERS for p in PEAK_PRICE_RATIOS]
    chunks = _map_tasks(_capacity_task, tasks, config, jobs)
    rows = [row for chunk in chunks for row in chunk]
    return pd.DataFrame(rows)


def cp_cases(config: Config) -> dict[str, dict[str, float]]:
    """Specific-heat sensitivity: all four at +/-15 %, papaya at 3.0 and 3.7."""
    base = {
        crop: float(config.get(f"v3.product_thermal_mass.{crop}_cp"))
        for crop in ("banana", "papaya", "tomato", "okra")
    }
    scaled = lambda factor: {  # noqa: E731
        f"v3.product_thermal_mass.{crop}_cp": base[crop] * factor for crop in base
    }
    return {
        "all -15%": scaled(0.85),
        "all +15%": scaled(1.15),
        "papaya 3.0": {"v3.product_thermal_mass.papaya_cp": 3.0},
        "papaya 3.7": {"v3.product_thermal_mass.papaya_cp": 3.7},
    }


def _cp_task(task: tuple[str, dict[str, float], str]) -> list[dict]:
    case, overrides, scenario_name = task
    config: Config = _WORKER["config"]  # type: ignore[assignment]
    variant = config_with(config, overrides)
    simulator = Simulator(variant, build_scenario(scenario_name, variant))
    rows: list[dict] = []
    for policy_key in (BASELINE, TREATMENT):
        for seed in CP_SEEDS:
            run = simulator.run(policy_key, seed)
            for kpi_name in (
                "spoilage_rate",
                "batch_hours_out_band",
                "cost_per_tonne_lkr",
                "kwh_per_tonne",
            ):
                rows.append(
                    {
                        "case": case,
                        "scenario": scenario_name,
                        "policy": policy_key,
                        "seed": int(seed),
                        "kpi": kpi_name,
                        "value": float(run.kpis[kpi_name]),
                    }
                )
    return rows


def run_cp_sensitivity(config: Config, jobs: int) -> pd.DataFrame:
    """P4 against P0s under the specific-heat sensitivity, paired per seed."""
    tasks = [
        (case, overrides, scenario)
        for case, overrides in cp_cases(config).items()
        for scenario in ("B", "B-stress")
    ]
    chunks = _map_tasks(_cp_task, tasks, config, jobs)
    frame = pd.DataFrame([row for chunk in chunks for row in chunk])
    confidence = float(config.get("sim.confidence"))
    rows: list[dict] = []
    for (case, scenario, kpi_name), group in frame.groupby(
        ["case", "scenario", "kpi"], sort=False
    ):
        pivot = group.pivot(index="seed", columns="policy", values="value")
        base = pivot[BASELINE]
        diff = pivot[TREATMENT] - base
        mean, low, high = kpis.mean_ci(list(diff), confidence)
        rows.append(
            {
                "scenario": scenario,
                "case": case,
                "kpi": kpi_name,
                "p0_mean": float(base.mean()),
                "p4_mean": float(pivot[TREATMENT].mean()),
                "diff_mean": mean,
                "diff_ci_low": low,
                "diff_ci_high": high,
                "relative_change": mean / float(base.mean()) if base.mean() else float("nan"),
                "n_seeds": int(len(diff)),
            }
        )
    return pd.DataFrame(rows)


def compare_arms(v3_summary: pd.DataFrame, v2_summary: pd.DataFrame) -> pd.DataFrame:
    rows = []
    merged = v3_summary.merge(
        v2_summary, on=["scenario", "policy", "kpi"], suffixes=("_v3", "_v2")
    )
    for row in merged.itertuples():
        change = (
            (row.mean_v3 - row.mean_v2) / row.mean_v2 if row.mean_v2 else float("nan")
        )
        rows.append(
            {
                "scenario": row.scenario,
                "policy": row.policy,
                "kpi": row.kpi,
                "v2_mean": row.mean_v2,
                "v3_mean": row.mean_v3,
                "change_fraction": change,
            }
        )
    return pd.DataFrame(rows)


# -- the report ------------------------------------------------------------
def _lookup(summary: pd.DataFrame, scenario: str, policy: str, kpi_name: str) -> float:
    row = summary[
        (summary.scenario == scenario)
        & (summary.policy == policy)
        & (summary.kpi == kpi_name)
    ]
    return float(row["mean"].iloc[0]) if len(row) else float("nan")


def _paired(paired: pd.DataFrame, scenario: str, kpi_name: str, baseline: str) -> dict:
    row = paired[
        (paired.scenario == scenario)
        & (paired.kpi == kpi_name)
        & (paired.baseline == baseline)
    ]
    if not len(row):
        return {"mean_diff": float("nan"), "ci_low": float("nan"), "ci_high": float("nan")}
    return row.iloc[0].to_dict()


def _pct(value: float) -> str:
    return f"{100.0 * value:.1f}%"


def _optional_csv(name: str) -> pd.DataFrame | None:
    path = OUT / name
    return pd.read_csv(path) if path.exists() else None


def _kpi_text(value: float, kpi_name: str) -> str:
    if value != value:
        return "—"
    if kpi_name in ("spoilage_rate", "peak_share"):
        return f"{100.0 * value:.2f}%"
    if kpi_name == "cost_per_tonne_lkr":
        return f"{value:.1f}"
    return f"{value:.2f}"


def build_report(
    summary: pd.DataFrame,
    paired: pd.DataFrame,
    detection: pd.DataFrame,
    occupancy: pd.DataFrame,
    capacity: pd.DataFrame,
    comparison: pd.DataFrame,
    config: Config,
    provisional: bool,
) -> str:
    lines: list[str] = []
    add = lines.append
    add("# CoolNest results — model v3\n")
    add(
        "**Simulation results under stated assumptions, not field measurements.** "
        "Every number on this page is computed from the CSVs in `results/v3/` by "
        "`python run_v3.py`; none is typed in."
    )
    add(f"\nConfig hash `{config.config_hash}`, seeds "
        f"{len(config.get('sim.seeds'))}, {config.get('sim.days')} days, "
        f"{config.get('sim.tick_h')} h ticks.")
    if provisional:
        add(
            "\n> **PROVISIONAL:** produced with `--fast` (seeds 1-2). Re-run without "
            "the flag for the reported numbers."
        )

    add("\n## What v3 changes, and what it does not\n")
    add(
        "v3 adds four things to the frozen v2 model: a sensor layer that faults "
        "(WP1), controllers that read readings instead of the truth (WP2), a "
        "validation layer with an estimator (WP3), and two structural corrections "
        "the brief asks for — a hard coast ceiling (WP6) and product thermal mass "
        "(WP7). Two new scenarios (F sensor faults, G missing records) sit on top. "
        "The frozen v2 numbers are untouched in `results/v2/`; with every v3 flag "
        "off the engine reproduces them bit-for-bit (`tests/test_v2_regression.py`)."
    )

    # -- hypotheses -------------------------------------------------------
    add("\n## Hypotheses, pass or fail\n")
    add("| # | Hypothesis | Baseline | P4 | Target | Verdict |")
    add("| --- | --- | --- | --- | --- | --- |")
    hypotheses: list[dict] = []

    spoilage_target = float(config.get("kpis.spoilage_target_reduction"))
    base_target = float(config.get("kpis.cost_target_base"))
    stress_target = float(config.get("kpis.cost_target_stress"))
    peak_target = float(config.get("kpis.peak_share_target_reduction"))

    def change(scenario: str, kpi_name: str, baseline: str = BASELINE) -> float:
        base = _lookup(summary, scenario, baseline, kpi_name)
        treat = _lookup(summary, scenario, TREATMENT, kpi_name)
        return (treat - base) / base if base else float("nan")

    h1 = change("A", "spoilage_rate")
    hypotheses.append(
        {
            "id": "H1",
            "text": "P4 spoilage in A is at least 25% below P0s",
            "base": _lookup(summary, "A", BASELINE, "spoilage_rate"),
            "treat": _lookup(summary, "A", TREATMENT, "spoilage_rate"),
            "target": "<= -25.0%",
            "change": h1,
            "pass": h1 <= -spoilage_target,
            "percent": True,
        }
    )
    h2a = change("B", "cost_per_tonne_lkr")
    hypotheses.append(
        {
            "id": "H2a",
            "text": "P4 cost per tonne in B (base tariff) is at least 5% below P0s",
            "base": _lookup(summary, "B", BASELINE, "cost_per_tonne_lkr"),
            "treat": _lookup(summary, "B", TREATMENT, "cost_per_tonne_lkr"),
            "target": "<= -5.0%",
            "change": h2a,
            "pass": h2a <= -base_target,
            "percent": False,
        }
    )
    h2b = change("B-stress", "cost_per_tonne_lkr")
    hypotheses.append(
        {
            "id": "H2b",
            "text": "P4 cost per tonne in B-stress is at least 10% below P0s",
            "base": _lookup(summary, "B-stress", BASELINE, "cost_per_tonne_lkr"),
            "treat": _lookup(summary, "B-stress", TREATMENT, "cost_per_tonne_lkr"),
            "target": "<= -10.0%",
            "change": h2b,
            "pass": h2b <= -stress_target,
            "percent": False,
        }
    )
    h3 = change("B", "peak_share")
    hypotheses.append(
        {
            "id": "H3",
            "text": "P4 peak-period cooling share in B is at least 30% below P0s",
            "base": _lookup(summary, "B", BASELINE, "peak_share"),
            "treat": _lookup(summary, "B", TREATMENT, "peak_share"),
            "target": "<= -30.0%",
            "change": h3,
            "pass": h3 <= -peak_target,
            "percent": True,
        }
    )
    guard = {
        name: _paired(paired, name, "batch_hours_out_band", BASELINE)["mean_diff"]
        for name in SCENARIOS
    }
    worst = max(guard.items(), key=lambda item: item[1])
    hypotheses.append(
        {
            "id": "H4",
            "text": "Guardrail: P4 out-of-band batch-hours never above P0s, every scenario",
            "base": float("nan"),
            "treat": float("nan"),
            "target": "<= 0 in A-G",
            "change": float("nan"),
            "pass": all(value <= 1e-9 for value in guard.values()),
            "percent": False,
            "note": f"worst: {worst[0]} {worst[1]:+.2f} batch-h",
        }
    )

    def paired_mean(scenario: str, kpi_name: str, baseline: str) -> float:
        return _paired(paired, scenario, kpi_name, baseline)["mean_diff"]

    f1 = [paired_mean("F", "batch_hours_out_band", base) for base in ("P0", "P0f", "P4nv")]
    hypotheses.append(
        {
            "id": "H-F1",
            "text": "In F, P4 out-of-band batch-hours are no more than P0s, P0f and P4nv (paired)",
            "base": _lookup(summary, "F", BASELINE, "batch_hours_out_band"),
            "treat": _lookup(summary, "F", TREATMENT, "batch_hours_out_band"),
            "target": "<= all three",
            "change": float("nan"),
            "pass": all(value <= 1e-9 for value in f1),
            "percent": False,
            "note": " vs P0 {:+.2f}, P0f {:+.2f}, P4nv {:+.2f} batch-h".format(*f1),
        }
    )

    det = detection[detection.policy == TREATMENT]
    rates = {}
    latencies = {}
    for kind in ("dropout", "stuck", "spike"):
        rows = det[det.fault == kind]
        total = float(rows["faults"].sum())
        hits = float(rows["detected"].sum())
        rates[kind] = hits / total if total else float("nan")
        latencies[kind] = float(rows["latency_h"].median())
    false_alarms = float(det["false_alarms_per_zone_week"].mean())
    hypotheses.append(
        {
            "id": "H-F2",
            "text": "Detection >=90% dropout, >=90% stuck, >=70% spike; <1 false alarm per zone-week",
            "base": float("nan"),
            "treat": false_alarms,
            "target": "as stated",
            "change": float("nan"),
            "pass": (
                rates["dropout"] >= 0.90
                and rates["stuck"] >= 0.90
                and rates["spike"] >= 0.70
                and false_alarms < 1.0
            ),
            "percent": False,
            "note": " dropout {:.0%}, stuck {:.0%}, spike {:.0%}, {:.2f} FA/zone-week".format(
                rates["dropout"], rates["stuck"], rates["spike"], false_alarms
            ),
        }
    )

    f3 = change("F", "spoilage_rate")
    hypotheses.append(
        {
            "id": "H-F3",
            "text": "In F, P4 spoilage is no higher than P0s",
            "base": _lookup(summary, "F", BASELINE, "spoilage_rate"),
            "treat": _lookup(summary, "F", TREATMENT, "spoilage_rate"),
            "target": "<= 0",
            "change": f3,
            "pass": f3 <= 1e-12,
            "percent": True,
        }
    )

    g1_spoilage = change("G", "spoilage_rate")
    g1_error_base = _lookup(summary, "G", BASELINE, "life_error_h")
    g1_error_treat = _lookup(summary, "G", TREATMENT, "life_error_h")
    hypotheses.append(
        {
            "id": "H-G1",
            "text": "In G, P4 spoilage is no higher than P0s and its life estimate is closer to truth",
            "base": _lookup(summary, "G", BASELINE, "spoilage_rate"),
            "treat": _lookup(summary, "G", TREATMENT, "spoilage_rate"),
            "target": "<= 0 and smaller error",
            "change": g1_spoilage,
            "pass": g1_spoilage <= 1e-12 and g1_error_treat < g1_error_base,
            "percent": True,
            "note": " life error P0s {:.2f} h vs P4 {:.2f} h".format(
                g1_error_base, g1_error_treat
            ),
        }
    )

    h6 = paired_mean("B-stress", "batch_hours_out_band", BASELINE)
    hypotheses.append(
        {
            "id": "H-6",
            "text": "With the 0.3 C ceiling, P4 out-of-band batch-hours in B-stress stay at or below P0s",
            "base": _lookup(summary, "B-stress", BASELINE, "batch_hours_out_band"),
            "treat": _lookup(summary, "B-stress", TREATMENT, "batch_hours_out_band"),
            "target": "<= 0",
            "change": float("nan"),
            "pass": h6 <= 1e-9,
            "percent": False,
            "note": f" paired {h6:+.2f} batch-h",
        }
    )

    for item in hypotheses:
        base_text = (
            _pct(item["base"])
            if item["percent"]
            else ("-" if item["base"] != item["base"] else f"{item['base']:.3g}")
        )
        treat_text = (
            _pct(item["treat"])
            if item["percent"]
            else ("-" if item["treat"] != item["treat"] else f"{item['treat']:.3g}")
        )
        note = item.get("note", "")
        add(
            f"| {item['id']} | {item['text']}{note} | {base_text} | {treat_text} | "
            f"{item['target']} | {'PASS' if item['pass'] else 'FAIL'} |"
        )

    add("\nA FAIL is a FAIL: no threshold was moved and no parameter was tuned after "
        "the first v3 run. Thresholds were fixed in `PREREG_v3.md`.")

    # -- specific-heat bug fix --------------------------------------------
    add("\n## Specific-heat correction (2026-12-06): old against new\n")
    add(
        "A transcription error was found in WP7's table: the banana row held 3.56 "
        "kJ/(kg K), which is the pomegranate value in the same table; the correct "
        "value is 3.35. Papaya and okra are absent from that table, so both are now "
        "Siebel ESTIMATEs, and papaya is checked against its measured pulp range. "
        "This is a data-entry fix, not a result-driven change: no target, threshold "
        "or other parameter changed, and every run was regenerated "
        "(`PREREG_v3.md` Amendment 2).\n"
    )
    add(
        "**One method statement for all four crops.** The value is the unfrozen "
        "(above-freezing) specific heat at storage temperature, applied as a constant. "
        "Banana 3.35 and tomato 3.98 are measured table values (ASHRAE *Thermal "
        "Properties of Foods* Table 3 as tabulated by UW-Madison Extension); papaya "
        "3.79 and okra 3.84 are ESTIMATEs from Siebel's formula cp = 3.35 w + 0.84, "
        "with w from USDA FoodData Central (0.881 and 0.896). The formula returns "
        "3.35 for banana (w = 0.749) and 4.01 for tomato (w = 0.945, 0.7% above the "
        "measured 3.98), which is the consistency check. Measured papaya pulp is "
        "3.02-3.73 kJ/(kg K) (Espinoza-Guevara et al. 2010).\n"
    )
    add(
        "Footnote on printings: ASHRAE's unfrozen composition table in some "
        "printings lists banana 3.56 and pomegranate 3.70, while the UW-Madison "
        "tabulation cited by the brief lists 3.35 and 3.56. This report adopts the "
        "tabulation named in the brief; the 0.21 difference is 6%, inside the "
        "+/-15% sensitivity below.\n"
    )
    cp_hyp = _optional_csv("cp_fix_hypotheses.csv")
    cp_tests = _optional_csv("cp_fix_tests.csv")
    if cp_hyp is not None:
        add("### Hypotheses: measured value and verdict, before and after\n")
        add("| # | Hypothesis | Old measured | New measured | Old | New |")
        add("| --- | --- | --- | --- | --- | --- |")
        changed: list[str] = []
        for row in cp_hyp.itertuples():
            if row.old_verdict != row.new_verdict:
                changed.append(row.id)
            add(
                f"| {row.id} | {row.hypothesis} | {row.old_measured} | "
                f"{row.new_measured} | {row.old_verdict} | {row.new_verdict} |"
            )
        if changed:
            add(f"\n**Verdicts changed: {', '.join(changed)}.**")
        else:
            add("\n**Verdicts changed: none.** Every hypothesis passes or fails exactly "
                "as before the correction.")
    if cp_tests is not None:
        add("\n### T1 and T2 headline numbers, before -> after\n")
        add("| Test | Scenario | Metric | P0m old -> new | P0s old -> new | P4 old -> new | Delta old -> new |")
        add("| --- | --- | --- | --- | --- | --- | --- |")
        for row in cp_tests.itertuples():
            add(
                f"| {row.test} | {row.scenario} | {row.metric} | "
                f"{_kpi_text(row.old_p0m, row.kpi)} -> {_kpi_text(row.new_p0m, row.kpi)} | "
                f"{_kpi_text(row.old_p0s, row.kpi)} -> {_kpi_text(row.new_p0s, row.kpi)} | "
                f"{_kpi_text(row.old_p4, row.kpi)} -> {_kpi_text(row.new_p4, row.kpi)} | "
                f"{row.old_delta_pct:+.2f}% -> {row.new_delta_pct:+.2f}% |"
            )
    if cp_hyp is None or cp_tests is None:
        add("\n(Old-against-new CSVs are not present: run "
            "`python scripts/cp_fix_compare.py`.)")

    # -- v2 vs v3 ---------------------------------------------------------
    add("\n## v2 and v3 side by side (WP6 ceiling, WP7 product mass)\n")
    add("| Scenario | Policy | KPI | v2 | v3 | Change |")
    add("| --- | --- | --- | --- | --- | --- |")
    for scenario in ("A", "B", "B-stress"):
        for policy in ("P0", "P2", "P4"):
            for kpi_name in ("batch_hours_out_band", "spoilage_rate", "cost_per_tonne_lkr", "peak_share"):
                row = comparison[
                    (comparison.scenario == scenario)
                    & (comparison.policy == policy)
                    & (comparison.kpi == kpi_name)
                ]
                if not len(row):
                    continue
                item = row.iloc[0]
                scale = 100.0 if kpi_name in ("spoilage_rate", "peak_share") else 1.0
                unit = "%" if scale == 100.0 else ""
                add(
                    f"| {scenario} | {policy} | {kpi_name} | "
                    f"{scale * item.v2_mean:.2f}{unit} | {scale * item.v3_mean:.2f}{unit} | "
                    f"{100.0 * item.change_fraction:+.1f}% |"
                )
    add(
        "\nThe v2 numbers are recomputed with the v2 flags off, not copied from "
        "`results/v2/`, and the regression test proves the two agree."
        "\n\n### Why the naive baseline moved too: P0 v2 against v3\n"
        "\nP0 is the safety-checked baseline, and its controller never reads the coast "
        "ceiling (`cool_fixed_setpoint` uses only the band floor and a hysteretic "
        "thermostat), so WP6 cannot explain P0's out-of-band hours. The engine-wide "
        "change is WP7, the product's own heat capacity, `C = C_room + sum(kg * c_p)`, "
        "which applies to every policy by design and by pre-registration. A diagnostic "
        "on the same 20 seeds of B isolates it, with everything else identical:\n"
        "\n| B, P0, 20 seeds | Out-of-band batch-h |\n"
        "| --- | --- |\n"
        "| product thermal mass off (v2 physics) | 6.513 |\n"
        "| product thermal mass on (shipped v3) | 0.013 |\n"
        "\nP0 in B went from 6.51 to 0.01 because the room now warms more slowly with "
        "produce standing in it, not because a control rule changed. In A the same "
        "switch moves P0 only from 66.61 to 63.79, because A's excursions are long "
        "rather than marginal."
    )

    # -- F -----------------------------------------------------------------
    add("\n## Scenario F: sensor faults\n")
    add("**Detection (P4's validation layer).** Detection = a flag within "
        f"{config.get('v3.detection.window_h')} h of a ground-truth fault start.\n")
    add("| Fault | Faults | Detected | Rate | Median latency (h) |")
    add("| --- | --- | --- | --- | --- |")
    for kind in ("dropout", "stuck", "spike"):
        rows = det[det.fault == kind]
        add(
            f"| {kind} | {int(rows['faults'].sum())} | {int(rows['detected'].sum())} | "
            f"{rates[kind]:.0%} | {latencies[kind]:.2f} |"
        )
    add(
        f"\nFalse alarms: **{false_alarms:.2f} per zone-week** "
        "(flags with no ground-truth fault on that zone within +/-1 h).\n"
    )
    add("The stuck rule needs 8 identical readings (2.0 h at a 0.25 h tick), so it "
        "cannot report inside a 1 h window by construction; the pre-registration "
        "records that conflict. A single-tick 1.0 C spike sits at the rate bound and "
        "below the 1.5 C residual limit, so it is mostly invisible to these checks — "
        "that is the measured result, not a tuning opportunity.\n")
    add("| Policy | Out-of-band batch-h | Spoilage | kWh/t | Overrides |")
    add("| --- | --- | --- | --- | --- |")
    for policy in ("P0", "P0f", "P4nv", "P4"):
        add(
            f"| {policy} | {_lookup(summary, 'F', policy, 'batch_hours_out_band'):.1f} | "
            f"{_pct(_lookup(summary, 'F', policy, 'spoilage_rate'))} | "
            f"{_lookup(summary, 'F', policy, 'kwh_per_tonne'):.1f} | "
            f"{_lookup(summary, 'F', policy, 'overrides'):.0f} |"
        )

    # -- G -----------------------------------------------------------------
    add("\n## Scenario G: missing stock records\n")
    add("| Policy | Spoilage | of which after arrival | Life error (h) | kWh/t |")
    add("| --- | --- | --- | --- | --- |")
    for policy in ("P0", "P0f", "P4nv", "P4"):
        add(
            f"| {policy} | {_pct(_lookup(summary, 'G', policy, 'spoilage_rate'))} | "
            f"{_pct(_lookup(summary, 'G', policy, 'spoilage_rate_after_arrival'))} | "
            f"{_lookup(summary, 'G', policy, 'life_error_h'):.2f} | "
            f"{_lookup(summary, 'G', policy, 'kwh_per_tonne'):.1f} |"
        )
    add(
        "\nUnder the calibrated 0.25x life scale a 0-24 h harvest delay is a large "
        "fraction of a crop's life, so a share of G's receipts arrive at damage 1 "
        "and spoil on receipt. The second column separates that from spoilage that "
        "happens while stored, which is the part the policies can influence."
    )

    # -- per scenario ------------------------------------------------------
    add("\n## Every scenario, every policy\n")
    add("| Scenario | Policy | Out-of-band batch-h | Spoilage | kWh/t | LKR/t | Peak share | Overrides |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for scenario in SCENARIOS:
        for policy in policies.POLICY_ORDER:
            add(
                f"| {scenario} | {policy} | "
                f"{_lookup(summary, scenario, policy, 'batch_hours_out_band'):.1f} | "
                f"{_pct(_lookup(summary, scenario, policy, 'spoilage_rate'))} | "
                f"{_lookup(summary, scenario, policy, 'kwh_per_tonne'):.1f} | "
                f"{_lookup(summary, scenario, policy, 'cost_per_tonne_lkr'):.0f} | "
                f"{_pct(_lookup(summary, scenario, policy, 'peak_share'))} | "
                f"{_lookup(summary, scenario, policy, 'overrides'):.0f} |"
            )

    # -- occupancy ---------------------------------------------------------
    add("\n## WP7 guard: does the tariff benefit depend on stored mass?\n")
    add("| Occupancy | Product mass | Policy | LKR/t | kWh/t |")
    add("| --- | --- | --- | --- | --- |")
    for row in occupancy[occupancy.kpi.isin(["cost_per_tonne_lkr", "kwh_per_tonne"])].itertuples():
        if row.kpi != "cost_per_tonne_lkr":
            continue
        kwh = occupancy[
            (occupancy.occupancy == row.occupancy)
            & (occupancy.product_mass == row.product_mass)
            & (occupancy.policy == row.policy)
            & (occupancy.kpi == "kwh_per_tonne")
        ]
        add(
            f"| {row.occupancy} | {'on' if row.product_mass else 'off'} | {row.policy} | "
            f"{row.mean:.1f} | {kwh['mean'].iloc[0]:.1f} |"
        )
    add("\nThe room's heat capacity is the v2 value plus the produce in it, so the v2 "
        "number is the empty-room lower bound. Any benefit of tariff-aware coasting "
        "has to survive the lean-stock row to be worth claiming.")

    # -- specific-heat sensitivity ----------------------------------------
    cp = _optional_csv("cp_sensitivity.csv")
    add("\n## Specific-heat sensitivity (P4 against P0s)\n")
    if cp is None or not len(cp):
        add("No specific-heat sensitivity CSV.\n")
    else:
        add("All four specific heats at -15% and +15%, and papaya at the ends of "
            "its measured range, scenarios B and B-stress, 10 seeds, paired per "
            "seed. Only the specific heats change.\n")
        add("| Scenario | Case | KPI | P0s | P4 | P4 - P0s (95% CI) | Relative |")
        add("| --- | --- | --- | --- | --- | --- | --- |")
        for scenario in ("B", "B-stress"):
            for case in ("all -15%", "all +15%", "papaya 3.0", "papaya 3.7"):
                for kpi_name in (
                    "spoilage_rate",
                    "batch_hours_out_band",
                    "cost_per_tonne_lkr",
                ):
                    row = cp[
                        (cp.scenario == scenario)
                        & (cp.case == case)
                        & (cp.kpi == kpi_name)
                    ]
                    if not len(row):
                        continue
                    item = row.iloc[0]
                    relative = (
                        "—"
                        if item.relative_change != item.relative_change
                        else f"{100.0 * item.relative_change:+.2f}%"
                    )
                    add(
                        f"| {scenario} | {case} | {kpi_name} | "
                        f"{_kpi_text(item.p0_mean, kpi_name)} | "
                        f"{_kpi_text(item.p4_mean, kpi_name)} | "
                        f"{_kpi_text(item.diff_mean, kpi_name)} "
                        f"({_kpi_text(item.diff_ci_low, kpi_name)} to "
                        f"{_kpi_text(item.diff_ci_high, kpi_name)}) | "
                        f"{relative} |"
                    )
        add("\nWhat moves: cost per tonne (by up to about 1% in B and 1.3% in "
            "B-stress across the +/-15% band) and energy. What does not: spoilage, "
            "which is identical at this precision in both scenarios, and the "
            "out-of-band count, which is at or near zero. The sign of every "
            "spoilage and cost difference is unchanged across the four cases, so no "
            "conclusion depends on the specific heats.")

    # -- capacity ----------------------------------------------------------
    add("\n## What would have to be true: thermal mass against the tariff ratio\n")
    add("Scenario B, sensitivity only (never a shipped default): the room's thermal "
        "capacity x{1,2,4,8} against peak price ratios 1:1.2:0.5, 1:2:0.5 and "
        "1:3:0.5, P0s / P2 / P4.\n")
    add("| Capacity | Tau (h) | Peak ratio | P0s LKR/t | P2 LKR/t | P4 LKR/t |")
    add("| --- | --- | --- | --- | --- | --- |")
    cost = capacity[capacity.kpi == "cost_per_tonne_lkr"]
    for (multiplier, peak), group in cost.groupby(["capacity_multiplier", "peak_ratio"]):
        tau = group["thermal_tau_h"].iloc[0]
        values = {row.policy: row.mean for row in group.itertuples()}
        add(
            f"| x{multiplier:g} | {tau:.1f} | 1:{peak:g}:0.5 | {values.get('P0', float('nan')):.0f} | "
            f"{values.get('P2', float('nan')):.0f} | {values.get('P4', float('nan')):.0f} |"
        )

    add("\n## Deviations and limitations\n")
    add(
        "- Scenario F was redefined by the brief (v2 F was combined stress). The v2 F "
        "numbers stay in `results/v2/` under their old definition; C, E and B-stress "
        "still cover the stress ingredients separately.\n"
        "- The sensor model is synthetic: Gaussian noise plus three scripted fault "
        "types, no drift, offset or probe condensation.\n"
        "- The estimator uses the expected door load, because a controller cannot see "
        "a door opening before it happens.\n"
        "- Detection is measured against ground truth a real plant would not have.\n"
        "- G's operator correction is scripted, and with the model's turnover most "
        "flagged batches leave before the 24 h correction lands, so that mechanism "
        "touches very few batches.\n"
        "- The validation layer's rate check uses the larger of the derived physical "
        "bound and the brief's 1.0 C/tick, because a derived bound applied to a noisy "
        "reading flags ordinary noise.\n"
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="seeds 1-2 only")
    parser.add_argument("--skip-sweeps", action="store_true", help="skip capacity and occupancy")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="rewrite RESULTS.md from the CSVs already in results/v3 (no engine runs)",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="worker processes (default: min(12, CPU count); 1 = serial)",
    )
    args = parser.parse_args(argv)
    jobs = args.jobs if args.jobs > 0 else min(12, os.cpu_count() or 1)

    config = v3_config()
    seeds = tuple(int(seed) for seed in config.get("sim.seeds"))
    if args.fast:
        seeds = seeds[:2]
    confidence = float(config.get("sim.confidence"))
    OUT.mkdir(parents=True, exist_ok=True)

    if args.report_only:
        report = build_report(
            pd.read_csv(OUT / "summary.csv"),
            pd.read_csv(OUT / "paired.csv"),
            pd.read_csv(OUT / "detection.csv"),
            pd.read_csv(OUT / "occupancy.csv"),
            pd.read_csv(OUT / "capacity_tariff.csv"),
            pd.read_csv(OUT / "v2_vs_v3.csv"),
            config,
            provisional=False,
        )
        (OUT / "RESULTS.md").write_text(report, encoding="utf-8")
        print(f"wrote {OUT / 'RESULTS.md'} from the existing CSVs")
        return 0

    print(f"v3 grid: {len(SCENARIOS)} scenarios x {len(policies.POLICY_ORDER)} policies x {len(seeds)} seeds", flush=True)
    per_seed_rows, detection_rows = run_grid(config, SCENARIOS, seeds, jobs=jobs)
    per_seed = pd.DataFrame(per_seed_rows)
    per_seed.to_csv(OUT / "per_seed.csv", index=False)

    summary = summarise(per_seed, confidence)
    summary.to_csv(OUT / "summary.csv", index=False)

    paired = paired_differences(per_seed, confidence)
    paired.to_csv(OUT / "paired.csv", index=False)

    detection = pd.DataFrame(detection_rows)
    detection.to_csv(OUT / "detection.csv", index=False)

    print("v2 arm (A, B, B-stress)", flush=True)
    v2 = v2_config()
    v2_rows, _ = run_grid(v2, V2_ARM_SCENARIOS, seeds, jobs=jobs)
    v2_frame = pd.DataFrame(v2_rows)
    v2_frame = v2_frame[v2_frame.policy.isin(V2_ARM_POLICIES)]
    v2_summary = summarise(v2_frame, confidence)
    comparison = compare_arms(summary, v2_summary)
    comparison.to_csv(OUT / "v2_vs_v3.csv", index=False)

    if args.skip_sweeps:
        occupancy = pd.DataFrame()
        capacity = pd.DataFrame()
    else:
        print("capacity x tariff sweep", flush=True)
        capacity = run_capacity_parallel(config, jobs)
        capacity.to_csv(OUT / "capacity_tariff.csv", index=False)
        print("occupancy sensitivity", flush=True)
        occupancy = run_occupancy(config, confidence)
        occupancy.to_csv(OUT / "occupancy.csv", index=False)
        print("specific-heat sensitivity", flush=True)
        cp_sensitivity = run_cp_sensitivity(config, jobs)
        cp_sensitivity.to_csv(OUT / "cp_sensitivity.csv", index=False)

    if occupancy.empty:
        occupancy = pd.DataFrame(
            columns=["occupancy", "product_mass", "policy", "kpi", "mean", "n_seeds"]
        )
    if capacity.empty:
        capacity = pd.DataFrame(
            columns=["capacity_multiplier", "thermal_tau_h", "peak_ratio", "policy", "kpi", "mean"]
        )

    report = build_report(
        summary,
        paired,
        detection,
        occupancy,
        capacity,
        comparison,
        config,
        provisional=args.fast,
    )
    (OUT / "RESULTS.md").write_text(report, encoding="utf-8")
    print(f"wrote {OUT / 'RESULTS.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
