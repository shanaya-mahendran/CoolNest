# CoolNest results — model v3

**Simulation results under stated assumptions, not field measurements.** Every number on this page is computed from the CSVs in `results/v3/` by `python run_v3.py`; none is typed in.

Config hash `1e5fde017fe9adf8`, seeds 20, 14 days, 0.25 h ticks.

## What v3 changes, and what it does not

v3 adds four things to the frozen v2 model: a sensor layer that faults (WP1), controllers that read readings instead of the truth (WP2), a validation layer with an estimator (WP3), and two structural corrections the brief asks for — a hard coast ceiling (WP6) and product thermal mass (WP7). Two new scenarios (F sensor faults, G missing records) sit on top. The frozen v2 numbers are untouched in `results/v2/`; with every v3 flag off the engine reproduces them bit-for-bit (`tests/test_v2_regression.py`).

## Hypotheses, pass or fail

| # | Hypothesis | Baseline | P4 | Target | Verdict |
| --- | --- | --- | --- | --- | --- |
| H1 | P4 spoilage in A is at least 25% below P0s | 10.9% | 10.2% | <= -25.0% | FAIL |
| H2a | P4 cost per tonne in B (base tariff) is at least 5% below P0s | 258 | 257 | <= -5.0% | FAIL |
| H2b | P4 cost per tonne in B-stress is at least 10% below P0s | 298 | 282 | <= -10.0% | FAIL |
| H3 | P4 peak-period cooling share in B is at least 30% below P0s | 17.4% | 15.5% | <= -30.0% | FAIL |
| H4 | Guardrail: P4 out-of-band batch-hours never above P0s, every scenarioworst: B-stress +0.23 batch-h | - | - | <= 0 in A-G | FAIL |
| H-F1 | In F, P4 out-of-band batch-hours are no more than P0s, P0f and P4nv (paired) vs P0 -178.26, P0f -105.41, P4nv -26.79 batch-h | 181 | 2.75 | <= all three | PASS |
| H-F2 | Detection >=90% dropout, >=90% stuck, >=70% spike; <1 false alarm per zone-week dropout 100%, stuck 0%, spike 8%, 0.62 FA/zone-week | - | 0.617 | as stated | FAIL |
| H-F3 | In F, P4 spoilage is no higher than P0s | 10.9% | 10.2% | <= 0 | PASS |
| H-G1 | In G, P4 spoilage is no higher than P0s and its life estimate is closer to truth life error P0s 1.12 h vs P4 1.44 h | 13.6% | 12.6% | <= 0 and smaller error | FAIL |
| H-6 | With the 0.3 C ceiling, P4 out-of-band batch-hours in B-stress stay at or below P0s paired +0.23 batch-h | 0.0125 | 0.237 | <= 0 | FAIL |

A FAIL is a FAIL: no threshold was moved and no parameter was tuned after the first v3 run. Thresholds were fixed in `PREREG_v3.md`.

## v2 and v3 side by side (WP6 ceiling, WP7 product mass)

