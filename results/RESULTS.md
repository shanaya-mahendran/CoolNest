# CoolNest results (generated)

Every number below is generated from `results/summary.csv`, `results/crop_breakdown.csv`, `results/sensitivity.csv` and `results/ablation.csv` by `python experiments.py`. Simulation results under stated assumptions, not field measurements. v1 is the Q10 model (chilling flag off); v2 adds the chilling-injury multiplier (flag on) and changes nothing else.

Config hash: `dced587424142850`. 
Seeds 1–20, 14 days, 0.25 h ticks.

## Hypotheses, pass or fail (P4 against P0s, v2 model)

| # | Hypothesis | P0s | P4 | Change | Target | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Spoilage rate, scenario A | 10.9% | 10.2% | -5.6% | at least 25% lower | FAIL |
| 2a | Cost per tonne, B base tariff | 258 | 260 | +0.8% | at least 5% lower | FAIL |
| 2b | Cost per tonne, B stress tariff | 296 | 292 | -1.4% | at least 10% lower | FAIL |
| 3 | Peak-period cooling share, B | 17.2% | 16.2% | -5.5% | at least 30% lower | FAIL |
| 4 | Guardrail: out-of-band batch-hours, every scenario | worst case scenario B-stress | +7.48 batch-h | must not exceed P0s | FAIL |

**kWh and cost are shown separately.** In scenario B the energy change is -2.3% (base) and -1.8% (stress), while the cost change is reported in the table above: pre-cooling can raise kWh and still cut cost when the peak price is high. A FAIL is a FAIL: no target was moved and no parameter was tuned to hide one.

## Per-scenario tables (v1 = no chilling term, v2 = chilling term on)

### Scenario A representative warehouse (flat tariff)

| Policy | Spoiled % v1 | Spoiled % v2 | Out-of-band batch-h v1 | v2 | kWh/t v1 | v2 | LKR/t v1 | v2 | Peak share % v1 | v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0m mixed storage | 11.4 | 11.4 | 1854.5 | 1853.2 | 69.9 | 69.9 | 2026 | 2026 | 17.2 | 17.2 |
| P0s safety-checked baseline | 10.9 | 10.9 | 66.6 | 66.6 | 70.4 | 70.4 | 2042 | 2042 | 17.2 | 17.2 |
| P1 rules | 10.3 | 10.3 | 68.9 | 68.9 | 70.3 | 70.3 | 2040 | 2040 | 17.2 | 17.2 |
| P2 price rule | 10.9 | 10.9 | 63.8 | 63.8 | 70.3 | 70.3 | 2040 | 2040 | 16.1 | 16.1 |
| P3 zone agents | 10.8 | 10.8 | 0.0 | 0.0 | 71.8 | 71.8 | 2082 | 2082 | 17.3 | 17.3 |
| P3h ablation | 10.9 | 10.9 | 0.0 | 0.0 | 71.0 | 71.0 | 2059 | 2059 | 17.3 | 17.3 |
| P4 CoolNest | 10.2 | 10.2 | 0.0 | 0.0 | 71.8 | 71.8 | 2081 | 2081 | 17.3 | 17.3 |

### Scenario B small shared room (base tariff)

| Policy | Spoiled % v1 | Spoiled % v2 | Out-of-band batch-h v1 | v2 | kWh/t v1 | v2 | LKR/t v1 | v2 | Peak share % v1 | v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0m mixed storage | 5.0 | 5.0 | 6.5 | 6.5 | 9.7 | 9.7 | 258 | 258 | 17.2 | 17.2 |
| P0s safety-checked baseline | 5.0 | 5.0 | 6.5 | 6.5 | 9.7 | 9.7 | 258 | 258 | 17.2 | 17.2 |
| P1 rules | 4.0 | 4.0 | 8.5 | 8.5 | 9.7 | 9.7 | 257 | 257 | 17.2 | 17.2 |
| P2 price rule | 5.1 | 5.1 | 100.2 | 100.2 | 9.7 | 9.7 | 255 | 255 | 16.1 | 16.1 |
| P3 zone agents | 5.0 | 5.0 | 0.0 | 0.0 | 9.9 | 9.9 | 260 | 260 | 16.3 | 16.3 |
| P3h ablation | 5.0 | 5.0 | 3.3 | 3.3 | 9.9 | 9.9 | 258 | 258 | 16.3 | 16.3 |
| P4 CoolNest | 3.9 | 3.9 | 0.0 | 0.0 | 9.9 | 9.9 | 260 | 260 | 16.2 | 16.2 |

