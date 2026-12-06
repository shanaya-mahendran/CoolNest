# CoolNest — decisions log

Every choice the brief left open, recorded so reviewers can audit it. `ASSUMPTION`
means a value in `config.yaml` carries that tag; `SOURCE` means it cites the
proposal reference numbers from section 2 of the brief.

## Precedence and inputs
- Order applied: Round 1 proposal → Round 2 system logic → UI concept → mockup
  board (visual reference only). No number from the mockup board is used.
- The four crops are exactly banana, papaya, tomato, okra. The mockup's "Beans"
  does not appear anywhere.

## Layout
- **ASSUMPTION**: the engine modules live at the repository root (not inside a
  `coolnest/` package), so the four required commands (`python run_demo.py`,
  `python experiments.py`, `streamlit run app.py`, `pytest`) work verbatim from a
  clean checkout. `config.yaml` and `results/` are at the root too.

## Physics and control
- **Zone band is the hard safety envelope.** No policy ever cools a zone below
  `max(zone band min, highest resident crop safe_min)`; that engine-wide clamp is
  checked in `thermal.hard_floor_c`. If a mixed room forces a crop out of its band,
  the guardrail KPI measures it rather than the engine hiding it.
- **Crop floors also cap deliberate coasting** (`thermal.hard_ceiling_c`), so the
  agent policy cannot silently hold a banana room below 13 °C. Above the ceiling
  only door load moves the temperature.
- **Chilling injury is a flagged multiplier, not a hidden term.** The Q10 model has
  no chilling term of its own; `shelflife.chilling_damage_factor` adds one behind
  `life.chilling.enabled` (flag off = v1, flag on = v2), and both versions are
  kept in the result CSVs. See "Chilling term (v2)" below.
- Door openings are exogenous Poisson pulses of heat, drawn from their own seeded
  stream, so all six policies receive identical door activity.
- Zone temperature is integrated with the **analytic** first-order solution, which
  is exact for a 15-minute tick on an 8-hour room time constant.
- Room time constants are 8 h for every zone (config `thermal_capacity_j_per_k`,
  `ua_w_per_k`), inside the 6-10 h requirement.

## Slotting and picking
- **Hard filter (engine)**: a crop may only sit in a zone whose band overlaps its
  own band AND whose **realised mean** temperature (measured in a P0 reference
  pass) sits inside the crop's safe band, within
  `slotting.slot_band_tolerance_c` (0 °C, ASSUMPTION). The nominal setpoint is
  never the test: see the gate G2 spec fix below.
- **Safety overrides the filter**: a banana is never put in the 8-11 °C zone, and
  okra is never put in the 12-14 °C zone. That is exactly the test in
  `tests/test_slotting.py`.
- **ASSUMPTION**: only `high` ethylene producers are separated from `medium/high`
  sensitive crops (config `slotting.producer_classes` = [high]). Treating medium
  producers as restricted blocks almost every pair in a two-room facility.
- **ASSUMPTION**: "adjacent" means a neighbouring slot in the same zone on the
  storage grid (4-neighbour). Crops in different rooms are not adjacent; the
  residual ethylene risk of a shared room is stated in the limitations.
- P0 uses "any free slot" with no rules at all, as fixed in the brief.

## Scenario B split
- **ASSUMPTION**: B must run under both tariff cases, so it appears as two rows,
  `B` (base 1 : 1.2 : 0.5) and `B-stress` (stress 1 : 2 : 0.5). Values are
  labelled with their case everywhere in the CSVs and the UI.
- Scenario A is flat tariff, which is why the tariff factor is literally 1 there.

## Calibration (gate G3)
- The **only** tuning is the single `life.life_scale` knob on reference lives,
  chosen so P0 mean spoilage in scenario A over seeds 1-20 sits in 5-25 %. It is
  frozen afterwards (config `calibration.frozen`, `calibration.p0_mean_spoilage`)
  and never touched again.
- Q10 stays at the stated 2.0 for all four crops; changing it would contradict
  the fixed crop table in the brief.

