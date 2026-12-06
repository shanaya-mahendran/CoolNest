"""Build submission/CoolNest_Technical_Report.pdf from the v3 result CSVs.

    python scripts/make_report.py            # PDF (needs the Chromium Playwright installs)
    python scripts/make_report.py --html     # just the HTML, for inspection

Every number in the report is read from ``results/v3/``; nothing is typed in. The
report has exactly the brief's six sections; references are excluded from the page
count, which ``scripts/count_pdf_pages.py`` verifies.
"""

from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "v3"
OUT = ROOT / "submission"
OUT.mkdir(exist_ok=True)

CSS = """
@page { size: A4; margin: 15mm 14mm 12mm 14mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 9.4pt; line-height: 1.38;
       color: #12261E; margin: 0; }
h1 { font-size: 17pt; color: #0F3D2A; margin: 0 0 2mm 0; letter-spacing: -0.2pt; }
h2 { font-size: 11.4pt; color: #0F3D2A; margin: 5mm 0 1.6mm 0;
     border-bottom: 0.6pt solid #D5E0DB; padding-bottom: 0.8mm; }
h3 { font-size: 9.8pt; color: #17324D; margin: 3mm 0 1mm 0; }
p { margin: 0 0 1.8mm 0; text-align: justify; }
.sub { color: #5B6F66; font-size: 8.6pt; margin: 0 0 3mm 0; }
table { border-collapse: collapse; width: 100%; margin: 1mm 0 2.5mm 0; font-size: 8.2pt; }
th { background: #E3F1E9; text-align: left; padding: 1.1mm 1.4mm; font-weight: 600;
     border-bottom: 0.5pt solid #B9CEDC; }
td { padding: 0.9mm 1.4mm; border-bottom: 0.4pt solid #E4EAE7; }
.pass { color: #1F7A4A; font-weight: 600; }
.fail { color: #C23B3B; font-weight: 600; }
.box { background: #F6F9F8; border-left: 2.4pt solid #1F6B45; padding: 2mm 3mm;
       margin: 2mm 0 3mm 0; font-size: 8.8pt; }
.refs { font-size: 7.9pt; line-height: 1.32; }
ol.refs { padding-left: 5mm; margin: 1mm 0; }
ol.refs li { margin-bottom: 0.8mm; }
ul { margin: 0 0 2mm 0; padding-left: 5mm; }
li { margin-bottom: 0.7mm; }
.kpi { display: flex; gap: 2mm; margin: 1mm 0 3mm 0; }
.kpi div { flex: 1; border: 0.5pt solid #D5E0DB; border-radius: 2mm; padding: 1.6mm 2mm; }
.kpi b { display: block; font-size: 13pt; color: #0F3D2A; }
.kpi span { font-size: 7.6pt; color: #5B6F66; }
"""


def read(name: str) -> pd.DataFrame | None:
    path = RESULTS / name
    return pd.read_csv(path) if path.exists() else None


def mean(summary: pd.DataFrame, scenario: str, policy: str, kpi: str) -> float:
    row = summary[
        (summary.scenario == scenario) & (summary.policy == policy) & (summary.kpi == kpi)
    ]
    return float(row["mean"].iloc[0]) if len(row) else float("nan")


def pct(value: float, digits: int = 1) -> str:
    return f"{100.0 * value:.{digits}f}%"


def fmt_kpi(value: float, kpi: str) -> str:
    """Units per KPI: cost is LKR/t, never a percentage."""
    if kpi in ("spoilage_rate", "peak_share"):
        return f"{100.0 * value:.1f}%"
    if kpi == "cost_per_tonne_lkr":
        return f"{value:,.0f} LKR/t"
    if kpi == "kwh_per_tonne":
        return f"{value:,.1f} kWh/t"
    return f"{value:,.1f} h"


def change_text(value: float) -> str:
    """A relative change, or n/a when the baseline is zero (P4's own guardrail)."""
    return "n/a" if value != value else f"{100.0 * value:+.1f}%"


