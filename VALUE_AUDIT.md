# CoolNest — value and validity audit

**Simulation results under stated assumptions, not field measurements.** `python audit.py` reads every number from `results/v3/` or `results/audit/`; sensitivity runs change one tagged value at a time.

## 1. Problem–solution fit

| Root cause | Feature | Metric | Baseline → CoolNest, diff (95% CI) |
| --- | --- | --- | --- |
| No batch shelf-life visibility | Damage + life tracking | spoilage | 0.1088 → 0.1024; -0.0064 (-0.0089 to -0.0040), -5.9% |
| FIFO dispatch ignores which batch is oldest | FEFO + urgency slotting | spoilage | 0.1088 → 0.1029; -0.0059 (-0.0082 to -0.0035), -5.4% |
| Mixed storage in one room | Compatibility filter | out-of-band h | 1,857.9625 → 62.9250; -1,795.0375 (-2,249.2816 to -1,340.7934), -96.6% |
| Fixed setpoint versus time-of-use tariff | Agent cooling + price rule | cost/t | 297.4656 → 282.3670; -15.0986 (-17.8920 to -12.3053), -5.1% |
| Sensor failures hiding a problem | Validation + estimator | out-of-band h | 29.3125 → 2.7500; -26.5625 (-35.6730 to -17.4520), -90.6% |

All five are CI-clear; the spoilage gains are small (about 0.6 pp), the guardrail gains large. The FIFO row is isolated P1 − P0s.

## 2. Components

| Component | A spoilage (pp) | A out-of-band | B cost/t | F out-of-band | Stage changes (A) |
| --- | --- | --- | --- | --- | --- |
| Slotting + picking (P1 − P0s) | -0.59 | 2.30 | -0.41 | 3.16 | -7 |
| Agents (P3 − P0s) | -0.05 | -62.92 | 0.25 | -166.61 | 608 |
| Validation (P4 − P4nv) | +0.00 | 0.00 | 0.00 | -26.56 | 0 |
| Full stack (P4 − P1f) | -0.06 | -65.22 | -1.05 | -117.30 | 615 |

The guardrail gain is the agents (P3 − P0s: −62.9 batch-h in A), not slotting (+2.3); slotting cuts spoilage 0.5–1.0 pp in A/B/C. Validation matters only in F. The full stack adds nothing measurable over P1f in A/B/C at +40 LKR/t. P4's zero out-of-band hours in A cost 1.31 kWh/t (LKR 6,852/month at 6 t/day). MVP: P4nv for compliance, P1f for spoilage.

## 3. Robustness

Twelve factors at ±25/50% (specific heat ±15%, q10 1.5/3.0), P4 against P0s, 10 seeds; ROBUST = no sign flip and no 95% interval crossing zero.

**Robust:** cost_per_tonne_lkr in A, kwh_per_tonne in A, kwh_per_tonne in B. **Fragile:** spoilage_rate in A, batch_hours_out_band in A, spoilage_rate in B, batch_hours_out_band in B, cost_per_tonne_lkr in B.

Spoilage never flips sign but its interval crosses zero at 2 of 34 levels in A and 2 of 32 in B; out-of-band in B sits at zero. **arrival** moves spoilage most (1.7 pp), **ua** cost most (87 LKR/t). Calibrations match 5/10/15% within 0.2 pp; 25% is unreachable (P0 spoilage saturates at 23.8%).

P0s peaks 14.71/14.69/15.10/14.75 °C and out-of-band 67/70/73/46 batch-h for A/C/D/E; means 11.70/11.58/11.70/11.73 °C.


**D and E.** D adds 0.38 °C peak and 5.8 batch-h, absorbed by the 8 h constant. E is hotter yet has fewer hours: all exposure is zone 1 (okra), where extra compressor duty shortens the tail. Staged events are zero; an 8 h outage is untested.

**P0s as baseline.** 62.9 against 1,858.0 batch-h versus mixed storage, at similar spoilage (10.9% against 11.4%).

| Spoilage split (A, 5 seeds, kg) | Banana | Papaya | Tomato | Okra | Demand-limited | Total |
| --- | --- | --- | --- | --- | --- | --- |
| P0 | 7,319 | 6,627 | 4,166 | 2,459 | 20,139 | 40,710 |
| P1f | 6,377 | 6,422 | 3,341 | 2,459 | 20,139 | 38,737 |
| P3 | 7,319 | 6,369 | 4,166 | 2,459 | 20,139 | 40,452 |
| P4 | 6,128 | 6,422 | 3,341 | 2,459 | 20,139 | 38,488 |