### Scenario C demand peak (arrivals doubled three days)

| Policy | Spoiled % v1 | Spoiled % v2 | Out-of-band batch-h v1 | v2 | kWh/t v1 | v2 | LKR/t v1 | v2 | Peak share % v1 | v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0m mixed storage | 22.7 | 22.7 | 3698.0 | 3696.5 | 57.5 | 57.5 | 1667 | 1667 | 17.2 | 17.2 |
| P0s safety-checked baseline | 21.8 | 21.8 | 78.6 | 78.6 | 58.8 | 58.8 | 1704 | 1704 | 17.1 | 17.1 |
| P1 rules | 20.7 | 20.7 | 78.0 | 78.0 | 58.6 | 58.6 | 1700 | 1700 | 17.2 | 17.2 |
| P2 price rule | 21.8 | 21.8 | 74.5 | 74.5 | 58.7 | 58.7 | 1704 | 1704 | 16.3 | 16.3 |
| P3 zone agents | 21.7 | 21.7 | 0.0 | 0.0 | 59.8 | 59.8 | 1735 | 1735 | 17.2 | 17.2 |
| P3h ablation | 21.8 | 21.8 | 0.0 | 0.0 | 59.3 | 59.3 | 1719 | 1719 | 17.3 | 17.3 |
| P4 CoolNest | 20.6 | 20.6 | 0.0 | 0.0 | 59.7 | 59.7 | 1731 | 1731 | 17.2 | 17.2 |

### Scenario F combined stress (C + hot spell + stress tariff)

| Policy | Spoiled % v1 | Spoiled % v2 | Out-of-band batch-h v1 | v2 | kWh/t v1 | v2 | LKR/t v1 | v2 | Peak share % v1 | v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0m mixed storage | 22.8 | 22.8 | 3920.7 | 3920.6 | 77.6 | 77.6 | 2371 | 2371 | 17.1 | 17.1 |
| P0s safety-checked baseline | 21.9 | 21.9 | 57.0 | 57.0 | 80.6 | 80.6 | 2468 | 2468 | 17.2 | 17.2 |
| P1 rules | 20.7 | 20.7 | 56.8 | 56.8 | 80.6 | 80.6 | 2466 | 2466 | 17.2 | 17.2 |
| P2 price rule | 21.9 | 21.9 | 167.9 | 167.9 | 80.5 | 80.5 | 2428 | 2428 | 16.2 | 16.2 |
| P3 zone agents | 21.8 | 21.8 | 6.1 | 6.1 | 81.9 | 81.9 | 2443 | 2443 | 15.7 | 15.7 |
| P3h ablation | 21.8 | 21.8 | 288.0 | 288.0 | 81.4 | 81.4 | 2424 | 2424 | 15.7 | 15.7 |
| P4 CoolNest | 20.7 | 20.7 | 6.0 | 6.0 | 81.9 | 81.9 | 2439 | 2439 | 15.7 | 15.7 |

## Chilling term: v1 against v2

33 of 392 mean values differ between v1 and v2. A crop below its chilling threshold loses life faster in v2, which is why a room is never driven below that threshold in the shipped design.

## Crop-level loss in scenario A (why okra loses about 45%)

