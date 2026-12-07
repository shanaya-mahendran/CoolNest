# CoolNest v4 — pre-registration (written before any v4 run)

**Simulation results under stated assumptions, not field measurements.** v4 is a design iteration written **after** the v3 results were seen. It does not replace v3: `results/v3/` is read-only for v4 and every v3 number remains the headline.

## Original targets (unchanged)

| ID | Target | Source |
| --- | --- | --- |
| H1 | P4 spoilage in A ≥25% below P0s | Round 1 target, unchanged |
| H2a | P4 cost/t in B ≥5% below P0s | Round 1 target, unchanged |
| H2b | P4 cost/t in B-stress ≥10% below P0s | Round 1 target, unchanged |
| H3 | P4 peak share in B ≥30% below P0s | Round 1 target, unchanged |
| H4 | P4 out-of-band never above P0s, all scenarios | Round 1 guardrail, unchanged |
| H-F1 | F: P4 out-of-band ≤ P0s, P0f and P4nv | Round 1, unchanged |
| H-F2 | Detection ≥90/90/70% within 1 h; <1 false alarm per zone-week | Round 1, unchanged |
| H-F3 | F: P4 spoilage ≤ P0s | Round 1, unchanged |
| H-G1 | G: P4 spoilage ≤ P0s and life estimate closer | Round 1, unchanged |
| H-6 | B-stress: P4 out-of-band ≤ P0s at the 0.3 °C ceiling | Round 1, unchanged |

No target, threshold or pre-registered parameter is changed. `results/v3/` is never rewritten.

## Changes, reasons (not based on v3 outcomes), and flags

1. **Oracle loss (metric only).** Define oracle loss as spoilage when every batch is held at its crop's band floor from arrival, with the same arrivals and orders and FEFO dispatch; this is the demand-limited floor. Report controllable loss = policy spoilage − oracle loss for every policy, and the share of P0s's controllable loss P4 removes (paired 95% CI). Shown beside the spoilage KPI, never instead of it. Reason: the existing KPI mixes demand-limited loss with temperature/life loss, so a policy cannot be credited or blamed for surplus. Flag: `v4.oracle_loss.enabled` (analysis runs only; off in the main v4 arm).
2. **Sensor rules.** Stuck rule: 4 identical consecutive readings (4 × 15 min = 1 h, matching the pre-registered detection window; at σ = 0.15 °C, 4 identical readings have probability ≈1e-14). Spike check: flag a single reading more than 5σ from the estimator, σ = 0.15 °C → 0.75 °C; under Gaussian noise the two-sided per-tick false-alarm probability is 5.7e-7, below 1e-6. Reason: the old 8-tick rule cannot detect within 1 h by construction, and the old residual rule needed 3 ticks, so single-tick spikes were missed by design. Flags: `v3.validation.stuck_run_ticks` = 4; `v4.sensor.spike_sigma` = 5.0.
3. **P5, a look-ahead cooling scheduler.** A receding-horizon scheduler: every hour it searches a 24 h plan using the thermal model, the known tariff periods and the forecast outside temperature, choosing the constant room target that minimises predicted cost while the simulated room stays inside [band floor + 0.3 °C, band ceiling − 0.3 °C], with the validation margin added while the sensor is suspect. It executes the first hour and re-plans. Reason: P4 is myopic; a plan can move cooling away from peak prices without violating the guardrail. Flag: `v4.p5.enabled`. Compare P5, P4 and P2 in B, B-stress and E only.
4. **Room bands as a rule.** Each room's band becomes the resident crops' safe-band intersection shrunk by 0.3 °C at each edge: `band_min = max(crop safe minima) + 0.3`, `band_max = min(crop safe maxima) − 0.3`. Reason: v3's bands were hand-set; this makes the margin a reproducible rule. Flag: `v4.band_rule.enabled`. No setpoint is changed.
5. **Reporting.** v3 and v4 hypothesis tables side by side with the original targets; controllable loss alongside spoilage; RESULTS.md, report, README and demo script numbers regenerated from the v4 CSVs. Every verdict change is stated.
6. **Sensitivities, fixed before running.**
   - (a) **Balanced demand:** buyer orders per crop are set to 95% of that crop's arrivals (order rate = 0.95 × arrival batch rate; order size distribution = arrival size distribution; demand mix = supply mix). Assumption: this isolates shelf-life policy from the demand mix, not a forecast of a real buyer.
   - (b) **No okra:** banana, papaya and tomato only; supply and demand mixes are renormalised so total arrivals kg/day is unchanged. Reason: okra supplies most of the surplus; this tests how much of the conclusion is an okra artefact without removing okra from the main results.
   Both are run once, scenarios A, B, C and F, policies P0s, P1, P4, 20 seeds, and reported beside the main result. `v4.sensitivity.balanced_demand`, `v4.sensitivity.no_okra`.

## How success is judged (pre-stated)

- Step 1: no threshold; the metric and its paired CI are reported as defined.
- Step 2: success only if stuck detection is ≥90% within 1 h, spike detection ≥70%, dropout stays ≥90%, and false alarms stay below 1 per zone-week. Anything else is a reported failure, not a retune.
- Step 3: P5 is adopted only if its cost per tonne is below P4 with the paired 95% CI entirely below zero in at least one of B, B-stress or E, **and** out-of-band hours do not rise. If P4 or P2 is statistically indistinguishable from P5, the simpler policy is kept and said so.
- Step 4: no pass/fail; report the change in cost, peak share and out-of-band hours.
- Step 5: every original target is judged exactly as in v3; no target moves.
- Step 6: a conclusion is reported as holding only if its sign and CI survive both sensitivities; otherwise the change is reported.

## Execution order and stop rule

Run each change once, in the order 1 → 6. If a run fails (exception, missing output, or a step's pre-stated success test fails), report it and stop; do not tune and re-run. No parameter is changed after seeing a v4 result.