| Scenario | Policy | KPI | v2 | v3 | Change |
| --- | --- | --- | --- | --- | --- |
| A | P0 | batch_hours_out_band | 66.61 | 63.79 | -4.2% |
| A | P0 | spoilage_rate | 10.86% | 10.88% | +0.2% |
| A | P0 | cost_per_tonne_lkr | 2041.96 | 2042.86 | +0.0% |
| A | P0 | peak_share | 17.21% | 17.28% | +0.4% |
| A | P2 | batch_hours_out_band | 63.84 | 45.11 | -29.3% |
| A | P2 | spoilage_rate | 10.87% | 10.86% | -0.1% |
| A | P2 | cost_per_tonne_lkr | 2039.80 | 2040.47 | +0.0% |
| A | P2 | peak_share | 16.07% | 15.99% | -0.5% |
| A | P4 | batch_hours_out_band | 0.00 | 0.00 | +nan% |
| A | P4 | spoilage_rate | 10.25% | 10.24% | -0.1% |
| A | P4 | cost_per_tonne_lkr | 2081.15 | 2081.07 | -0.0% |
| A | P4 | peak_share | 17.31% | 17.30% | -0.0% |
| B | P0 | batch_hours_out_band | 6.51 | 0.01 | -99.8% |
| B | P0 | spoilage_rate | 5.04% | 4.98% | -1.3% |
| B | P0 | cost_per_tonne_lkr | 257.64 | 258.36 | +0.3% |
| B | P0 | peak_share | 17.18% | 17.40% | +1.3% |
| B | P2 | batch_hours_out_band | 100.19 | 1.40 | -98.6% |
| B | P2 | spoilage_rate | 5.05% | 4.98% | -1.5% |
| B | P2 | cost_per_tonne_lkr | 254.69 | 253.44 | -0.5% |
| B | P2 | peak_share | 16.07% | 15.51% | -3.4% |
| B | P4 | batch_hours_out_band | 0.00 | 0.00 | +nan% |
| B | P4 | spoilage_rate | 3.89% | 3.86% | -0.9% |
| B | P4 | cost_per_tonne_lkr | 259.79 | 256.84 | -1.1% |
| B | P4 | peak_share | 16.23% | 15.50% | -4.5% |
| B-stress | P0 | batch_hours_out_band | 6.51 | 0.01 | -99.8% |
| B-stress | P0 | spoilage_rate | 5.04% | 4.98% | -1.3% |
| B-stress | P0 | cost_per_tonne_lkr | 296.28 | 297.60 | +0.4% |
| B-stress | P0 | peak_share | 17.18% | 17.40% | +1.3% |
| B-stress | P2 | batch_hours_out_band | 100.19 | 1.40 | -98.6% |
| B-stress | P2 | spoilage_rate | 5.05% | 4.98% | -1.5% |
| B-stress | P2 | cost_per_tonne_lkr | 290.70 | 288.31 | -0.8% |
| B-stress | P2 | peak_share | 16.07% | 15.51% | -3.4% |
| B-stress | P4 | batch_hours_out_band | 13.99 | 0.24 | -98.3% |
| B-stress | P4 | spoilage_rate | 3.89% | 3.88% | -0.3% |
| B-stress | P4 | cost_per_tonne_lkr | 292.25 | 282.36 | -3.4% |
| B-stress | P4 | peak_share | 15.35% | 13.60% | -11.4% |

The v2 numbers are recomputed with the v2 flags off, not copied from `results/v2/`, and the regression test proves the two agree.

### Why the naive baseline moved too: P0 v2 against v3

P0 is the safety-checked baseline, and its controller never reads the coast ceiling (`cool_fixed_setpoint` uses only the band floor and a hysteretic thermostat), so WP6 cannot explain P0's out-of-band hours. The engine-wide change is WP7, the product's own heat capacity, `C = C_room + sum(kg * c_p)`, which applies to every policy by design and by pre-registration. A diagnostic on the same 20 seeds of B isolates it, with everything else identical:

| B, P0, 20 seeds | Out-of-band batch-h |
| --- | --- |
| product thermal mass off (v2 physics) | 6.513 |
| product thermal mass on (shipped v3) | 0.013 |

P0 in B went from 6.51 to 0.01 because the room now warms more slowly with produce standing in it, not because a control rule changed. In A the same switch moves P0 only from 66.61 to 63.79, because A's excursions are long rather than marginal.

## Scenario F: sensor faults