| Crop | Supply share | Demand share | Receipts kg/day | Orders kg/day | Spoiled % P0 | Spoiled % P4 |
| --- | --- | --- | --- | --- | --- | --- |
| banana | 30% | 30% | 1800 | 1620 | 7.4 | 6.2 |
| papaya | 25% | 25% | 1500 | 1350 | 11.2 | 11.0 |
| tomato | 30% | 35% | 1800 | 1890 | 2.6 | 2.0 |
| okra | 15% | 10% | 900 | 540 | 34.3 | 34.1 |

Okra receives 900 kg/day but only 540 kg/day is ordered, so 40% of every okra kg arrives with no buyer. That surplus is what spoils: the lost share is the surplus share (40% of receipts) plus the backlog that spoils while it waits. Okra's reference life at 9 °C is 36 h after calibration, so no ordering rule can sell stock that no buyer ordered. The same arithmetic explains papaya (small surplus) and tomato (demand above supply, no surplus).

**FEFO cannot beat the per-crop order volume.** FEFO chooses *which* batch ships, not *how much*: it can only move stock a buyer ordered for that crop. A crop whose demand is below its supply therefore accumulates a surplus that spoils under every policy (P1 and P4 are close in scenario A), and FEFO's only gain is that the surplus that spoils is the older stock. That is why the spoilage hypothesis is judged at total level, where it still fails.

## Baselines: P0m mixed storage vs P0s safety-checked (v2)

P0m picks a random free slot in any room, ignoring crop bands, realised means and ethylene separation (mixed storage). P0s is the current safety-checked baseline: crop-aware bands, realised-mean filter, ethylene separation, but rule-based slotting. P0s is the fairer comparison for P4, because the safety override and the realised-mean filter are engine-wide rules that P4 also operates under: comparing against P0m conflates the policy's contribution with the safety filter, which P0m never had.

| Scenario | Spoiled % P0m | Spoiled % P0s | Spoiled % P4 | LKR/t P0m | LKR/t P0s | LKR/t P4 | Peak % P0m | Peak % P0s | Peak % P4 | Out-of-band h P0m | P0s | P4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 11.4 | 10.9 | 10.2 | 2026 | 2042 | 2081 | 17.2 | 17.2 | 17.3 | 1853.2 | 66.6 | 0.0 |
| B | 5.0 | 5.0 | 3.9 | 258 | 258 | 260 | 17.2 | 17.2 | 16.2 | 6.5 | 6.5 | 0.0 |
| C | 22.7 | 21.8 | 20.6 | 1667 | 1704 | 1731 | 17.2 | 17.1 | 17.2 | 3696.5 | 78.6 | 0.0 |
| F | 22.8 | 21.9 | 20.7 | 2371 | 2468 | 2439 | 17.1 | 17.2 | 15.7 | 3920.6 | 57.0 | 6.0 |

## Sensitivity (Q10 x thermal time constant, scenario B)

Mean spoilage rate (%) for P4, by Q10 and time constant multiplier:

| Q10 | tau x | base tariff | stress tariff |
| --- | --- | --- | --- |
| 1.5 | 0.5 | 3.3 | 3.3 |
| 1.5 | 1.0 | 3.3 | 3.3 |
| 1.5 | 2.0 | 3.3 | 3.3 |
| 2.0 | 0.5 | 3.3 | 3.3 |
| 2.0 | 1.0 | 3.2 | 3.2 |
| 2.0 | 2.0 | 3.2 | 3.2 |
| 3.0 | 0.5 | 3.2 | 3.3 |
| 3.0 | 1.0 | 3.1 | 3.1 |
| 3.0 | 2.0 | 3.0 | 3.1 |

The tariff-ratio effect is the base vs stress columns above: the same physical run under a peak price of 1.2x and 2x the day price.

## Ablation: P3 vs P3h (scenario B)

| Metric | P3 zone agents | P3h identical thresholds |
| --- | --- | --- |
| overshoot ticks | 0.0 | 1.6 |
| stage changes | 739.8 | 601.4 |
| batch hours out band | 0.0 | 3.3 |

If the two columns are about equal, the diverse thresholds add little to stability in this room, and that is reported here plainly.

## Paired differences, P4 vs P0s (per seed, v2)

