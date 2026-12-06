# PREREG_v3.md — pre-registration for the v3 model

**Status: committed before any v3 experiment was run.** Nothing below was edited
after the first v3 result was produced. Any later change is appended in
"Amendments" with a date and a reason.

- Model v2 is tagged `v2-frozen`. Its numbers live in `results/v2/` and are never
  overwritten.
- Every v3 change is behind a config flag. `config.yaml` ships every v3 flag
  **off**; `config_v3.yaml` is the overlay that turns them on. With the flags off,
  KPIs for A–E, all v2 policies, seeds 1–3 reproduce `results/v2/per_seed.csv`
  exactly (`tests/test_v2_regression.py`).
- Parametric checks: `pytest` (the regression test above is permanent).

---

## 1. Changes, and why each one is independent of any result

Reasons are stated in terms of the brief, the proposal or physics **before** any
v3 number existed.

### WP1 — Sensor model (`sensors.py`)

| Item | Value | Tag | Reason (result-independent) |
| --- | --- | --- | --- |
| Noise sigma, A–E | 0.0 °C | ASSUMPTION | Keeps the v2 record reproducible; v2 had no sensor layer at all. |
| Noise sigma, F | 0.15 °C | ASSUMPTION | Order of magnitude of a calibrated PT100/thermistor chain in a cold room (probe accuracy ±0.1–0.2 °C). Chosen once. |
| Dropout | 6 h, no reading | ASSUMPTION | Typical interval between a probe failure and a maintenance visit; long enough to matter, short enough to leave valid data either side. |
| Stuck | 4 h, reading frozen | ASSUMPTION | A stuck probe is the commonest cold-room fault; 4 h fits inside the 14-day run several times. |
| Spike window | 12 h, 2 % per tick, ±1.0 °C | ASSUMPTION | Electrically noisy ticks: rare, short, plausible amplitude for a 0.15 °C sensor near a compressor start. |
| Fault RNG | own `sensors` stream, `SeedSequence.spawn(4)` child 3 | design | `spawn(4)` leaves children 0–2 identical to `spawn(3)`, so no v2 draw moves. Same seed → same fault schedule for every policy. |

Fault schedule (per zone, per seed): one dropout, one stuck window and one spike
window at random starts inside the first, second and last third of the run
respectively — non-overlapping by construction, not by rejection sampling.

### WP2 — Controllers read readings, not truth

The zone carries `sensor_c` (the temperature the controller sees) and
`sensor_stale_h`. Cooling controllers, the agent stimulus, slotting urgency and
FEFO picking use the *belief* (`damage_est`); KPIs use truth.

- Naive behaviour (P0–P3, P4nv): dropout → hold the last valid reading; stuck and
  spikes pass through unchanged.
- **P0f** fail-safe heuristic: if the reading is missing, or unchanged for more
  than 1.0 h, run cooling stage 1 until readings are valid again. This is the
  "simple heuristic on the same data" baseline the brief asks for.

### WP3 — Validation layer (P4 only; P4nv is the ablation)

| Check | Threshold | Tag | Reason |
| --- | --- | --- | --- |
| Range | −5 … 45 °C | ASSUMPTION | Outside any credible cold-room reading; a value there is a sensor fault, not weather. |
| Missing | any tick without a value | design | Direct. |
| Stuck | ≥ 8 identical consecutive readings | ASSUMPTION | With sigma 0.15 °C, 8 identical values is a 1-in-10¹⁴ coincidence. |
| Rate of change | derived from the thermal parameters, ×1.0 margin | derived | See §2 below: the bound is computed from UA, C, the hottest outside air in the scenario and the door impulse, not typed in. |
| Residual vs estimator | > 1.5 °C for 3 consecutive ticks | ASSUMPTION | Three ticks (45 min) avoids flagging a single door-opening transient. |
| Estimator gain | k = 0.3 | ASSUMPTION | Standard first-order observer gain: ~3 ticks to absorb a step without following noise. |
| Safety margin while not OK | + 0.5 °C on the coast ceiling and override trigger | ASSUMPTION | Matches the order of the fault magnitudes; one margin, not tuned. |
| Recovery | 4 consecutive valid readings within 1.0 °C of the estimate | ASSUMPTION | One hour of agreement before the layer trusts the probe again. |