## Synthetic inputs
- **ASSUMPTION**: arrivals and buyer orders are synthetic Poisson processes with
  a crop mix that differs between supply and demand, so the mismatch (not a scripted
  spoilage rate) is what creates leftover stock.
- **ASSUMPTION**: mean batch mass × batches per day equals the stated kg/day
  (`tests/test_sim.py::test_throughput_assumption_is_documented_and_consistent`),
  and the same holds for orders. This is a consistency check, not a calibration.
- **ASSUMPTION**: ripeness 1/2/3 starts with 0.0 / 0.2 / 0.4 damage.
- **ASSUMPTION**: a batch with no safe slot waits on a staging lane at ambient
  temperature, and the guardrail counts those hours, which is why "no safe slot" is
  a cost rather than a free option.

## Learning loop
- **ASSUMPTION**: the dispatch observation is the ratio of actual to predicted
  damage at dispatch (a reject signal). A hidden `true_decay_multiplier` (1.6) is
  injected and the exponential smoothing estimate must converge to it.

## Other
- **ASSUMPTION**: runs start at midnight (`sim.start_hour`).
- Scenario D outage runs 18:30-22:30 on day 5 (the peak window) rather than a
  quiet mid-day window: it is the harder test for the pre-cool rule.
- **ASSUMPTION**: shared-room scenario B holds papaya and tomato (compatible
  crops); a banana + okra room is physically impossible and is not modelled.
- The demand/supply rate ratio (5400 vs 6000 kg/day) was fixed *before* any results
  were seen, to make leftover stock realistic; it is not a lever for the KPIs.
- **AI-use declaration**: the team used AI assistance for drafting, code review and
  documentation. Every part is explainable and defendable by the team.

## Investigation: why P4 spoilage is not below P0 (no tuning applied)
- Measured over seeds 1-20: P0 vs P4 spoilage is 10.67% vs 10.52% in A (-1.4%, not
  the 25% target), 4.80% vs 3.68% in B (-23%), and 21.41% vs 21.54% in C (+0.6%).
- In A, P1 is 10.53% vs P0 10.67% (-1.3%), so FEFO alone moves little: okra, not
  banana, dominates the loss.
- Crop split in A: okra spoils 35.1% (P0) of its receipts and 34.1% (P4), about 2.5x
  the next largest loss, so the total follows okra, which both policies place in
  zone 1 (140 slot placements over three seeds each).
- The slotting hard filter tests the *nominal setpoint* against the crop band, but
  zone 2 runs above its setpoint once door load and produce respiration are
  included: mean 13.32 °C in P0 and 13.15 °C in P4 against a nominal 13.0 °C.
- P0 fills the first physically safe slot, which puts tomato (485,590 kg) and
  papaya (429,119 kg) in zone 1; zone 1 actually sits at 10.29 °C, inside both
  crops' 10-13 °C bands. P4 rejects that placement because the 9.5 °C setpoint is
  outside 10-13 °C, and puts both crops in zone 2, where they then run above
  13.0 °C.
- The Q10 decay model has no chilling term, so colder always means slower loss:
  P0's placement of tomato and papaya at a lower actual temperature is rewarded by
  the damage model and only punished by the guardrail KPI.
- That is why P4 raises papaya spoilage (10.2% -> 11.5% in A, 22.4% -> 23.6% in C)
  and tomato (2.3% -> 2.4%, 9.0% -> 10.1%) while lowering banana through FEFO
  (7.3% -> 6.1%, 21.2% -> 20.0%).
- The guardrail moves the same way: A batch-hours out of band 530 (P0) vs 1366
  (P4), and in C P4 stages 42 batches (P0: 2) at ambient once zone 2 fills, so
  out-of-band rises to 3104 batch-hours.
- P4 is therefore better at ethylene separation and documented placement, not at
  spoilage under this damage model. Hypothesis 1 fails and is reported as FAIL;
  no parameter was changed to hide it.

## The 3920.5 value in the Lab table
- 3920.5 is neither a mean nor a share. It is a single-seed guardrail count:
  scenario C, P4, seed 5, `batch_hours_out_band`.
