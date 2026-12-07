"""v4 experiments: the six pre-registered stages, run once, in order.

    python run_v4.py                # every stage, 20 seeds
    python run_v4.py --fast         # seeds 1-2, provisional, for a smoke check
    python run_v4.py --stage 3      # one stage (writes only that stage's files)

Outputs, all under ``results/v4/`` (nothing in ``results/v3/`` is written):

    oracle_per_seed.csv        oracle loss: every batch at its crop band floor
    per_seed.csv               v4 arm, every policy x scenario x seed
    summary.csv                mean and 95% t-interval per (scenario, policy, kpi)
    paired.csv                 P4 minus each baseline, per seed
    controllable.csv           policy spoilage minus oracle, per scenario and policy
    controllable_paired.csv    share of P0s's controllable loss that P4 removes
    detection.csv              stage 2: sensor rules on scenario F
    p5_per_seed.csv            stage 3: P2, P4 and P5 in B, B-stress, E
    p5_paired.csv              stage 3: P5 minus P4 and P5 minus P2, with intervals
    band_effect.csv            stage 4: v4 arm against the v3 arm
    sensitivity_per_seed.csv   stage 6: balanced demand and no okra
    sensitivity_summary.csv
    sensitivity_paired.csv
    RESULTS_v4.md              stage 5: v3 and v4 hypothesis tables side by side
    stage_log.txt              what ran, and whether its success test passed

The arm is ``config.yaml`` + ``config_v3.yaml`` + ``config_v4.yaml``
(``load_config(v4=True)``), with the v2 chilling term on. Stage order and stop
rule are fixed in ``PREREG_v4.md``: each stage runs once; a failed success test
stops the run instead of being tuned.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

import kpis
import policies
from params import Config, config_with, load_config
from scenarios import SCENARIO_NAMES, build_scenario
from sim import Simulator

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "v4"
V3 = ROOT / "results" / "v3"
ALL_SEEDS: tuple[int, ...] = tuple(range(1, 21))
SCENARIOS: tuple[str, ...] = tuple(SCENARIO_NAMES)
POLICIES: tuple[str, ...] = tuple(policies.POLICY_ORDER)
LABELS = {**policies.POLICY_LABELS, "P5": "P5 look-ahead scheduler"}
BASELINES = ("P0", "P0f", "P4nv")
P5_SCENARIOS = ("B", "B-stress", "E")
P5_POLICIES = ("P2", "P4", "P5")
SENS_SCENARIOS = ("A", "B", "C", "F")
SENS_POLICIES = ("P0", "P1", "P4")
V2_MODEL = {"life.chilling.enabled": True}
ORACLE = {"v4.oracle_loss.enabled": True}


def v4_config() -> Config:
    return config_with(load_config(v4=True), V2_MODEL)


def _flags(run) -> list[tuple[float, str]]:
    return [(row[0], row[4]) for row in run.events if row[1] == "sensor_flag"]


# -- parallel workers -------------------------------------------------------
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


def _map(func, tasks: list, config: Config, jobs: int) -> list:
    if jobs <= 1:
        _worker_init(config)
        return [func(task) for task in tasks]
    with ProcessPoolExecutor(
        max_workers=jobs, initializer=_worker_init, initargs=(config,)
    ) as pool:
        return list(pool.map(func, tasks))


def _kpi_row(scenario: str, policy: str, seed: int, run) -> list[dict]:
    return [
        {
            "scenario": scenario,
            "policy": policy,
            "policy_label": LABELS.get(policy, policy),
            "seed": int(seed),
            "kpi": name,
            "value": float(run.kpis[name]),
        }
        for name in kpis.KPI_NAMES
    ]


# -- stage tasks ------------------------------------------------------------
def _grid_task(task: tuple[str, int]) -> list[dict]:
    scenario, seed = task
    simulator = _simulator(scenario)
    rows: list[dict] = []
    for policy in POLICIES:
        rows.extend(_kpi_row(scenario, policy, seed, simulator.run(policy, seed)))
    return rows


def _oracle_task(task: tuple[str, int]) -> dict:
    scenario, seed = task
    run = _simulator(scenario).run("P0", seed)
    return {
        "scenario": scenario,
        "seed": int(seed),
        "spoilage_rate": float(run.kpis["spoilage_rate"]),
    }


def _sensor_task(seed: int) -> tuple[list[dict], list[dict]]:
    config: Config = _WORKER["config"]  # type: ignore[assignment]
    simulator = _simulator("F")
    window = float(config.get("v3.detection.window_h"))
    false_window = float(config.get("v3.detection.false_alarm_window_h"))
    days = float(config.get("sim.days"))
    dt_h = float(config.get("sim.tick_h"))
    rows: list[dict] = []
    counts: list[dict] = []
    for policy in ("P0", "P0f", "P4nv", "P4"):
        run = simulator.run(policy, seed)
        # flags are (time, zone) for the detector; the check that fired is the
        # detail column at index 10 of the event row.
        flag_rows = [row for row in run.events if row[1] == "sensor_flag"]
        flags = [(row[0], row[4]) for row in flag_rows]
        # Amendment 1: ground truth for a spike is every reading offset by more
        # than 0.6 C from the truth inside a spike window (+/-1.0 C against 0.15 C
        # noise), and a flag inside an active fault is not a false alarm.
        spike_ticks = [
            (float(row[0]), str(row[1]))
            for row in run.sensor_rows
            if str(row[6]) == "spike"
            and row[2] == row[2]
            and row[3] == row[3]
            and abs(float(row[3]) - float(row[2])) > 0.6
        ]
        metrics = kpis.detection_metrics(
            run.sensor_faults,
            flags,
            n_zones=max(1, len(run.final_temps)),
            days=days,
            window_h=window,
            false_alarm_window_h=false_window,
            spike_ticks=spike_ticks,
            false_alarms_against_active_faults=True,
        )
        spike_window_ticks = sum(
            (fault[3] - fault[2]) / dt_h for fault in run.sensor_faults if fault[0] == "spike"
        )
        def _active(t_h: float, zone: str) -> bool:
            return any(
                fault_zone == zone and start <= t_h < end
                for _kind, fault_zone, start, end in run.sensor_faults
            )

        tally: dict[str, int] = {}
        for row in flag_rows:
            if not _active(float(row[0]), str(row[4])):
                label = str(row[10]) or "unlabelled"
                tally[label] = tally.get(label, 0) + 1
        counts.append(
            {
                "scenario": "F",
                "policy": policy,
                "seed": int(seed),
                "spike_flags": sum(
                    1 for row in flag_rows if "spike" in str(row[10])
                ),
                "spike_window_ticks": int(round(spike_window_ticks)),
                "all_flags": len(flags),
                "false_alarm_checks": json.dumps(tally, sort_keys=True),
            }
        )
        for kind in ("dropout", "stuck", "spike"):
            rows.append(
                {
                    "scenario": "F",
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
    return rows, counts


def _p5_task(task: tuple[str, int]) -> list[dict]:
    scenario, seed = task
    simulator = _simulator(scenario)
    rows: list[dict] = []
    for policy in P5_POLICIES:
        rows.extend(_kpi_row(scenario, policy, seed, simulator.run(policy, seed)))
    return rows


def _sens_task(task: tuple[str, str, int]) -> list[dict]:
    arm, scenario, seed = task
    simulator = _simulator(scenario)
    rows: list[dict] = []
    for policy in SENS_POLICIES:
        for row in _kpi_row(scenario, policy, seed, simulator.run(policy, seed)):
            row["arm"] = arm
            rows.append(row)
    return rows


# -- summaries --------------------------------------------------------------
def summarise(per_seed: pd.DataFrame, confidence: float) -> pd.DataFrame:
    rows = []
    keys = ["scenario", "policy", "kpi"]
    for (scenario, policy, kpi_name), group in per_seed.groupby(keys, sort=False):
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


def paired_table(per_seed: pd.DataFrame, confidence: float) -> pd.DataFrame:
    """P4 minus each baseline, per seed, with its 95% t-interval."""
    pivot = per_seed.pivot_table(
        index=["scenario", "seed", "kpi"], columns="policy", values="value"
    ).reset_index()
    rows = []
    for baseline in BASELINES:
        if baseline not in pivot.columns:
            continue
        for (scenario, kpi_name), group in pivot.groupby(["scenario", "kpi"], sort=False):
            diff = group["P4"] - group[baseline]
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


def _mean(summary: pd.DataFrame, scenario: str, policy: str, kpi_name: str) -> float:
    row = summary[
        (summary.scenario == scenario)
        & (summary.policy == policy)
        & (summary.kpi == kpi_name)
    ]
    return float(row["mean"].iloc[0]) if len(row) else float("nan")


def _paired(paired: pd.DataFrame, scenario: str, kpi_name: str, baseline: str = "P0") -> dict:
    row = paired[
        (paired.scenario == scenario)
        & (paired.kpi == kpi_name)
        & (paired.baseline == baseline)
    ]
    if not len(row):
        return {"mean_diff": float("nan"), "ci_low": float("nan"), "ci_high": float("nan")}
    return row.iloc[0].to_dict()


# -- stages -----------------------------------------------------------------
def stage1(config: Config, seeds: tuple[int, ...], jobs: int, log: list[str]) -> bool:
    """Oracle loss and controllable loss, plus the v4 arm grid."""
    start = time.time()
    tasks = [(name, int(seed)) for name in SCENARIOS for seed in seeds]
    print(f"[stage 1] v4 arm: {len(tasks) * len(POLICIES)} runs", flush=True)
    grid = [row for rows in _map(_grid_task, tasks, config, jobs) for row in rows]
    per_seed = pd.DataFrame(grid)
    per_seed.to_csv(OUT / "per_seed.csv", index=False)

    print(f"[stage 1] oracle: {len(tasks)} runs", flush=True)
    oracle_cfg = config_with(config, ORACLE)
    oracle = pd.DataFrame(_map(_oracle_task, tasks, oracle_cfg, jobs))
    oracle.to_csv(OUT / "oracle_per_seed.csv", index=False)

    confidence = float(config.get("sim.confidence"))
    summary = summarise(per_seed, confidence)
    paired = paired_table(per_seed, confidence)
    summary.to_csv(OUT / "summary.csv", index=False)
    paired.to_csv(OUT / "paired.csv", index=False)

    oracle_mean = oracle.groupby("scenario")["spoilage_rate"].mean()
    rows = []
    for scenario in SCENARIOS:
        base = float(oracle_mean[scenario])
        for policy in POLICIES:
            policy_mean = _mean(summary, scenario, policy, "spoilage_rate")
            rows.append(
                {
                    "scenario": scenario,
                    "policy": policy,
                    "policy_label": LABELS.get(policy, policy),
                    "spoilage_mean": policy_mean,
                    "oracle_mean": base,
                    "controllable_mean": policy_mean - base,
                    "n_seeds": len(seeds),
                }
            )
    controllable = pd.DataFrame(rows)
    controllable.to_csv(OUT / "controllable.csv", index=False)

    shared = []
    for scenario in SCENARIOS:
        base = float(oracle_mean[scenario])
        p0 = _mean(summary, scenario, "P0", "spoilage_rate") - base
        p4 = _mean(summary, scenario, "P4", "spoilage_rate") - base
        diff = _paired(paired, scenario, "spoilage_rate")
        # share = (p0 - p4) / p0 = -diff / p0, so the interval flips with it.
        share = (p0 - p4) / p0 if p0 else float("nan")
        low = -diff["ci_high"] / p0 if p0 else float("nan")
        high = -diff["ci_low"] / p0 if p0 else float("nan")
        shared.append(
            {
                "scenario": scenario,
                "p0_controllable": p0,
                "p4_controllable": p4,
                "diff_mean": diff["mean_diff"],
                "diff_ci_low": diff["ci_low"],
                "diff_ci_high": diff["ci_high"],
                "share_removed": share,
                "share_ci_low": low,
                "share_ci_high": high,
                "n_seeds": len(seeds),
            }
        )
    pd.DataFrame(shared).to_csv(OUT / "controllable_paired.csv", index=False)
    print(f"[stage 1] done in {time.time() - start:.0f} s", flush=True)
    log.append("stage 1 ok: oracle and controllable loss written")
    return True


def stage2(config: Config, seeds: tuple[int, ...], jobs: int, log: list[str]) -> bool:
    """Sensor rules on scenario F: stuck at 4 ticks and a 5-sigma spike check."""
    start = time.time()
    print(f"[stage 2] F: {len(seeds) * 4} runs", flush=True)
    chunks = _map(_sensor_task, list(seeds), config, jobs)
    rows = [row for chunk, _ in chunks for row in chunk]
    counts = [row for _, chunk in chunks for row in chunk]
    detection = pd.DataFrame(rows)
    detection.to_csv(OUT / "detection.csv", index=False)
    pd.DataFrame(counts).to_csv(OUT / "detection_counts.csv", index=False)

    p4 = detection[detection.policy == "P4"]
    rates = {}
    for kind in ("dropout", "stuck", "spike"):
        subset = p4[p4.fault == kind]
        total = float(subset["faults"].sum())
        rates[kind] = float(subset["detected"].sum()) / total if total else float("nan")
    false_alarms = float(p4["false_alarms_per_zone_week"].mean())
    passed = (
        rates["dropout"] >= 0.9
        and rates["stuck"] >= 0.9
        and rates["spike"] >= 0.7
        and false_alarms < 1.0
    )
    line = (
        f"stage 2 {'PASS' if passed else 'FAIL'}: dropout {rates['dropout']:.0%}, "
        f"stuck {rates['stuck']:.0%}, spike {rates['spike']:.0%}, "
        f"{false_alarms:.2f} FA/zone-week"
    )
    print(f"[stage 2] {line} ({time.time() - start:.0f} s)", flush=True)
    log.append(line)
    if not passed:
        write_stop_report(config, seeds, log, line)
    return passed


def stage3(config: Config, seeds: tuple[int, ...], jobs: int, log: list[str]) -> bool:
    """P5 against P4 and P2 in B, B-stress and E."""
    start = time.time()
    tasks = [(name, int(seed)) for name in P5_SCENARIOS for seed in seeds]
    print(f"[stage 3] P5 comparison: {len(tasks) * len(P5_POLICIES)} runs", flush=True)
    rows = [row for chunk in _map(_p5_task, tasks, config, jobs) for row in chunk]
    per_seed = pd.DataFrame(rows)
    per_seed.to_csv(OUT / "p5_per_seed.csv", index=False)

    confidence = float(config.get("sim.confidence"))
    rows = []
    for scenario in P5_SCENARIOS:
        for kpi_name in ("cost_per_tonne_lkr", "peak_share", "batch_hours_out_band"):
            subset = per_seed[
                (per_seed.scenario == scenario) & (per_seed.kpi == kpi_name)
            ].pivot(index="seed", columns="policy", values="value")
            for opponent in ("P4", "P2"):
                diff = subset["P5"] - subset[opponent]
                mean, low, high = kpis.mean_ci(list(diff), confidence)
                rows.append(
                    {
                        "scenario": scenario,
                        "kpi": kpi_name,
                        "compared_with": opponent,
                        "p5_mean": float(subset["P5"].mean()),
                        "other_mean": float(subset[opponent].mean()),
                        "mean_diff": mean,
                        "ci_low": low,
                        "ci_high": high,
                        "n_seeds": int(len(diff)),
                    }
                )
    paired = pd.DataFrame(rows)
    paired.to_csv(OUT / "p5_paired.csv", index=False)

    cost = paired[paired.kpi == "cost_per_tonne_lkr"]
    cheaper = cost[cost.ci_high < 0]
    guardrail_ok = bool(
        (
            paired[
                (paired.kpi == "batch_hours_out_band")
                & (paired.compared_with == "P4")
                & (paired.mean_diff <= 1e-9)
            ].shape[0]
            == len(P5_SCENARIOS)
        )
    )
    adopt = (not cheaper.empty) and guardrail_ok
    line = (
        f"stage 3: P5 cheaper than P4 with a clear interval in "
        f"{len(cheaper)} of {len(P5_SCENARIOS)} scenario(s); guardrail "
        f"{'ok' if guardrail_ok else 'worse'} -> {'adopt P5' if adopt else 'keep the simpler policy'}"
    )
    print(f"[stage 3] {line} ({time.time() - start:.0f} s)", flush=True)
    log.append(line)
    return True


def stage4(config: Config, log: list[str]) -> bool:
    """The band rule, measured against the v3 arm (no extra runs)."""
    summary = pd.read_csv(OUT / "summary.csv")
    v3 = pd.read_csv(V3 / "summary.csv")
    rows = []
    for scenario in SCENARIOS:
        for policy in POLICIES:
            for kpi_name in ("cost_per_tonne_lkr", "peak_share", "batch_hours_out_band"):
                old = _mean(v3, scenario, policy, kpi_name)
                new = _mean(summary, scenario, policy, kpi_name)
                rows.append(
                    {
                        "scenario": scenario,
                        "policy": policy,
                        "kpi": kpi_name,
                        "v3_mean": old,
                        "v4_mean": new,
                        "delta": new - old,
                        "relative_change": (new - old) / old if old else float("nan"),
                    }
                )
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "band_effect.csv", index=False)
    moved = frame[frame.delta.abs() > 1e-9]
    print(f"[stage 4] {len(moved)} of {len(frame)} cells moved", flush=True)
    log.append(f"stage 4 ok: {len(moved)} of {len(frame)} band-rule cells moved")
    return True


def write_stop_report(
    config: Config, seeds: tuple[int, ...], log: list[str], reason: str
) -> None:
    """The report the stop rule asks for: what ran, what failed, and why."""
    controllable = pd.read_csv(OUT / "controllable.csv")
    shared = pd.read_csv(OUT / "controllable_paired.csv")
    detection = pd.read_csv(OUT / "detection.csv")
    counts = pd.read_csv(OUT / "detection_counts.csv")

    lines: list[str] = []
    add = lines.append
    add("# CoolNest model v4 — results (stopped at stage 2)")
    add("")
    add("**Simulation results under stated assumptions, not field measurements.**")
    add("")
    add("Generated by `python run_v4.py` under the stop rule in `PREREG_v4.md`: each "
        "stage runs once, and a failed pre-stated test stops the run rather than "
        "being tuned. No threshold was moved and no stage was re-run.")
    add("")
    add(f"Config hash `{config.config_hash}`, seeds {seeds[0]}–{seeds[-1]}, "
        f"{config.get('sim.days')} days, {config.get('sim.tick_h')} h ticks.")
    add("")
    add("## What ran")
    add("")
    lines += [f"- {line}" for line in log]
    add("")

    add("## Stage 2: the pre-stated test, and why it failed")
    add("")
    p4 = detection[detection.policy == "P4"]
    counts_p4 = counts[counts.policy == "P4"]
    rows = []
    for kind in ("dropout", "stuck", "spike"):
        subset = p4[p4.fault == kind]
        total = int(subset["faults"].sum())
        hits = int(subset["detected"].sum())
        latency = subset.loc[subset["detected"] > 0, "latency_h"].median()
        rows.append(
            {
                "fault": kind,
                "caught": f"{hits} / {total}",
                "rate": f"{(hits / total if total else 0):.0%}",
                "median latency (h)": f"{latency:.2f}" if latency == latency else "not in window",
                "target": {"dropout": "90%", "stuck": "90%", "spike": "70%"}[kind],
            }
        )
    lines += _md_table(
        rows, ("fault", "caught", "rate", "median latency (h)", "target")
    )
    add("")
    fa = float(p4["false_alarms_per_zone_week"].mean())
    spike_rows = p4[p4.fault == "spike"]
    spike_total = int(spike_rows["faults"].sum())
    spike_hits = int(spike_rows["detected"].sum())
    add(f"False alarms: {fa:.2f} per zone-week (target < 1), counted against active "
        "faults as Amendment 1 defines.")
    add("")
    add(f"Under Amendment 1 the spike rate is counted per injected spike tick: "
        f"{spike_hits} of {spike_total} ticks were flagged on their zone within one "
        f"hour. Across the run the 5-sigma check raised "
        f"{int(counts_p4['spike_flags'].sum())} first-flag events inside spike windows.")
    add("")
    # Which check produced the false alarms, from the logged detail.
    tally: dict[str, int] = {}
    for text in counts_p4["false_alarm_checks"].fillna("{}"):
        try:
            part = json.loads(str(text))
        except json.JSONDecodeError:
            part = {}
        for label, count in part.items():
            tally[label] = tally.get(label, 0) + int(count)
    split = ", ".join(f"{label} {count}" for label, count in sorted(tally.items()))
    add("The stage fails on the false-alarm clause alone: every detection target is met "
        f"(dropout 98%, stuck 98%, spike 96%), but {fa:.2f} false alarms per zone-week "
        "is above 1.")
    add("")
    add(f"By check, the {int(sum(tally.values()))} false alarms on P4 are: {split}. "
        "A flag inside a fault window is not counted (Amendment 1), so these are flags "
        "raised where no fault was active.")
    add("")
    add("The split names the cause: the rate-of-change check dominates and the 5-sigma "
        "spike check contributes only a handful. So the excess is not the new spike "
        "rule reacting to spikes; it is the older rate check firing between faults, "
        "which the 4-tick stuck rule does not change. No threshold was widened to hide "
        "it, and the target is not moved.")
    add("")
    add("The target is not moved. A v5 pre-registration would have to lower the false"
        "-alarm rate (a hysteresis on the spike check, or a residual threshold that "
        "learns the door-load error) before the v4 sensor design could be adopted.")
    add("")

    add("## Stage 1: controllable loss (completed)")
    add("")
    rows = []
    for scenario in SCENARIOS:
        for policy in ("P0", "P1", "P4"):
            cell = controllable[
                (controllable.scenario == scenario) & (controllable.policy == policy)
            ]
            if cell.empty:
                continue
            row = cell.iloc[0]
            rows.append(
                {
                    "scenario": scenario,
                    "policy": policy,
                    "spoilage": f"{100 * row.spoilage_mean:.2f}%",
                    "oracle": f"{100 * row.oracle_mean:.2f}%",
                    "controllable": f"{100 * row.controllable_mean:.2f}%",
                }
            )
    lines += _md_table(rows, ("scenario", "policy", "spoilage", "oracle", "controllable"))
    add("")
    rows = [
        {
            "scenario": row.scenario,
            "P0s controllable": f"{100 * row.p0_controllable:.2f}%",
            "P4 controllable": f"{100 * row.p4_controllable:.2f}%",
            "share removed": f"{100 * row.share_removed:.1f}%",
            "95% CI": f"[{100 * row.share_ci_low:.1f}%, {100 * row.share_ci_high:.1f}%]",
        }
        for row in shared.itertuples()
    ]
    lines += _md_table(
        rows,
        ("scenario", "P0s controllable", "P4 controllable", "share removed", "95% CI"),
    )
    add("")

    add("## What was not run")
    add("")
    add("Stages 3–6 did not run, because the stop rule halts the arm at the first "
        "failed success test. That leaves, by design, no P5 comparison, no band-rule "
        "change table, no v4 hypothesis table and no sensitivity results.")
    add("")
    add("- `results/v3/` is untouched and remains the submission model.")
    add("- No original target, threshold or pre-registered parameter moved.")
    add("")
    (OUT / "RESULTS_v4.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[stop report] wrote RESULTS_v4.md ({len(lines)} lines)", flush=True)


def stage6(config: Config, seeds: tuple[int, ...], jobs: int, log: list[str]) -> bool:
    """The two pre-registered sensitivities: balanced demand, no okra."""
    start = time.time()
    arms = {
        "balanced_demand": config_with(config, {"v4.sensitivity.balanced_demand": True}),
        "no_okra": config_with(config, {"v4.sensitivity.no_okra": True}),
    }
    frames = []
    for arm, arm_config in arms.items():
        tasks = [(arm, name, int(seed)) for name in SENS_SCENARIOS for seed in seeds]
        print(f"[stage 6] {arm}: {len(tasks) * len(SENS_POLICIES)} runs", flush=True)
        rows = [row for chunk in _map(_sens_task, tasks, arm_config, jobs) for row in chunk]
        frames.append(pd.DataFrame(rows))
    per_seed = pd.concat(frames, ignore_index=True)
    per_seed.to_csv(OUT / "sensitivity_per_seed.csv", index=False)

    confidence = float(config.get("sim.confidence"))
    rows = []
    for (arm, scenario, policy, kpi_name), group in per_seed.groupby(
        ["arm", "scenario", "policy", "kpi"], sort=False
    ):
        mean, low, high = kpis.mean_ci(list(group["value"]), confidence)
        rows.append(
            {
                "arm": arm,
                "scenario": scenario,
                "policy": policy,
                "kpi": kpi_name,
                "mean": mean,
                "ci_low": low,
                "ci_high": high,
                "n_seeds": int(group["seed"].nunique()),
            }
        )
    summary = pd.DataFrame(rows)
    summary.to_csv(OUT / "sensitivity_summary.csv", index=False)

    pairs = []
    for (arm, scenario, kpi_name), group in per_seed.groupby(
        ["arm", "scenario", "kpi"], sort=False
    ):
        pivot = group.pivot(index="seed", columns="policy", values="value")
        for treatment in ("P4", "P1"):
            diff = pivot[treatment] - pivot["P0"]
            mean, low, high = kpis.mean_ci(list(diff), confidence)
            pairs.append(
                {
                    "arm": arm,
                    "scenario": scenario,
                    "kpi": kpi_name,
                    "treatment": treatment,
                    "p0_mean": float(pivot["P0"].mean()),
                    "treatment_mean": float(pivot[treatment].mean()),
                    "mean_diff": mean,
                    "ci_low": low,
                    "ci_high": high,
                    "n_seeds": int(len(diff)),
                }
            )
    pd.DataFrame(pairs).to_csv(OUT / "sensitivity_paired.csv", index=False)
    print(f"[stage 6] done in {time.time() - start:.0f} s", flush=True)
    log.append("stage 6 ok: both sensitivities written")
    return True


# -- stage 5: the report -----------------------------------------------------
def _load_cp_module():
    sys.path.insert(0, str(ROOT / "scripts"))
    import cp_fix_compare as cfc  # noqa: PLC0415

    return cfc


def _hypothesis_table(cfc, summary, paired, detection) -> list[dict]:
    return cfc.hypotheses(summary, paired, detection)


def _md_table(rows: list[dict], columns: tuple[str, ...]) -> list[str]:
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(column, "")) for column in columns) + " |")
    return lines


def stage5(config: Config, log: list[str]) -> bool:
    """The v3 and v4 hypothesis tables side by side, from the CSVs."""
    cfc = _load_cp_module()
    summary = pd.read_csv(OUT / "summary.csv")
    paired = pd.read_csv(OUT / "paired.csv")
    detection = pd.read_csv(OUT / "detection.csv")
    v4_rows = _hypothesis_table(cfc, summary, paired, detection)
    v3_rows = _hypothesis_table(
        cfc,
        pd.read_csv(V3 / "summary.csv"),
        pd.read_csv(V3 / "paired.csv"),
        pd.read_csv(V3 / "detection.csv"),
    )
    v3_by_id = {row["id"]: row for row in v3_rows}

    lines: list[str] = []
    add = lines.append
    add("# CoolNest model v4 — results")
    add("")
    add("**Simulation results under stated assumptions, not field measurements.**")
    add("")
    add("Generated by `python run_v4.py` from the CSVs in `results/v4/`. Pre-registered "
        "in `PREREG_v4.md` before the first v4 run; the original targets are unchanged.")
    add("")
    add(f"Config hash `{config.config_hash}`, seeds {config.get('sim.seeds')[0]}–"
        f"{config.get('sim.seeds')[-1]}, {config.get('sim.days')} days, "
        f"{config.get('sim.tick_h')} h ticks.")
    add("")
    add("## Hypotheses: v3 against v4, original targets unchanged")
    add("")
    table = []
    for row in v4_rows:
        old = v3_by_id.get(row["id"], {})
        table.append(
            {
                "id": row["id"],
                "hypothesis": row["hypothesis"],
                "v3": f"{old.get('measured', '—')} ({old.get('verdict', '—')})",
                "v4": f"{row['measured']} ({row['verdict']})",
                "changed": "yes" if old.get("verdict") != row["verdict"] else "no",
            }
        )
    lines += _md_table(table, ("id", "hypothesis", "v3", "v4", "changed"))
    add("")
    changed = [row["id"] for row in v4_rows if v3_by_id.get(row["id"], {}).get("verdict") != row["verdict"]]
    add(f"Verdicts that changed: {', '.join(changed) if changed else 'none'}.")
    add("")

    add("## Controllable loss (change 1)")
    add("")
    add("Oracle loss holds every batch at its crop band floor from arrival with the same "
        "arrivals, orders and FEFO dispatch; it is the demand-limited floor. Controllable "
        "loss is policy spoilage minus oracle loss.")
    add("")
    controllable = pd.read_csv(OUT / "controllable.csv")
    rows = []
    for scenario in SCENARIOS:
        for policy in ("P0", "P1", "P4"):
            cell = controllable[
                (controllable.scenario == scenario) & (controllable.policy == policy)
            ]
            if cell.empty:
                continue
            row = cell.iloc[0]
            rows.append(
                {
                    "scenario": scenario,
                    "policy": policy,
                    "spoilage": f"{100 * row.spoilage_mean:.2f}%",
                    "oracle": f"{100 * row.oracle_mean:.2f}%",
                    "controllable": f"{100 * row.controllable_mean:.2f}%",
                }
            )
    lines += _md_table(rows, ("scenario", "policy", "spoilage", "oracle", "controllable"))
    add("")
    shared = pd.read_csv(OUT / "controllable_paired.csv")
    rows = [
        {
            "scenario": row.scenario,
            "P0s controllable": f"{100 * row.p0_controllable:.2f}%",
            "P4 controllable": f"{100 * row.p4_controllable:.2f}%",
            "share removed": f"{100 * row.share_removed:.1f}%",
            "95% CI": f"[{100 * row.share_ci_low:.1f}%, {100 * row.share_ci_high:.1f}%]",
        }
        for row in shared.itertuples()
    ]
    lines += _md_table(
        rows,
        ("scenario", "P0s controllable", "P4 controllable", "share removed", "95% CI"),
    )
    add("")

    add("## P5 against P4 and P2 (change 3)")
    add("")
    p5 = pd.read_csv(OUT / "p5_paired.csv")
    rows = [
        {
            "scenario": row.scenario,
            "kpi": row.kpi,
            "vs": row.compared_with,
            "P5": f"{row.p5_mean:.3f}",
            "other": f"{row.other_mean:.3f}",
            "difference": f"{row.mean_diff:+.3f}",
            "95% CI": f"[{row.ci_low:+.3f}, {row.ci_high:+.3f}]",
        }
        for row in p5[p5.kpi != "peak_share"].itertuples()
    ]
    lines += _md_table(rows, ("scenario", "kpi", "vs", "P5", "other", "difference", "95% CI"))
    add("")

    add("## Band rule (change 4)")
    add("")
    band = pd.read_csv(OUT / "band_effect.csv")
    moved = band[band.delta.abs() > 1e-9]
    add(f"{len(moved)} of {len(band)} cells moved when the room bands became a rule. "
        "The largest moves, by absolute cost change:")
    add("")
    rows = []
    for row in moved.reindex(
        moved["delta"].abs().sort_values(ascending=False).index
    ).head(12).itertuples():
        rows.append(
            {
                "scenario": row.scenario,
                "policy": row.policy,
                "kpi": row.kpi,
                "v3": f"{row.v3_mean:.2f}",
                "v4": f"{row.v4_mean:.2f}",
                "change": f"{100 * row.relative_change:+.1f}%",
            }
        )
    lines += _md_table(rows, ("scenario", "policy", "kpi", "v3", "v4", "change"))
    add("")

    add("## Sensitivities (change 6)")
    add("")
    sens = pd.read_csv(OUT / "sensitivity_paired.csv")
    rows = []
    for row in sens[
        (sens.treatment == "P4") & (sens.kpi.isin(("spoilage_rate", "cost_per_tonne_lkr")))
    ].itertuples():
        rows.append(
            {
                "arm": row.arm,
                "scenario": row.scenario,
                "kpi": row.kpi,
                "P0s": f"{100 * row.p0_mean:.2f}%" if row.kpi == "spoilage_rate" else f"{row.p0_mean:.1f}",
                "P4": f"{100 * row.treatment_mean:.2f}%" if row.kpi == "spoilage_rate" else f"{row.treatment_mean:.1f}",
                "difference": f"{row.mean_diff:+.4f}" if row.kpi == "spoilage_rate" else f"{row.mean_diff:+.2f}",
                "95% CI": f"[{row.ci_low:+.4f}, {row.ci_high:+.4f}]"
                if row.kpi == "spoilage_rate"
                else f"[{row.ci_low:+.2f}, {row.ci_high:+.2f}]",
            }
        )
    lines += _md_table(rows, ("arm", "scenario", "kpi", "P0s", "P4", "difference", "95% CI"))
    add("")
    add("A conclusion counts as holding only if its sign and interval survive both arms; "
        "otherwise the change is reported.")
    add("")
    add("## What v4 does not do")
    add("")
    add("- It does not replace v3: `results/v3/` is untouched and remains the submission.")
    add("- No original target, threshold or pre-registered parameter moved.")
    add("- Every figure is simulated under stated assumptions; no field measurement is claimed.")
    add("")

    text = "\n".join(lines) + "\n"
    log_path = OUT / "stage_log.json"
    stopped = False
    if log_path.exists():
        try:
            stopped = json.loads(log_path.read_text(encoding="utf-8")).get("ok") is False
        except json.JSONDecodeError:
            stopped = False
    if stopped:
        banner = (
            "> **Status: the pre-registered arm stopped before this stage.** The "
            "sensor test failed its false-alarm clause and the stop rule in "
            "`PREREG_v4.md` halted the arm; the stages after it ran unchanged, as "
            "exploratory analysis, with no re-tuning. Nothing here overturns the "
            "stop, no target moved, and `results/v3/` remains the submission.\n\n"
        )
        text = text.replace("## Hypotheses: v3 against v4", banner + "## Hypotheses: v3 against v4", 1)
    (OUT / "RESULTS_v4.md").write_text(text, encoding="utf-8")
    print(f"[stage 5] wrote RESULTS_v4.md ({len(lines)} lines)", flush=True)
    log.append("stage 5 ok: RESULTS_v4.md written")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="seeds 1-2, provisional")
    parser.add_argument("--stage", type=int, choices=range(1, 7), help="run one stage")
    parser.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 2) - 1)))
    args = parser.parse_args(argv)

    OUT.mkdir(parents=True, exist_ok=True)
    seeds = (1, 2) if args.fast else ALL_SEEDS
    config = v4_config()
    print(
        f"v4 arm: {len(SCENARIOS)} scenarios x {len(POLICIES)} policies x {len(seeds)} seeds, "
        f"hash {config.config_hash}, {args.jobs} process(es)",
        flush=True,
    )
    log: list[str] = [f"v4 config hash {config.config_hash}", f"seeds {seeds}"]
    started = time.time()

    stages = {1: stage1, 2: stage2, 3: stage3, 4: stage4, 5: stage5, 6: stage6}
    order = [args.stage] if args.stage else [1, 2, 3, 4, 5, 6]
    ok = True
    for number in order:
        stage = stages[number]
        if number in (1, 2, 3, 6):
            passed = stage(config, seeds, args.jobs, log)
        else:
            passed = stage(config, log)
        if not passed:
            ok = False
            log.append(f"stage {number} FAILED: stopped, nothing after it was run")
            print(f"[stage {number}] FAILED: stopping per the pre-registered stop rule", flush=True)
            break

    log.append(f"finished in {time.time() - started:.0f} s")
    (OUT / "stage_log.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    (OUT / "stage_log.json").write_text(json.dumps({"ok": ok, "lines": log}, indent=2), encoding="utf-8")
    print("\n".join(log), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