**Structural note, recorded before the run.** The stuck rule needs 8 identical
readings = 2.0 h at the 0.25 h tick. H-F2 asks for detection within 1 h, so a
stuck fault *cannot* be detected inside that window by construction. The measured
rate inside 1 h and the median latency are both reported as they fall; the 1 h
window is not widened after the fact.

### WP4 — Detection metrics

Detection rate = faults flagged within 1.0 h of the ground-truth start, per fault
type. Latency = first flag minus fault start (median). False alarms = flags with
no ground-truth fault within ±1.0 h, per zone-week.

### WP5 — Scenarios

- **F is redefined.** In v2, F was "combined stress" (C + E + stress tariff). In
  v3, F is **layout A plus the sensor model and faults of WP1** (flat tariff, no
  hot spell, no arrival peak). The v2 combined-stress overlay is retired: its
  three ingredients are each still covered by C, E and B-stress. v2's F numbers
  stay in `results/v2/` and are labelled as the old definition wherever shown.
- **G is new:** missing stock records. 10 % of arriving batches arrive with no
  harvest time and no ripeness.
  - True values (used by physics and by every KPI): ripeness as sampled, harvest
    time = arrival − U(0, 24) h, and the batch starts with the life it spent
    between harvest and arrival, decayed at the crop's reference life.
  - No handling (P0m, P0s, P0f, P1, P2, P3, P3h, P4nv): assume ripeness 2 and
    harvest = arrival (optimistic).
  - P4: assume ripeness 3 and harvest = arrival − 12 h (conservative), flag the
    batch `estimated`, and 30 % of flagged batches are corrected by an operator
    after 24 h. All three are ASSUMPTIONs.
- **D and E are unchanged** and stay in the summary.

### WP6 — Hard coast ceiling