**Detection (P4's validation layer).** Detection = a flag within 1.0 h of a ground-truth fault start.

| Fault | Faults | Detected | Rate | Median latency (h) |
| --- | --- | --- | --- | --- |
| dropout | 60 | 60 | 100% | 0.12 |
| stuck | 60 | 0 | 0% | nan |
| spike | 60 | 5 | 8% | 0.61 |

False alarms: **0.62 per zone-week** (flags with no ground-truth fault on that zone within +/-1 h).

The stuck rule needs 8 identical readings (2.0 h at a 0.25 h tick), so it cannot report inside a 1 h window by construction; the pre-registration records that conflict. A single-tick 1.0 C spike sits at the rate bound and below the 1.5 C residual limit, so it is mostly invisible to these checks — that is the measured result, not a tuning opportunity.

| Policy | Out-of-band batch-h | Spoilage | kWh/t | Overrides |
| --- | --- | --- | --- | --- |
| P0 | 181.0 | 10.9% | 70.1 | 305 |
| P0f | 108.2 | 10.9% | 70.4 | 309 |
| P4nv | 29.5 | 10.2% | 71.9 | 28 |
| P4 | 2.8 | 10.2% | 72.0 | 27 |

## Scenario G: missing stock records

| Policy | Spoilage | of which after arrival | Life error (h) | kWh/t |
| --- | --- | --- | --- | --- |
| P0 | 13.6% | 13.4% | 1.12 | 70.6 |
| P0f | 13.6% | 13.4% | 1.12 | 70.6 |
| P4nv | 12.7% | 12.4% | 1.08 | 71.9 |
| P4 | 12.6% | 12.3% | 1.44 | 72.1 |

Under the calibrated 0.25x life scale a 0-24 h harvest delay is a large fraction of a crop's life, so a share of G's receipts arrive at damage 1 and spoil on receipt. The second column separates that from spoilage that happens while stored, which is the part the policies can influence.

## Every scenario, every policy

| Scenario | Policy | Out-of-band batch-h | Spoilage | kWh/t | LKR/t | Peak share | Overrides |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | P0m | 1858.1 | 11.4% | 69.9 | 2028 | 17.3% | 80 |
| A | P0 | 63.8 | 10.9% | 70.4 | 2043 | 17.3% | 274 |
| A | P0f | 63.8 | 10.9% | 70.4 | 2043 | 17.3% | 274 |
| A | P1 | 65.8 | 10.3% | 70.4 | 2041 | 17.3% | 269 |
| A | P2 | 45.1 | 10.9% | 70.4 | 2040 | 16.0% | 344 |
| A | P3 | 0.0 | 10.8% | 71.8 | 2083 | 17.3% | 29 |
| A | P3h | 0.0 | 10.8% | 71.1 | 2063 | 17.3% | 39 |
| A | P4 | 0.0 | 10.2% | 71.8 | 2081 | 17.3% | 26 |
| A | P4nv | 0.0 | 10.2% | 71.8 | 2081 | 17.3% | 26 |
| B | P0m | 0.0 | 5.0% | 9.7 | 258 | 17.4% | 18 |
| B | P0 | 0.0 | 5.0% | 9.7 | 258 | 17.4% | 18 |
| B | P0f | 0.0 | 5.0% | 9.7 | 258 | 17.4% | 18 |
| B | P1 | 0.0 | 3.9% | 9.7 | 258 | 17.4% | 14 |
| B | P2 | 1.4 | 5.0% | 9.7 | 253 | 15.5% | 44 |
| B | P3 | 0.0 | 4.9% | 10.0 | 259 | 15.8% | 10 |
| B | P3h | 0.0 | 5.0% | 9.9 | 256 | 15.7% | 16 |
| B | P4 | 0.0 | 3.9% | 9.9 | 257 | 15.5% | 8 |
| B | P4nv | 0.0 | 3.9% | 9.9 | 257 | 15.5% | 8 |
| B-stress | P0m | 0.0 | 5.0% | 9.7 | 298 | 17.4% | 18 |
| B-stress | P0 | 0.0 | 5.0% | 9.7 | 298 | 17.4% | 18 |
| B-stress | P0f | 0.0 | 5.0% | 9.7 | 298 | 17.4% | 18 |
| B-stress | P1 | 0.0 | 3.9% | 9.7 | 297 | 17.4% | 14 |
| B-stress | P2 | 1.4 | 5.0% | 9.7 | 288 | 15.5% | 44 |
| B-stress | P3 | 0.2 | 5.0% | 9.9 | 286 | 14.1% | 47 |
| B-stress | P3h | 16.4 | 5.0% | 9.8 | 284 | 14.1% | 56 |
| B-stress | P4 | 0.2 | 3.9% | 9.8 | 282 | 13.6% | 45 |
| B-stress | P4nv | 0.2 | 3.9% | 9.8 | 282 | 13.6% | 45 |
| C | P0m | 3723.1 | 22.6% | 57.6 | 1670 | 17.3% | 49 |
| C | P0 | 68.2 | 21.8% | 58.9 | 1707 | 17.2% | 252 |
| C | P0f | 68.2 | 21.8% | 58.9 | 1707 | 17.2% | 252 |
| C | P1 | 69.8 | 20.7% | 58.7 | 1703 | 17.3% | 246 |
| C | P2 | 47.8 | 21.8% | 58.8 | 1705 | 16.1% | 294 |
| C | P3 | 0.0 | 21.7% | 59.9 | 1737 | 17.3% | 39 |
| C | P3h | 0.0 | 21.7% | 59.4 | 1723 | 17.3% | 47 |
| C | P4 | 0.0 | 20.6% | 59.7 | 1733 | 17.3% | 36 |
| C | P4nv | 0.0 | 20.6% | 59.7 | 1733 | 17.3% | 36 |
| D | P0m | 1858.6 | 11.4% | 69.9 | 2027 | 17.2% | 88 |
| D | P0 | 68.7 | 10.9% | 70.4 | 2042 | 17.1% | 285 |
| D | P0f | 68.7 | 10.9% | 70.4 | 2042 | 17.1% | 285 |
| D | P1 | 70.3 | 10.3% | 70.3 | 2040 | 17.1% | 280 |
| D | P2 | 49.7 | 10.9% | 70.4 | 2040 | 16.0% | 346 |
| D | P3 | 5.1 | 10.8% | 71.8 | 2081 | 17.1% | 44 |
| D | P3h | 4.9 | 10.8% | 71.1 | 2061 | 17.2% | 54 |
| D | P4 | 5.2 | 10.2% | 71.7 | 2079 | 17.1% | 40 |
| D | P4nv | 5.2 | 10.2% | 71.7 | 2079 | 17.1% | 40 |
| E | P0m | 1939.8 | 11.4% | 95.1 | 2758 | 17.1% | 73 |
| E | P0 | 47.1 | 10.9% | 97.6 | 2830 | 17.2% | 239 |
| E | P0f | 47.1 | 10.9% | 97.6 | 2830 | 17.2% | 239 |
| E | P1 | 49.4 | 10.3% | 97.5 | 2828 | 17.1% | 236 |
| E | P2 | 54.4 | 10.9% | 97.4 | 2823 | 15.9% | 266 |
| E | P3 | 0.0 | 10.9% | 98.7 | 2864 | 17.2% | 30 |
| E | P3h | 0.0 | 10.9% | 98.0 | 2842 | 17.3% | 82 |
| E | P4 | 0.0 | 10.3% | 98.7 | 2863 | 17.2% | 27 |
| E | P4nv | 0.0 | 10.3% | 98.7 | 2863 | 17.2% | 27 |
| F | P0m | 1877.7 | 11.4% | 69.7 | 2022 | 17.4% | 108 |
| F | P0 | 181.0 | 10.9% | 70.1 | 2032 | 17.4% | 305 |
| F | P0f | 108.2 | 10.9% | 70.4 | 2043 | 17.4% | 309 |
| F | P1 | 188.5 | 10.3% | 70.0 | 2029 | 17.4% | 304 |
| F | P2 | 169.0 | 10.9% | 70.1 | 2031 | 16.2% | 338 |
| F | P3 | 22.1 | 10.8% | 72.0 | 2088 | 17.4% | 32 |
| F | P3h | 83.0 | 10.9% | 70.9 | 2057 | 17.3% | 103 |
| F | P4 | 2.8 | 10.2% | 72.0 | 2087 | 17.4% | 27 |
| F | P4nv | 29.5 | 10.2% | 71.9 | 2085 | 17.4% | 28 |
| G | P0m | 1141.9 | 13.9% | 70.1 | 2031 | 17.2% | 107 |
| G | P0 | 33.2 | 13.6% | 70.6 | 2049 | 17.3% | 291 |
| G | P0f | 33.2 | 13.6% | 70.6 | 2049 | 17.3% | 291 |
| G | P1 | 36.2 | 12.8% | 70.5 | 2046 | 17.3% | 290 |
| G | P2 | 23.0 | 13.6% | 70.6 | 2047 | 16.1% | 352 |
| G | P3 | 0.0 | 13.4% | 72.0 | 2087 | 17.3% | 35 |
| G | P3h | 0.0 | 13.5% | 71.3 | 2066 | 17.3% | 48 |
| G | P4 | 0.0 | 12.6% | 72.1 | 2091 | 17.3% | 34 |
| G | P4nv | 0.0 | 12.7% | 71.9 | 2084 | 17.3% | 34 |

## WP7 guard: does the tariff benefit depend on stored mass?

| Occupancy | Product mass | Policy | LKR/t | kWh/t |
| --- | --- | --- | --- | --- |
| lean (half throughput) | off | P0 | 299.0 | 9.8 |
| lean (half throughput) | off | P2 | 293.1 | 9.8 |
| lean (half throughput) | off | P4 | 295.8 | 10.0 |
| lean (half throughput) | on | P0 | 300.5 | 9.8 |
| lean (half throughput) | on | P2 | 289.7 | 9.8 |
| lean (half throughput) | on | P4 | 284.7 | 10.0 |
| full (shipped default) | off | P0 | 299.0 | 9.8 |
| full (shipped default) | off | P2 | 293.1 | 9.8 |
| full (shipped default) | off | P4 | 295.8 | 10.0 |
| full (shipped default) | on | P0 | 300.5 | 9.8 |
| full (shipped default) | on | P2 | 289.7 | 9.8 |
| full (shipped default) | on | P4 | 284.7 | 10.0 |

The room's heat capacity is the v2 value plus the produce in it, so the v2 number is the empty-room lower bound. Any benefit of tariff-aware coasting has to survive the lean-stock row to be worth claiming.

## What would have to be true: thermal mass against the tariff ratio

Scenario B, sensitivity only (never a shipped default): the room's thermal capacity x{1,2,4,8} against peak price ratios 1:1.2:0.5, 1:2:0.5 and 1:3:0.5, P0s / P2 / P4.

| Capacity | Tau (h) | Peak ratio | P0s LKR/t | P2 LKR/t | P4 LKR/t |
| --- | --- | --- | --- | --- | --- |
| x1 | 8.0 | 1:1.2:0.5 | 258 | 253 | 257 |
| x1 | 8.0 | 1:2:0.5 | 298 | 288 | 282 |
| x1 | 8.0 | 1:3:0.5 | 347 | 332 | 317 |
| x2 | 16.0 | 1:1.2:0.5 | 259 | 252 | 255 |
| x2 | 16.0 | 1:2:0.5 | 298 | 285 | 276 |
| x2 | 16.0 | 1:3:0.5 | 347 | 327 | 308 |
| x4 | 32.0 | 1:1.2:0.5 | 258 | 248 | 250 |
| x4 | 32.0 | 1:2:0.5 | 298 | 279 | 267 |
| x4 | 32.0 | 1:3:0.5 | 348 | 317 | 290 |
| x8 | 64.0 | 1:1.2:0.5 | 258 | 240 | 244 |
| x8 | 64.0 | 1:2:0.5 | 297 | 267 | 259 |
| x8 | 64.0 | 1:3:0.5 | 347 | 300 | 261 |

## Deviations and limitations

- Scenario F was redefined by the brief (v2 F was combined stress). The v2 F numbers stay in `results/v2/` under their old definition; C, E and B-stress still cover the stress ingredients separately.
- The sensor model is synthetic: Gaussian noise plus three scripted fault types, no drift, offset or probe condensation.
- The estimator uses the expected door load, because a controller cannot see a door opening before it happens.
- Detection is measured against ground truth a real plant would not have.
- G's operator correction is scripted, and with the model's turnover most flagged batches leave before the 24 h correction lands, so that mechanism touches very few batches.
- The validation layer's rate check uses the larger of the derived physical bound and the brief's 1.0 C/tick, because a derived bound applied to a noisy reading flags ordinary noise.