Every policy runs on the same 20 seeds, so the difference is paired. Reported as mean difference with a 95% t-interval over seeds; "clear" means the interval excludes zero.

| Scenario | KPI | Mean diff (P4 - P0s) | 95% CI | Clear? |
| --- | --- | --- | --- | --- |
| A | spoilage_rate | -0.61 | [-0.86, -0.36] | yes |
| A | cost_per_tonne_lkr | +39.19 | [+35.98, +42.40] | yes |
| A | peak_share | +0.09 | [+0.02, +0.16] | yes |
| A | batch_hours_out_band | -66.61 | [-74.92, -58.30] | yes |
| B | spoilage_rate | -1.15 | [-1.54, -0.76] | yes |
| B | cost_per_tonne_lkr | +2.14 | [+1.57, +2.72] | yes |
| B | peak_share | -0.95 | [-1.08, -0.83] | yes |
| B | batch_hours_out_band | -6.51 | [-9.34, -3.69] | yes |
| C | spoilage_rate | -1.19 | [-1.48, -0.91] | yes |
| C | cost_per_tonne_lkr | +26.74 | [+24.55, +28.92] | yes |
| C | peak_share | +0.12 | [+0.04, +0.20] | yes |
| C | batch_hours_out_band | -78.62 | [-87.73, -69.52] | yes |
| F | spoilage_rate | -1.20 | [-1.49, -0.92] | yes |
| F | cost_per_tonne_lkr | -29.12 | [-32.70, -25.53] | yes |
| F | peak_share | -1.54 | [-1.62, -1.46] | yes |
| F | batch_hours_out_band | -51.00 | [-57.95, -44.05] | yes |

## Thermal check, scenario B shared room (v2)

Effective thermal capacity C = 8,640,000 J/K, UA = 300 W/K, so tau = C/UA = 8.0 h. With cooling off, heat load q_load = 120 W gives an asymptote T_inf = 30.8 C at the start of the peak, so the room drifts from the band minimum (11 C) to the band maximum (13 C) in about 0.85 h. A 4 h coast is therefore not physically possible in this model: the room reaches the band top in roughly one hour.

Measured coasting during the 4.0 h peak period: P2 coasts 1.11 h/peak on average and P4 coasts 0.12 h/peak.

## Within-crop FEFO vs FIFO (v2)

FEFO and FIFO pick a different first batch in 130426/8638257 dispatch attempts (order-ticks, not unique orders) (1.5%). The gain is small because most orders are large enough to drain several batches, so the first-batch choice rarely changes which stock spoils; FEFO's benefit is only which batch ships first.


## P4 in scenario F: which temperature the slot filter trusts

The model has no sensor-noise or sensor-fault term, so this is not a hardware test. It isolates the reading the hard filter uses: the room's measured mean temperature (the shipped rule) against the nominal setpoint (the same code with no measurement available). Same engine, same 20 seeds.

| Metric | Realised mean (shipped) | Nominal setpoint | Difference |
| --- | --- | --- | --- |
| spoilage rate (%) | 20.65 | 20.65 | +0.00 |
| cost per tonne (LKR/t) | 2,439.19 | 2,439.19 | +0.00 |
| peak-period cooling share (%) | 15.65 | 15.65 | +0.00 |
| batch-hours out of band (batch-h) | 6.03 | 6.03 | +0.00 |
| compressor stage changes (count) | 2,104.25 | 2,104.25 | +0.00 |
| safety overrides (count) | 230.45 | 230.45 | +0.00 |

All six rows agree to the printed precision. In scenario F the two readings route every arriving crop to the same room -- the measured means (about 9.3 / 11.8 / 13.8 C) and the setpoints (9.2 / 11.7 / 13.6 C) both sit inside the band of the room each crop belongs in -- so P4's F result does not depend on which reading the filter trusts. That is a statement about this room design, not a general result: where the measured mean drifts across a band edge, the two readings do disagree, which is why the filter reads the measurement by default.