- The 20-seed mean for that cell is 3103.6 batch-hours with 95% CI [2647.7,
  3559.5], so that one seed sits above the interval and is not a result.
- The old stored table put `ci_high` in its fifth column (policy, kpi, mean,
  ci_low, ci_high), which made an upper bound easy to read as an outcome. The
  table is now policy rows by KPI columns with the interval in brackets, and the
  live table names its units.

## Safety override applies to every policy, P0-P2 included
- DECISION: the override is an engine safety rule, not a policy feature, so
  `sim.py` evaluates it before the policy's cooler for all six policies.
- Stored evidence (scenario A, seeds 1-20): it fired 181 times in P0 (95% CI
  172-190), 122 in P1, 252 in P2, 56 in P3 and 25 in P4. P2 fires more than P0
  because the price rule coasts at peak until the zone reaches the override margin.
- Consequence: P0 is not a "no-safety" baseline; every comparison is against a
  baseline that already carries the same safety floor.

## UI decisions added after review
- The fifth page column was ambiguous, so the stored table is pivoted: one row per
  policy, one column per KPI, and each cell is `mean [low, high]` with its unit in
  the column name.
- The built-in page navigation would label the main script "app"; it is hidden and
  replaced by explicit page links labelled Dashboard, Assumptions and Sources, and
  so on. Order follows the built files; new pages are appended, so no existing
  page moves.
- The Dashboard opens on P4 against the P0 baseline (the sidebar default policy is
  P4), so the first screen compares CoolNest with the baseline.
- The Storage Map builds each zone from its row and column coordinates with an
  explicit column count, so a partial or wrapped row can no longer leave a stray
  eleventh cell.
- Equal slot scores are broken deterministically: the slot nearest the door wins,
  then grid order, then slot id. Score never decides a tie by dict order.
- Sidebar selects force light text on the dark panel, and the tariff caption states
  the price instead of only the ratio.
- **ASSUMPTION**: the new Live Room, Test Results, Reports and Settings pages sit
  after the seven existing pages in the navigation, because their position in the
  brief's page order is not fixed by the repository.

## Gate G2 spec fix: the hard filter reads the realised mean
- The filter is now two tests: the crop's safe band must overlap the zone's band
  (config `slotting.physical_min_overlap_c` = 1 °C), and the zone's **realised
  mean** temperature must sit inside the crop's safe band. This is a specification
  fix, not a tuning knob: no KPI target and no crop value moved.
- The realised mean is measured, not configured. `Simulator.zone_means(seed)` runs
  one P0 reference pass per seed with the filter reduced to the band overlap
  (nothing else is measurable before a room has run), then averages each zone's
  logged temperature over the whole run. Every policy reads those measured means,
  and they are cached per seed. The pass is deliberately the only place where the
  setpoint still matters, and it never decides a slot.
- Measured at seed 1: A 9.24 / 11.86 / 13.88 °C, B 11.97 °C, C 9.19 / 11.80 /
  13.72 °C, F 9.28 / 11.83 / 13.76 °C. The 20-seed means are in
  `results/summary.csv`.
- **ASSUMPTION**: scenario A now has three rooms, not two. No two-room layout
  can hold okra (7-10 °C), tomato/papaya (10-13 °C) and banana (13-15 °C) at
  once under the realised-mean rule, so a warm banana room is added: cool 8-10 °C,
  mild 11-13 °C, warm 13.1-15 °C, 250 / 270 / 280 m2 of the 800 m2 cold zone.
- **ASSUMPTION**: only for that consistency, zone 1's band moves 8-11 -> 8-10 °C
  (setpoint 9.5 -> 9.2), zone 2's band moves 12-14 -> 11-13 °C (setpoint
  13.0 -> 11.7), and the stage capacities move with them so each room still
  holds its setpoint at 35 °C outside. Nothing else in the zone table changed.
- Consequence at seed 1: the guardrail falls from 530 to 76 batch-hours in A (P0)
  and to 0 under P4; A's P0 spoilage is 12.2% at seed 1, still inside the
  5-25% window, so `life.life_scale` was **not** re-calibrated. The 20-seed mean
  is reported from the CSV, and the window check is repeated there.