Okra: 20,139 of 22,598 kg is surplus; P1f removes 942 kg banana and 825 kg tomato, P4 249 kg more; the rest is demand.

## 4. The money

Measured A reduction **5.9%** (95% CI 3.7%–8.1%); LKR 150,000 capex and 15,000/month (brief ASSUMPTIONs). Energy is excluded and P4 uses more (about LKR 6,852/month at 6 t/day). Out-of-band is not monetised.

| t/day | Price LKR/kg | Loss | Saving LKR/month (CI) | Net LKR/month | Payback months |
| --- | --- | --- | --- | --- | --- |
| 1 | 200 | 10% | 22,232–48,893 | 20,563 | 7.3 |
| 5 | 100 | 5% | 27,791–61,117 | 29,454 | 5.1 |
| 5 | 200 | 10% | 111,162–244,466 | 162,814 | 0.9 |
| 10 | 200 | 10% | 222,325–488,933 | 340,629 | 0.4 |

Break-even at 5% loss and LKR 100/kg is **1.7 t/day**; 1 t/day loses LKR 6,109/month. At the 3.7% CI bound every break-even is 1.6× higher. Full grid: `results/audit/money.csv`.

## 5. What a pilot would need

Paired design, 5% significance, 80% power, σ = 0.0052. The measured 5.9% needs **6 two-week pairs ≈ 12 weeks** (≈1,400 batches at 5 t/day); 25% needs 1 pair. MDE at 5 t/day: 9.4% (4 weeks), 5.4% (12).

**Go/no-go, pre-stated.** Go if at 12 weeks the paired reduction is at least 10% relative with a 95% interval excluding zero and out-of-band hours do not rise. Stop if the interval includes zero, if energy rises more than 5% without a compliance gain, or if the effect is below the 4-week MDE.

## 6. Skeptical review

**Rubric:** Problem understanding 8/10, Technical approach 11/15, Working prototype 25/30, Testing vs baseline 12/20, Nature-inspired design 5/10, Feasibility and KPIs 6/10, Integrity and clarity 4/5; total 71/100.

Two failure modes separated, no field data; P4 bundles components. 12 pages, live faults, no deployment URL; strong own baseline; P3h matches P3; payback under a year for most of the grid, KPIs fail.


**Weakest.** (1) Value: 2/10 pass, ~6% gain. (2) Attribution: the report credits slotting; it is the agents. (3) Integrity: the shipped occupancy sweep scales an unused `arrivals.kg_per_day`; corrected, 4 distinct cost values.

> "Crop-aware slotting cuts time outside the safe band..." — `DEMO_SCRIPT.md`. Isolated slotting is +2.3 batch-h in A (worse).

> "Tariff-aware cooling depends on how much mass is in the room..." — `DEMO_SCRIPT.md`, report §5. The sweep never changes stored mass, so it does not test the claim.

**Fixes under two hours.** Scale batch count and re-run the occupancy sweep; rewrite both claims; add a P1f-vs-P4 table; quote the CI in the demo.

## 7. Verdict

1. **Supported.** Validation where sensors fail (F: −26.6 batch-h; dropout 60/60); agent cooling holds the band (zero hours in A against 62.9 for P0s); FEFO gives a small spoilage cut.

2. **Not supported.** A 25% spoilage cut (H1), a 5% cost saving (H2a), a tariff peak-share cut (H3), slotting as the guardrail gain. The specific-heat fix changes no verdict.

3. **MVP and value.** P4nv for compliance, P1f for spoilage, validation only where probes fail. The value is avoided out-of-band exposure and probe-failure detection — measured, not monetised: a compliance/quality product.

4. **Say:** "Simulation results under stated assumptions, not field measurements." / "Agent cooling kept the room in band in our runs." **Avoid:** "cuts spoilage by 25%", "saves 5–10% on electricity", "crop-aware slotting is the main gain".

5. **Verdict: worth piloting with a narrower scope** — 12 weeks, two rooms, P0f + agents with probe-fault logging, judged on out-of-band hours and detection, not spoilage savings. The deciding evidence is the large baseline guardrail effect (it narrows when spoilage is extreme) and the small, borderline spoilage effect.

**Could not verify.** No field temperature, tariff or spoilage data; synthetic sensor model; baseline is the team's own P0s, not a real store; the shipped occupancy sweep does not vary occupancy; no deployed URL.