## What would have to be true: thermal mass against the tariff ratio (sensitivity only)

This table is a sensitivity analysis, not a result and not a proposed change. The shipped defaults are untouched: scenario B, C = 8.64 MJ/K (tau = 8 h), base tariff 1 : 1.2 : 0.5. Only the room's thermal capacity and the peak price ratio are varied, each as a tagged override inside the same engine, on the same 20 seeds.

Cost per tonne (LKR/t) in scenario B, mean of 20 seeds:

| Thermal capacity x | tau (h) | Peak ratio | P0s | P2 | P4 | P2 - P0s | P4 - P0s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| x1 | 8 | 1:1.2:0.5 | 258 | 255 | 260 | -3 | +2 |
| x1 | 8 | 1:2:0.5 | 296 | 291 | 292 | -6 | -4 |
| x1 | 8 | 1:3:0.5 | 345 | 336 | 332 | -9 | -12 |
| x2 | 16 | 1:1.2:0.5 | 258 | 254 | 258 | -5 | -0 |
| x2 | 16 | 1:2:0.5 | 298 | 289 | 286 | -9 | -12 |
| x2 | 16 | 1:3:0.5 | 347 | 333 | 323 | -14 | -24 |
| x4 | 32 | 1:1.2:0.5 | 259 | 250 | 253 | -8 | -5 |
| x4 | 32 | 1:2:0.5 | 298 | 283 | 273 | -15 | -25 |
| x4 | 32 | 1:3:0.5 | 347 | 323 | 303 | -24 | -44 |
| x8 | 64 | 1:1.2:0.5 | 258 | 242 | 244 | -16 | -13 |
| x8 | 64 | 1:2:0.5 | 297 | 269 | 261 | -29 | -36 |
| x8 | 64 | 1:3:0.5 | 347 | 302 | 271 | -45 | -75 |

- Peak 1:1.2:0.5 (5% cost target), the single price rule (P2): meets the target at capacity x8 (tau 64 h), 242 against P0s 258 LKR/t (-6.0%).
- Peak 1:1.2:0.5 (5% cost target), CoolNest (P4): meets the target at capacity x8 (tau 64 h), 244 against P0s 258 LKR/t (-5.1%).
- Peak 1:2:0.5 (10% cost target), the single price rule (P2): beats P0s from capacity x1 (tau 8 h) but never reaches the target in the swept range (-9.6% at x8).
- Peak 1:2:0.5 (10% cost target), CoolNest (P4): meets the target at capacity x8 (tau 64 h), 261 against P0s 297 LKR/t (-12.2%).
- Peak 1:3:0.5 (10% cost target), the single price rule (P2): meets the target at capacity x8 (tau 64 h), 302 against P0s 347 LKR/t (-13.0%).
- Peak 1:3:0.5 (10% cost target), CoolNest (P4): meets the target at capacity x4 (tau 32 h), 303 against P0s 347 LKR/t (-12.6%).

**What would have to be true.** Tariff-aware cooling pays by moving energy out of the 18:30-22:30 peak, and that only works if the room holds enough cold to coast and rebuild it off-peak. In this model the shipped room coasts for about an hour per peak before it reaches its band top, so at the shipped capacity (x1, tau 8 h) no tariff-aware policy reaches its cost target at any of the three price ratios. The multipliers named above are the thermal mass that would have to be built for the tariff lever to be worth pulling; a bigger tank is also slower to respond, which is why the P0s cost moves with capacity too. This is a sensitivity statement about the model, not a recommendation to buy anything.


## What this does not show

- Every figure is simulated under stated assumptions; no field measurement is claimed.
- The crop table values are assumptions to be checked against the proposal references.
- Chilling injury is a flagged multiplier (v1 off, v2 on); where the design keeps every crop in band it never fires, and that equality is reported.
- The calibration only made the baseline plausible; absolute loss numbers are not predictions.
- Okra's loss is a demand-volume limit as much as a cold-chain one; no ordering rule can sell stock no buyer ordered.