Coast ceiling = band top − 0.3 °C (the proposal's own safety margin) for P2, P3,
P3h and P4, because the spec calls safety limits hard constraints. Flag
`v3.coast_ceiling.enabled` is **false** in `config.yaml` (v2 value = band top, as
in `thermal.hard_ceiling_c`) and **true** in `config_v3.yaml`. B and B-stress are
reported side by side, v2 and v3, and the v2 numbers are not hidden.

### WP7 — Product thermal mass (guarded)

`C_zone(t) = C_room(v2 value) + Σ_stored kg · c_p`, so the v2 capacity is a lower
bound and the v2 model is the "empty room" limit.

Specific heat above freezing, kJ/(kg·K) — **SOURCE**:

| Crop | c_p | Reference |
| --- | --- | --- |
| banana | 3.56 | ASHRAE Handbook — Refrigeration (SI), Table 3, unfrozen foods |
| tomato | 3.98 | ASHRAE Handbook — Refrigeration (SI), Table 3, unfrozen foods |
| okra | 3.97 | ASHRAE Handbook — Refrigeration (SI), Table 3, unfrozen foods |
| papaya | 3.83 | Thermophysical characterisation of tropical fruits (heat capacity, ripe) |

**Justification, written before the run (the guard).** Adding product mass can only
slow the zone's response: a bigger C means a smaller temperature change per unit of
heat, so the compressor has more time and the coast strategies have less risk — and
less benefit, because the room also takes longer to pre-cool. The direction of the
effect is therefore not a free win or a free loss; it is a *slowing* of the same
dynamics. That is why it is registered as a hypothesis-free sensitivity rather than
a predicted improvement: **any benefit of tariff-aware coasting depends on how much
mass is actually in the room**, so the result is reported with an occupancy
sensitivity (lean stock vs full room) and, if the benefit vanishes at low
occupancy, that is stated plainly.

### WP8 — App

Presentation only; no model change.

---

## 2. The derived rate-of-change bound (computed, not typed)

For zone z, the largest temperature change one tick can physically produce is the
door impulse plus the drift towards the hottest achievable steady state with the
compressor off:

```
ΔT_max(z) = door_heat(z)/C_room(z) + (T_inf_hot − band_min)(1 − e^(−dt/τ))
T_inf_hot = outside_max + q_load(z)/UA(z)
τ         = C(z)/UA(z)
```

`outside_max` uses the scenario's own hot-spell offset and the diurnal amplitude;
with product mass enabled, C(z) is the *lean* capacity (the bound must hold for an
empty room, where the drift is fastest). The value actually used is logged by
`validation.rate_bound_c()` and printed by its unit test.

---

## 3. Hypotheses (thresholds fixed now, not moved later)

Proposal hypotheses, unchanged from Round 1 §2 — thresholds from `config.yaml`
(`kpis.*_target*`), never retuned:

| # | Statement | Threshold |
| --- | --- | --- |
| H1 | P4 spoilage in A below P0s | ≥ 25 % lower |
| H2a | P4 cost/t in B (base tariff) below P0s | ≥ 5 % lower |
| H2b | P4 cost/t in B-stress below P0s | ≥ 10 % lower |
| H3 | P4 share of cooling energy in the peak period, B, below P0s | ≥ 30 % lower |
| H4 | Guardrail: P4 batch-hours out of band never above P0s, every scenario | ≤ P0s in all A–G |

New v3 hypotheses:

| # | Statement | Threshold |
| --- | --- | --- |
| H-F1 | In F, P4 out-of-band batch-hours ≤ P0s, ≤ P0f and ≤ P4nv (paired, 20 seeds) | ≤ all three |
| H-F2 | Detection rate ≥ 90 % dropout, ≥ 90 % stuck, ≥ 70 % spike; false alarms < 1 per zone-week | as stated |
| H-F3 | In F, P4 spoilage ≤ P0s | ≤ P0s |
| H-G1 | In G, P4 spoilage ≤ P0s **and** P4's mean |estimated − true| remaining-life error is smaller than P0s' | both |
| H-6 | With the 0.3 °C ceiling, P4 out-of-band batch-hours in B-stress ≤ P0s | ≤ P0s |

Paired where the text says paired: per-seed differences, P4 minus baseline, mean
and 95 % t-interval over the 20 seeds; the hypothesis is judged on the mean
difference sign, and the interval is reported next to it.

Every hypothesis is reported PASS or FAIL in `results/v3/RESULTS.md`. A FAIL is
reported as a FAIL.

---

## 4. Design decisions fixed now

1. **One engine.** No policy gets a special code path. Validation is a policy
   *entry* (`validation: on|off`), exactly like slotting, picking and cooling.
2. **Determinism.** A fourth RNG stream (`sensors`) is added with
   `SeedSequence.spawn(4)`; children 0–2 are unchanged, so v2 draws do not move.
3. **KPIs from truth.** Spoilage and out-of-band hours always use true physics
   temperature. `damage_est` only steers decisions.
4. **Four crops, no worker tracking, SIMULATION label** — unchanged.
5. **No target changes.** `kpis.spoilage_target_reduction`,
   `cost_target_base`, `cost_target_stress` and `peak_share_target_reduction`
   stay exactly as they are.
6. **One run.** Each v3 experiment is run once. If a genuine bug is found, it is
   logged in `DECISIONS.md` and every affected experiment is re-run whole.

---

## 5. Known limitations registered before the run

- The sensor model is synthetic: Gaussian noise plus three scripted fault types.
  It does not model drift, offset error or condensing-probe behaviour.
- The estimator uses the *expected* door load, because a controller cannot see a
  door opening before it happens.
- The validation layer is judged against ground truth that a real plant would not
  have; the detection metrics measure the layer, not a deployed system.
- G's operator correction is a single scripted action, not a work process.

---

## Amendments

(none yet)

---

## Amendment 1 — 2026-12-06

**Appended after the run. Sections 1–5 above are unchanged, including the pre-registered
H-F2 thresholds and the note that the stuck rule cannot meet a 1 h window. Nothing here
restates a verdict: H-F2 remains FAIL.**

**The conflict.** H-F2 asked for 90 % stuck detection inside a 1 h window while the
stuck rule needs 8 identical readings — 2.0 h at a 0.25 h tick. The conflict was
registered before the run; the run measured 0 % inside 1 h, as the rule predicts.

**Post-hoc row (labelled, not pre-registered).** Scenario F, policy P4, the same 20
seeds, the same engine and config; `results/v3/detection_posthoc.csv`, produced by
`scripts/posthoc_detection.py`. Deviation to state plainly: the per-tick flags are not
persisted in the result CSVs, so the flags were recomputed for those 20 seeds to allow
a 3 h window. No parameter, threshold or seed changed, and the 1 h column reproduces
`detection.csv` exactly (100 / 0 / 8 %, 0.12 / — / 0.61 h).

| Window | Dropout | Stuck | Spike |
| --- | --- | --- | --- |
| 1 h (pre-registered) | 60/60 (100 %), 0.12 h | 0/60 (0 %), — | 5/60 (8 %), 0.61 h |
| 3 h (post-hoc) | 60/60 (100 %), 0.12 h | 60/60 (100 %), 1.63 h | 10/60 (17 %), 1.31 h |

**Reading it.** Stuck detection is a question of window, not of capability: given 3 h
every fault is caught, median 1.63 h. Spikes are mostly missed either way — a
single-tick 1.0 °C excursion sits at the derived rate bound and below the 1.5 °C
residual limit — so the honest claim is that this layer is blind to short spikes, not
that it needs more time.

---

## Amendment 2 — 2026-12-06

**Simulation results under stated assumptions, not field measurements.**

**Bug fix, appended after the run. Sections 1-5 and Amendment 1 are unchanged. No KPI
target, hypothesis threshold, seed or other parameter was altered: the only values that
change are the four specific heats in WP7, and the whole grid is re-run.**

**What was wrong.** WP7's table carried a transcription error. The banana row had
3.56 kJ/(kg K), which is the **pomegranate** value in the same table. The table used
(ASHRAE, *Thermal Properties of Foods*, Table 3, as tabulated by UW-Madison Extension,
"Specific Heat of select Fruits and Vegetables") gives banana 0.80 Btu/(lb F) = 3.35 and
pomegranate 0.85 = 3.56; tomato, red 0.95 = 3.98 was correct. The old okra and papaya
rows also claimed a source that does not contain them: neither crop appears in that
table.

**One method statement for all four crops.** The value used is the crop's unfrozen
(above-freezing) specific heat at storage temperature, applied as a constant. Banana and
tomato are measured table values (ASHRAE Table 3 as tabulated by UW-Madison Extension).
Papaya and okra are absent from that table and are **ESTIMATE**s from Siebel's formula
cp = 3.35 w + 0.84, with the water mass fraction w from USDA FoodData Central (banana
0.749, papaya 0.881, tomato 0.945, okra 0.896 kg water/kg). The formula reproduces the
measured banana value (3.35) and the tomato value to 0.7 % (4.01 against 3.98), which is
the check that it is being applied consistently.

| Crop | Old (wrong) | New | Tag | Basis |
| --- | --- | --- | --- | --- |
| banana | 3.56 | **3.35** | SOURCE | ASHRAE Table 3 / UW-Madison tabulation, 0.80 Btu/(lb F) |
| papaya | 3.83 | **3.79** | ESTIMATE | Siebel, w = 0.881; measured pulp 3.02-3.73 (Espinoza-Guevara et al. 2010) |
| tomato | 3.98 | **3.98** | SOURCE | ASHRAE Table 3 / UW-Madison tabulation, 0.95 Btu/(lb F) |
| okra | 3.97 | **3.84** | ESTIMATE | Siebel, w = 0.896; not in the ASHRAE table |

Papaya's measured pulp range is 3019-3732 J/(kg K) at 20-60 C (Espinoza-Guevara,
Caro-Corrales, Ordorica-Falomir, Zazueta-Morales, Vega-Garcia and Cronin, "Thermophysical
Properties of Pulp and Rind of Papaya Cv. Maradol", *International Journal of Food
Properties* 13(1), 2010, pp. 65-74, doi:10.1080/10942910802180166). The Siebel estimate
(3.79) sits 1.6 % above the top of that range; the sensitivity in RESULTS.md runs papaya
at 3.0 and 3.7 to cover the measured range.

**Footnote on printings, for honesty.** ASHRAE's unfrozen *composition* table in some
printings lists banana at 3.56 and pomegranate at 3.70, while the UW-Madison tabulation
the brief cites lists 3.35 and 3.56. This report adopts the tabulation named in the
brief (3.35). The 0.21 kJ/(kg K) difference is 6 %, inside the ±15 % sensitivity row, and
the sensitivity shows whether any verdict depends on it.

**Why this is not a result-driven change.** The correction comes from the source table,
not from an outcome. It was made after seeing that the WP7 table's banana value equalled
the pomegranate row, and it changes no threshold. All eight scenarios, all ten policies
and all twenty seeds are regenerated, together with the v2 arm and both sweeps. The
old-against-new table for every headline number is `results/v3/cp_fix_old_vs_new.csv`,
and RESULTS.md states which verdicts, if any, changed.

**Sensitivity added with the fix.** All four specific heats at -15 % and +15 %, and
papaya at 3.0 and 3.7, P4 against P0s, scenarios B and B-stress, 10 seeds:
`results/v3/cp_sensitivity.csv`.