- Unit tests: `test_hard_filter_uses_the_realised_mean_not_the_setpoint`,
  `test_realised_mean_above_the_crop_band_is_rejected`, and
  `test_engine_design_gives_every_arriving_crop_a_room` (every scenario, every
  crop that actually arrives).
- **ASSUMPTION**: scenario F is the combined stress case: C's doubled arrivals
  for three days, E's hot-spell offset and the stress tariff at once. The proposal
  fixes A-E, so F only overlays their tagged values and introduces no new number.

## Chilling term (v2), and why v1 and v2 agree
- `shelflife.chilling_damage_factor` multiplies the damage rate by
  `life.chilling.multiplier` (2.5, ASSUMPTION) when a batch sits below
  `crops.<name>.chill_max_c` (banana 13, tomato 10, papaya 10, okra 7 °C), and
  returns 1.0 at or above it. `life.chilling.enabled` is the flag: off = v1,
  on = v2. Both versions go into `results/summary.csv` (`version` column) and
  every per-scenario table shows the two side by side.
- The result is that v2 equals v1 in every cell. That is not a bug: after the
  spec fix the hard floor is at or above every resident crop's safe minimum, so
  no batch ever sits below its chilling threshold. The term is real code with
  its own unit test; it fires only in a room driven below a crop threshold,
  which the shipped design refuses to do.
- Papaya's threshold is 7 °C rather than 10 °C because papaya is injured near
  7 °C, while tomato is injured below 10 °C; both are ASSUMPTIONs to re-check
  against the crop tables.

## Why okra loses about 45% under every policy
- Scenario A receives 900 kg/day of okra (15% of 6000 kg/day) but buyers order
  only 540 kg/day (10% of 5400 kg/day): 40% of every okra kg has no buyer.
  Papaya shows the same pattern on a smaller surplus, tomato the opposite.
- FEFO chooses *which* batch ships, not *how much*: the per-crop order volume
  caps what picking can do. So P1 and P4 sit within a point of P0 on total
  spoilage, and the 25% target fails. `results/crop_breakdown.csv` holds the
  measured per-crop split behind this paragraph.

# v3 (Round 2 v3) — changes, flags and the reasoning behind them

**2016-12-05 — housekeeping (gate G1).** The repository was moved out of OneDrive
to `C:\dev\coolnest` (OneDrive sync made a 14-day experiment run and the git
working tree unreliable). A fresh virtualenv was built there from the pinned
versions of the tested environment, `pytest` was green before any v3 edit, git was
initialised, the untouched tree was tagged `v2-frozen`, and `results/` was copied
to `results/v2/`. Nothing in `results/v2/` is ever overwritten.

**Flags.** `config.yaml` gained a `v3:` section in which every switch is **false**.
`config_v3.yaml` is an overlay that turns the three model switches on; `params`
merges it and refuses an overlay key that does not exist in the base file. A run
with `config.yaml` alone therefore reproduces v2, which is what
`tests/test_v2_regression.py` asserts on every `pytest`.

**WP1 sensor stream.** A fourth RNG stream (`sensors`) is spawned with
`SeedSequence.spawn(4)`. `spawn` derives child *i* from `(entropy, spawn_key=(i,))`,
so children 0–2 are identical to the three that v2 used: adding the stream cannot
move a single arrival, door or order draw. The fault schedule is generated from
that stream alone, so every policy sees the same faults for a given seed.

**WP2 belief vs truth.** `Batch.damage` stays the true, physics-driven damage and
`Batch.damage_est` is what the system believes. Slotting urgency, FEFO picking and
the safety override's damage trigger read the belief; spoilage and out-of-band
KPIs read the truth. With no sensors the two are equal by construction, so v2 is
untouched. P0f and P4nv are *policy entries* (`cooling: fixed_setpoint_failsafe`,
`validation: off`), not branches in the engine.

**WP6 coast ceiling — a note on where it binds.** The 0.3 °C ceiling is applied in
`_ceiling_c`, which is what P3, P3h and P4 consult before deliberately coasting,
and it caps P2's peak-coast threshold. P2's own threshold is already
`band_max − 0.5`, which is stricter than `band_max − 0.3`, so for P2 the flag
changes nothing. That is a property of the existing rule, recorded here **before**
the run rather than discovered afterwards.