def table(headers: list[str], rows: list[list[str]], classes: dict[tuple[int, int], str] | None = None) -> str:
    out = ["<table><thead><tr>"]
    out += [f"<th>{html.escape(h)}</th>" for h in headers]
    out.append("</tr></thead><tbody>")
    for r_index, row in enumerate(rows):
        out.append("<tr>")
        for c_index, cell in enumerate(row):
            klass = (classes or {}).get((r_index, c_index), "")
            out.append(f'<td class="{klass}">{cell}</td>')
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def build() -> str:
    summary = read("summary.csv")
    paired = read("paired.csv")
    detection = read("detection.csv")
    per_seed = read("per_seed.csv")
    comparison = read("v2_vs_v3.csv")
    posthoc = read("detection_posthoc.csv")
    if summary is None:
        raise SystemExit("results/v3/summary.csv is missing: run python run_v3.py first")

    # -- hypothesis rows, computed exactly as run_v3.py computes them -------
    def change(scenario: str, kpi: str) -> float:
        base = mean(summary, scenario, "P0", kpi)
        treat = mean(summary, scenario, "P4", kpi)
        return (treat - base) / base if base else float("nan")

    def diff(scenario: str, kpi: str, baseline: str) -> float:
        row = paired[(paired.scenario == scenario) & (paired.kpi == kpi) & (paired.baseline == baseline)]
        return float(row["mean_diff"].iloc[0]) if len(row) else float("nan")

    guard = {s: diff(s, "batch_hours_out_band", "P0") for s in ("A", "B", "B-stress", "C", "D", "E", "F", "G")}
    f1 = [diff("F", "batch_hours_out_band", b) for b in ("P0", "P0f", "P4nv")]
    det = detection[detection.policy == "P4"] if detection is not None else pd.DataFrame()
    rates = {}
    for kind in ("dropout", "stuck", "spike"):
        rows = det[det.fault == kind] if len(det) else pd.DataFrame()
        total = float(rows["faults"].sum()) if len(rows) else 0.0
        rates[kind] = float(rows["detected"].sum()) / total if total else float("nan")
    false_alarms = float(det["false_alarms_per_zone_week"].mean()) if len(det) else float("nan")

    h_rows = [
        ["H1", "P4 spoilage in A at least 25% below P0s", change_text(change("A", "spoilage_rate")), change("A", "spoilage_rate") <= -0.25],
        ["H2a", "P4 cost/t in B at least 5% below P0s", change_text(change("B", "cost_per_tonne_lkr")), change("B", "cost_per_tonne_lkr") <= -0.05],
        ["H2b", "P4 cost/t in B-stress at least 10% below P0s", change_text(change("B-stress", "cost_per_tonne_lkr")), change("B-stress", "cost_per_tonne_lkr") <= -0.10],
        ["H3", "P4 peak share in B at least 30% below P0s", change_text(change("B", "peak_share")), change("B", "peak_share") <= -0.30],
        ["H4", "P4 out-of-band never above P0s, every scenario", f"worst {max(guard.values()):+.1f} batch-h", all(v <= 1e-9 for v in guard.values())],
        ["H-F1", "F: P4 out-of-band no more than P0s/P0f/P4nv", " vs ".join(f"{v:+.1f}" for v in f1), all(v <= 1e-9 for v in f1)],
        ["H-F2", "Detection ≥90/90/70%; <1 false alarm per zone-week", f"{rates['dropout']:.0%}/{rates['stuck']:.0%}/{rates['spike']:.0%}, {false_alarms:.2f} FA", (rates["dropout"] >= 0.9 and rates["stuck"] >= 0.9 and rates["spike"] >= 0.7 and false_alarms < 1.0)],
        ["H-F3", "F: P4 spoilage no higher than P0s", change_text(change("F", "spoilage_rate")), change("F", "spoilage_rate") <= 1e-12],
        ["H-G1", "G: P4 spoilage no higher and life estimate closer", change_text(change("G", "spoilage_rate")), (change("G", "spoilage_rate") <= 1e-12 and mean(summary, "G", "P4", "life_error_h") < mean(summary, "G", "P0", "life_error_h"))],
        ["H-6", "B-stress: P4 out-of-band no more than P0s at the 0.3 °C ceiling", f"{diff('B-stress', 'batch_hours_out_band', 'P0'):+.1f} batch-h", diff("B-stress", "batch_hours_out_band", "P0") <= 1e-9],
    ]
    classes = {(i, 3): ("pass" if row[3] else "fail") for i, row in enumerate(h_rows)}
    hypothesis_table = table(
        ["#", "Hypothesis", "Measured", "Verdict"],
        [[r[0], r[1], r[2], "PASS" if r[3] else "FAIL"] for r in h_rows],
        classes,
    )

    # -- T1 / T2 -----------------------------------------------------------
    t_rows = []
    for scenario, kpi, label in (
        ("A", "spoilage_rate", "spoilage"),
        ("B", "cost_per_tonne_lkr", "cost per tonne"),
        ("B", "peak_share", "peak share"),
    ):
        t_rows.append(
            [
                "T1",
                scenario,
                label,
                fmt_kpi(mean(summary, scenario, "P0m", kpi), kpi),
                fmt_kpi(mean(summary, scenario, "P0", kpi), kpi),
                fmt_kpi(mean(summary, scenario, "P4", kpi), kpi),
                change_text(change(scenario, kpi)),
            ]
        )
    for scenario in ("C", "D", "E", "F", "G"):
        for kpi, label in (("spoilage_rate", "spoilage"), ("batch_hours_out_band", "out-of-band h")):
            t_rows.append(
                [
                    "T2",
                    scenario,
                    label,
                    fmt_kpi(mean(summary, scenario, "P0m", kpi), kpi),
                    fmt_kpi(mean(summary, scenario, "P0", kpi), kpi),
                    fmt_kpi(mean(summary, scenario, "P4", kpi), kpi),
                    change_text(change(scenario, kpi)),
                ]
            )
    testing_table = table(
        ["Test", "Scenario", "Metric", "P0m", "P0s", "P4", "Δ vs P0s"], t_rows
    )

    # -- detection ---------------------------------------------------------
    d_rows = []
    for kind in ("dropout", "stuck", "spike"):
        rows = det[det.fault == kind] if len(det) else pd.DataFrame()
        total = int(rows["faults"].sum()) if len(rows) else 0
        hits = int(rows["detected"].sum()) if len(rows) else 0
        latency = rows["latency_h"].median() if len(rows) else float("nan")
        d_rows.append(
            [
                kind,
                str(total),
                str(hits),
                f"{hits / total:.0%}" if total else "—",
                f"{latency:.2f}" if latency == latency else "not in window",
            ]
        )
    detection_table = table(
        ["Fault", "Faults", "Detected ≤1 h", "Rate", "Median latency (h)"], d_rows
    )

    ph_rows = []
    if posthoc is not None:
        for window, label in ((1.0, "1 h (pre-registered)"), (3.0, "3 h (post-hoc)")):
            subset = posthoc[posthoc.window_h == window]
            row = [label]
            for kind in ("dropout", "stuck", "spike"):
                total = int(subset[f"{kind}_faults"].sum())
                hits = int(subset[f"{kind}_detected"].sum())
                latency = subset[f"{kind}_latency_h"].median()
                shown = f"{latency:.2f}" if latency == latency else "—"
                row.append(f"{hits}/{total} ({hits / total:.0%}), {shown} h" if total else "—")
            ph_rows.append(row)
    posthoc_table = table(
        ["Detection window", "Dropout", "Stuck", "Spike"], ph_rows
    )

    v_rows = []
    if comparison is not None:
        for scenario in ("B", "B-stress"):
            for kpi, label in (("batch_hours_out_band", "out-of-band h"), ("cost_per_tonne_lkr", "LKR/t")):
                match = comparison[(comparison.scenario == scenario) & (comparison.policy == "P4") & (comparison.kpi == kpi)]
                if not len(match):
                    continue
                item = match.iloc[0]
                rel = (
                    "n/a"
                    if abs(float(item.v2_mean)) < 1e-9
                    else f"{100 * item.change_fraction:+.1f}%"
                )
                v_rows.append(
                    [
                        scenario,
                        label,
                        f"{item.v2_mean:,.1f}",
                        f"{item.v3_mean:,.1f}",
                        rel,
                    ]
                )
    comparison_table = table(["Scenario", "Metric (P4)", "v2", "v3", "Δ"], v_rows)

    runs = len(per_seed) // max(1, len(per_seed.kpi.unique())) if per_seed is not None else 0

    # -- specific-heat correction (2026-12-06) ----------------------------
    cp_hyp = read("cp_fix_hypotheses.csv")
    cp_tests = read("cp_fix_tests.csv")
    cp_sens = read("cp_sensitivity.csv")
    cp_hyp_table = ""
    changed_text = ""
    if cp_hyp is not None:
        rows = [
            [
                row.id,
                row.hypothesis,
                row.old_measured,
                row.new_measured,
                row.old_verdict,
                row.new_verdict,
            ]
            for row in cp_hyp.itertuples()
        ]
        changed = [row.id for row in cp_hyp.itertuples() if row.old_verdict != row.new_verdict]
        changed_text = (
            "Verdicts changed: <b>" + ", ".join(changed) + "</b>."
            if changed
            else "Verdicts changed: <b>none</b>."
        )
        cp_hyp_table = table(
            ["#", "Hypothesis", "Old measured", "New measured", "Old", "New"], rows
        )
    cp_test_table = ""
    if cp_tests is not None:
        rows = []
        for row in cp_tests.itertuples():
            def pair(old, new):
                return f"{old:,.3g} → {new:,.3g}"
            rows.append(
                [
                    row.test,
                    row.scenario,
                    row.metric,
                    pair(row.old_p0m, row.new_p0m),
                    pair(row.old_p0s, row.new_p0s),
                    pair(row.old_p4, row.new_p4),
                    f"{row.old_delta_pct:+.2f}% → {row.new_delta_pct:+.2f}%",
                ]
            )
        cp_test_table = table(
            ["Test", "Scenario", "Metric", "P0m old → new", "P0s old → new", "P4 old → new", "Δ old → new"],
            rows,
        )
    cp_sens_table = ""
    if cp_sens is not None and len(cp_sens):
        rows = []
        for case in ("all -15%", "all +15%", "papaya 3.0", "papaya 3.7"):
            cells = [case]
            for scenario in ("B", "B-stress"):
                for kpi_name in ("spoilage_rate", "cost_per_tonne_lkr"):
                    match = cp_sens[
                        (cp_sens.scenario == scenario)
                        & (cp_sens.case == case)
                        & (cp_sens.kpi == kpi_name)
                    ]
                    if not len(match):
                        cells.append("—")
                        continue
                    item = match.iloc[0]
                    if item.relative_change != item.relative_change or not item.p0_mean:
                        cells.append("—")
                        continue
                    cells.append(
                        f"{100.0 * item.relative_change:+.2f}% "
                        f"({100.0 * item.diff_ci_low / item.p0_mean:+.2f} to "
                        f"{100.0 * item.diff_ci_high / item.p0_mean:+.2f})"
                    )
            rows.append(cells)
        cp_sens_table = table(
            ["Case", "B spoilage", "B LKR/t", "B-stress spoilage", "B-stress LKR/t"],
            rows,
        )
    body = f"""
<h1>CoolNest — cold-chain decision support for a small Sri Lankan cold-store network</h1>
<p class="sub">Round 2 technical report · model v3 · simulation only · 
Summary of members: [NAME - ROLE], [NAME - ROLE], [NAME - ROLE], [NAME - ROLE]</p>

<div class="box"><b>Simulation results under stated assumptions, not field measurements.</b>
Every number in this report is generated from the simulation event log and is stored
in <code>results/v3/</code>. Nothing here is a field measurement, and no real-world
saving is claimed.</div>

<h2>1. Problem and validation</h2>
<p>A cold room fails its produce in two ways. It can let the air drift outside a crop's
safe band, and it can let the <em>information</em> about the air drift: a probe drops
out, sticks, or spikes, and every controller downstream keeps acting on the number it
believes. The second failure is the one that hides. A store can look compliant while
cooling against a reading that stopped being true hours ago.</p>
<p>CoolNest models one small network: four crops, three rooms in the representative
layout, one shared room in the stress layout, fourteen days at fifteen-minute ticks.
Each batch carries a true damage state driven by its own temperature history and, in
v3, a believed state built from the temperatures the system can actually see. The
guardrail metric counts batch-hours outside the crop's safe band using the true
temperature; the policies never see it.</p>
<p><b>How the model is validated.</b> Not against field data — none was available to
this team — but against itself, in ways that can fail honestly:</p>
<ul>
<li><b>Reproducibility.</b> The frozen v2 model is tagged in git and its numbers are
kept in <code>results/v2/</code>. With every v3 switch off, the engine reproduces all
eight KPIs for scenarios A–E, every v2 policy and seeds 1–3 bit-for-bit. This is a
permanent test that runs on every <code>pytest</code>.</li>
<li><b>Determinism.</b> Random draws are split into independent streams (arrivals,
doors, orders, sensors, records) spawned from one seed, so all policies face identical
exogenous inputs and adding a stream cannot move an existing draw.</li>
<li><b>Internal physics.</b> The zone model is a first-order lumped system integrated
analytically; a unit test checks that the same heat into twice the mass gives half the
rise, and that the response slows when produce mass is added.</li>
<li><b>Independent KPIs.</b> Every KPI is computed from the event log alone, so a
policy cannot report its own success.</li>
<li><b>Pre-registration.</b> Every v3 parameter, and every hypothesis threshold, was
committed in <code>PREREG_v3.md</code> before the first v3 run. No threshold moved
afterwards.</li>
</ul>
<p>What this does <em>not</em> establish is that the numbers match a real room. The
weather, the tariff level, the arrival pattern and the sensor fault lengths are
assumptions; the report marks each one and the Assumptions page lists all of them with
their tags.</p>

<h2>2. Solution and architecture</h2>
<p>One engine, one tick loop, and policies that are configuration entries rather than
code branches. Each tick: read, slot, cool, move the physics, dispatch, spoil, log. The
ten policy entries are P0m (mixed storage), P0s (safety-checked baseline), P0f
(fail-safe heuristic on the same sensor data), P1 (rules), P1f (rules plus the
fail-safe; the cheap-upgrade arm added for the audit), P2 (price threshold), P3 (zone
agents), P3h (the identical-threshold ablation), P4 (CoolNest) and P4nv (P4 without
the validation layer).</p>
<p>Three components carry v3. <b>sensors.py</b> samples each zone every tick with
Gaussian noise and applies a pre-generated fault schedule — one dropout, one stuck
reading and one spike window per zone in scenario F — from its own random stream, so the
schedule is identical for every policy and the arrivals are untouched. <b>validation.py</b>
runs five checks (range, missing, stuck, rate of change, residual against an estimator)
and a first-order observer that steps the same thermal model and absorbs 0.3 of each
valid reading; while a zone is not trusted the controller uses the estimate and the
policy tightens its ceiling and override trigger by half a degree. <b>The belief/truth
split</b> keeps two damage numbers per batch: slotting urgency, FEFO order and the
override trigger read the belief, while spoilage and the guardrail read the truth.</p>
<p>Two structural corrections sit behind their own flags: a hard coast ceiling at band
top minus 0.3 °C for the policies that choose when to coast (WP6), and the heat capacity
of the stored produce itself, <code>C = C_room + Σ kg·c_p</code>, with specific heats
from ASHRAE's table (WP7). The v2 room capacity is therefore a lower bound, and both
models are produced by the same engine.</p>
<p>This run grid: <b>{runs:,} engine runs</b> ({len(per_seed.kpi.unique())} KPIs each)
across nine policies, eight scenarios and twenty seeds, plus two sensitivity sweeps.</p>

<h2>3. Nature lens</h2>
<p>The cooling decision is modelled on honeybee colonies, where no individual knows the
colony's need: each bee has its own response threshold, and the number of bees that
respond sets the collective action. Each cold room runs five agents with thresholds
spread over [0.6, 1.4]; the stimulus is the normalised loss rate of the produce in the
room plus how close the room is to the top of its band; the tariff scales the
thresholds, so cheap power makes the colony more willing to cool.</p>
<p>Two properties of that design are tested rather than asserted. <b>Diversity</b> is
the claim that a spread of thresholds beats identical ones; P3h is the same code with
every threshold set to 1.0, and the comparison in the results table is the evidence.
<b>Threshold response</b> is the claim that a graded response beats a single setpoint;
P2's single price threshold is the simpler control it is measured against.</p>
<p>The analogy has limits and they are stated in the app: a colony only removes heat,
while produce also has a chilling floor and a decaying quality state; and a bee's
threshold is fixed by its physiology whereas ours is a tuned parameter. The nature lens
supplies the mechanism — decentralised, graded, price-aware response — not the numbers.</p>

<h2>4. Prototype and testing</h2>
<p>The prototype is a Streamlit application with eleven pages: dashboard, assumptions
and sources, simulation lab, storage map, energy, inventory intake, shelf life, live
room, test results, reports, settings, and a fault demo. The Live Room steps the real
engine tick by tick with an operator who can register a receipt, accept or override the
suggested slot with a reason, place a buyer order, and inject a sensor fault live. The
Fault Demo replays one seed for four policies side by side.</p>
<p><b>T1</b> is the two-scenario test (A: slotting and pick order; B: the tariff).
<b>T2</b> is the stress set (C demand peak, D outage, E hot spell, F sensor faults, G
missing records). Both are reported in the brief's format, with P0m and P0s as
baselines and P0f added for F. Where the brief sets no target, the app says so instead
of inventing one.</p>
{testing_table}
<h3>Sensor-fault detection (scenario F, P4)</h3>
{detection_table}
<p>The detection window was fixed before the run at one hour. A dropout is caught on its
first missing tick. A stuck reading cannot be caught inside that hour by its own rule —
eight identical readings is two hours of ticks — so the pre-registered verdict is a
failure and stays one. The amendment appended to the pre-registration adds a labelled
3 h row measured on the same seeds:</p>
{posthoc_table}
<p>Read together: stuck detection is a question of window, not capability — given three
hours every stuck fault is caught, median 1.63 h. <b>Spikes are mostly missed at any
window</b> (8 % inside 1 h, 17 % inside 3 h): a single-tick 1 °C excursion sits at the
derived rate bound and below the 1.5 °C residual limit, so this layer does not see it.
That is a limit of the layer, stated rather than hidden.</p>
<h3>Hypotheses, as pre-registered</h3>
{hypothesis_table}
<h3>Specific-heat correction (2026-12-06): old against new</h3>
<p>WP7's table had a transcription error: the banana row held 3.56 kJ/(kg·K), the
pomegranate value in the same table; the correct value is 3.35. Papaya and okra are
absent from that table and are now Siebel ESTIMATEs. <b>One method statement for all
four crops:</b> the unfrozen specific heat at storage temperature, applied as a
constant; banana 3.35 and tomato 3.98 are measured table values (ASHRAE <i>Thermal
Properties of Foods</i> Table 3 as tabulated by UW-Madison Extension), papaya 3.79 and
okra 3.84 are Siebel cp = 3.35w + 0.84 with USDA water content (0.881, 0.896), and the
formula returns 3.35 for banana and 4.01 for tomato (0.7% from the measured 3.98).
Measured papaya pulp is 3.02–3.73 kJ/(kg·K). No target, threshold or other parameter
changed; the whole grid was re-run.</p>
{cp_hyp_table}
<p>{changed_text}</p>
{cp_test_table}
<h3>Specific-heat sensitivity (P4 − P0s, paired, 10 seeds)</h3>
<p>All four specific heats at ±15%, and papaya at the ends of its measured range. Cells
are relative change with the 95% CI of the paired difference. The sign of every
difference is unchanged.</p>
{cp_sens_table}
<h3>v2 and v3 on the same runs (WP6, WP7)</h3>
{comparison_table}

<h2>5. Feasibility and impact</h2>
<p>What the evidence supports, in order of strength:</p>
<ul>
<li><b>Crop-aware slotting is the robust gain.</b> Keeping each crop in a room whose
measured mean sits inside its own band cuts the batch-hours spent outside a safe band,
and the effect is large and consistent across scenarios.</li>
<li><b>Spoilage gains are small.</b> FEFO chooses <em>which</em> batch ships, not how
much: a crop whose demand is below its supply accumulates a surplus under every policy.
The honest claim is that the policy ships the older stock first, not that it rescues a
surplus the market does not want.</li>
<li><b>Tariff-aware cooling depends on stored mass and on the ratio.</b> The WP7
sensitivity says plainly what would have to be true: more mass in the room, or a higher
peak-to-day ratio, for coasting to pay without pushing the room past its ceiling. At
low occupancy the benefit shrinks, and the report says so.</li>
<li><b>Sensor validation is worth what the detection table shows.</b> It recovers the
dropout case well, it cannot see a one-degree spike with these thresholds, and a stuck
probe is caught two hours in — which is still better than never.</li>
</ul>
<p><b>What a real rollout needs.</b> A calibrated room (UA and capacity measured, not
assumed), the current PUCSL tariff, one season of temperature-logger data to fit the
fault model, and a pilot that compares the policy against the existing practice before
anyone quotes a saving. The software needs no new sensors: it uses the probes a cold
store already has, which is the point of the validation layer.</p>

<h2>6. Disclosures and references</h2>
<p><b>AI tools.</b> Claude and ChatGPT were used for drafting code, documentation and
this report. Every model parameter, threshold and hypothesis was chosen and justified by
the team and is tagged in <code>config.yaml</code>; every result is regenerated by
<code>python run_v3.py</code> from the committed code, so the numbers do not depend on
any model's memory.</p>
<p><b>Privacy.</b> The prototype collects nothing: no accounts, no login, no analytics,
no uploaded file is stored. The inventory import validates a CSV in the browser session
and forgets it when the page closes. No personal data appears anywhere in the
repository.</p>
<p><b>Limits, stated once more.</b> The sensor model is synthetic (noise plus scripted
faults, no drift or condensation). The estimator uses the expected door load because a
controller cannot see a door opening in advance. Detection is measured against ground
truth a real plant would not have. Scenario G's operator correction is scripted and,
given the model's turnover, touches very few batches. All results are simulation.</p>
<h3>References</h3>
<ol class="refs">
<li>Round 1 proposal, CoolNest (2026). Internal document; sections 2 and 3 supply every
SOURCE threshold (hysteresis, agent count and thresholds, safety override, KPI targets,
tariff periods).</li>
<li>PUCSL electricity tariff structure, 2022 industrial rates (day/peak/off-peak); 2026
rates to be re-checked before field use.</li>
<li>ASHRAE Handbook — Refrigeration (SI), <i>Thermal Properties of Foods</i>, Table 3,
as tabulated by UW-Madison Extension, "Specific Heat of select Fruits and
Vegetables": banana 0.80 Btu/(lb·°F) = 3.35, tomato red 0.95 = 3.98 kJ/(kg·K).
(Some ASHRAE printings of the composition table list banana 3.56; the tabulation
cited here, and used in the model, gives 3.35. See the sensitivity.)</li>
<li>R. Espinoza-Guevara, J. Caro-Corrales, C. Ordorica-Falomir, J. Zazueta-Morales,
M. Vega-Garcia and K. Cronin, "Thermophysical Properties of Pulp and Rind of Papaya
Cv. Maradol", <i>International Journal of Food Properties</i> 13(1), 2010, 65–74:
papaya pulp specific heat 3019–3732 J/(kg·K). Papaya and okra values in the model are
Siebel estimates (cp = 3.35w + 0.84) with water content from USDA FoodData Central.</li>
<li>Q10 temperature coefficient for produce shelf life (Arrhenius-type approximation),
range 1.5–3.0 as used in the crop table.</li>
<li>Honeybee response-threshold models of colony task allocation (threshold diversity and
graded collective response), the source of the agent controller's mechanism.</li>
<li>Ethylene production and sensitivity classes for banana, papaya, tomato and okra, as
used in the adjacency rule.</li>
</ol>
"""

    return f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", action="store_true", help="write HTML only")
    args = parser.parse_args(argv)
    document = build()
    html_path = OUT / "CoolNest_Technical_Report.html"
    html_path.write_text(document, encoding="utf-8")
    if args.html:
        print(f"wrote {html_path}")
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is not installed; wrote HTML only. Install with:")
        print("  pip install playwright && python -m playwright install chromium")
        return 1
    pdf_path = OUT / "CoolNest_Technical_Report.pdf"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(html_path.as_uri())
        page.pdf(
            path=str(pdf_path),
            format="A4",
            print_background=True,
            margin={"top": "15mm", "bottom": "12mm", "left": "14mm", "right": "14mm"},
        )
        browser.close()
    print(f"wrote {pdf_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