**WP5 scenario F is redefined.** v2's F was "combined stress" (C + E + stress
tariff). v3's F is layout A plus the sensor model and faults, as the brief's WP5
requires. The combined-stress overlay is retired; its three ingredients remain
covered by C, E and B-stress, and v2's F numbers stay in `results/v2/`.

**WP7 specific heats.** Taken from ASHRAE Handbook — Refrigeration (SI), Table 3
(specific heat above freezing): banana 3.56, tomato 3.98, okra 3.97 kJ/(kg·K);
papaya 3.83 kJ/(kg·K) from the tropical-fruit thermophysical literature. These are
SOURCE values, not assumptions. The guard required by the brief — justification
before the run plus an occupancy sensitivity — is in `PREREG_v3.md` §1 (WP7).

**Stuck-sensor detection window.** The pre-registered stuck rule needs 8 identical
readings = 2.0 h at the 0.25 h tick, while H-F2 asks for detection within 1.0 h.
The conflict is recorded in `PREREG_v3.md` before the run: the measured rate and
latency are reported as they fall, and the window is not widened afterwards.

**2026-12-06 — WP7 is engine-wide and P0 moved with it (not WP6).** A reviewer asked
why P0's out-of-band hours in B fell from 6.51 (v2) to 0.01 (v3) when WP6 was scoped to
P2, P3, P3h and P4. Code path check: `_ceiling_c` is called only from
`cool_price_threshold` (P2) and `_cool_with_agents` (P3, P3h, P4);
`cool_fixed_setpoint`, which P0 and P1 use, reads only `_floor_c` and `_thermostat`. So
WP6 never touches P0. The cause is WP7, the product thermal mass, which is engine-wide
by design and by pre-registration. Diagnostic (20 seeds of B, P0, everything else
identical): with `v3.product_thermal_mass.enabled` off the mean out-of-band is 6.513
batch-h — the v2 value — and with it on, 0.013. Documented in `results/v3/RESULTS.md`
("Why the naive baseline moved too") and in the report.

**2026-12-06 — H-F2 post-hoc window amendment.** The 1 h window is unattainable for the
stuck rule by construction. Rather than move the pre-registered threshold, an amendment
appends a labelled 3 h row measured on the same runs (`PREREG_v3.md`,
`scripts/posthoc_detection.py`). H-F2 stays FAIL; the amendment exists so the report can
say stuck faults are fully caught at 3 h (median 1.63 h) while spikes are mostly missed
at any window. Recomputing the flags was necessary because they are not persisted; no
model, parameter or seed changed and the 1 h column matches `detection.csv`.

**2026-12-06 — precomputed default runs.** The dashboard's opening run and the four
Fault Demo runs now ship as hash-stamped pickles in `cache/`, built by
`scripts/precompute.py`, so a cold start reads a file instead of stepping the engine
(first paint 1.83 s, peak 241 MB, measured with psutil). They are a cache, not a source
of truth: a config-hash mismatch makes the app ignore the file and run the engine, and a
test checks the pickle against a live run.

**2026-12-06 — specific-heat transcription error corrected.** Simulation results under
stated assumptions, not field measurements. The WP7 table gave banana
3.56 kJ/(kg K), which is the pomegranate value in the same ASHRAE/UW-Madison table; the
correct value is 3.35. Papaya and okra are not in that table at all, so both are now
ESTIMATEs from Siebel's formula with USDA water content (papaya 3.79, okra 3.84), and
papaya is cross-checked against the measured pulp range 3.02-3.73 kJ/(kg K)
(Espinoza-Guevara et al. 2010). This is a data-entry fix, not a result-driven change:
no target, threshold or other parameter moved, and the entire grid, the v2 arm and both
sweeps are re-run. Recorded in `PREREG_v3.md` Amendment 2; old-against-new headline
numbers in `results/v3/cp_fix_old_vs_new.csv`.
