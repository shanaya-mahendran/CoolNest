# CoolNest — QA preparation

**Simulation results under stated assumptions, not field measurements.** Numbers below are the 20-seed v3 grid (`results/v3/*.csv`) or audit CSVs (`results/audit/*.csv`); each answer names its file.

## 1. What happens when I press Accept?

Accept does not change any temperature or KPI immediately. It stages the receipt at the engine's suggested slot and records the decision (`accept suggested slot`) in the session log. The next time the clock is stepped, the engine's slotter places it and the tick loop starts counting its life and any band exposure. Override is different: it writes the operator's slot and recomputes the receipt's predicted life at that slot's current temperature, then stores it on the next tick.

The Live Room now prints one line after either action, e.g. `effect on the run: M0001 enters zone2-r3c2 at 12.1 °C on the next tick; predicted life 214.0 h. KPIs move only when the engine steps.`

Files: `liveroom.py` (`accept` ~line 301, `override` ~line 320), `pages/7_Live_Room.py`, `sim.py` (policy slotting in the tick loop).

## 2. Target 25% versus 6% achieved

H1 asked for P4 spoilage in A at least 25% below P0s; the measured reduction is **5.9%** (95% CI 3.7–8.1%). Only **2 of 10** hypotheses pass. The gap is not a tuning failure: most loss is demand-limited, not shelf-life-limited. In the split, **20,139 of okra's 22,598 kg** (89%) is surplus stock that no policy can sell, and P1f removes only 942 kg of banana and 825 kg of tomato loss. A 25% cut would require the policy to change demand or receiving, which it does not.

Files: `results/v3/cp_fix_hypotheses.csv` (H1), `results/audit/money.csv` (reduction and CI), `results/audit/spoilage_split.csv` (surplus split), `VALUE_AUDIT.md` §3.

## 3. Why is cost worse?

In flat-tariff A, P4 spends **2,081.0 LKR/t against P0s 2,043.0 (+1.9%)**. The guardrail is bought with cooling: **+1.31 kWh/t** (70.45 → 71.76), **+607.9 compressor stage changes**, and overrides fall from **274 to 26**. There is no tariff arbitrage in A to offset that. Cost only improves where the tariff varies: B **258.31 → 256.85 LKR/t (−0.6%)** and B-stress **297.47 → 282.37 (−5.1%)**. Energy alone is about **LKR 6,852/month** more at 6 t/day in A.

Files: `results/v3/summary.csv` (cost/t, kWh/t, overrides, stage_changes), `results/audit/decomposition.csv` (A cost +38.07, stages +607.85), `results/audit/energy_price.csv` (+1.31 kWh/t, CI 1.20–1.43).

## 4. What does the Fault Demo prove, given perfect sensors elsewhere?

It proves the **logic**, not real sensor reliability. F is the only scenario with noise and faults (0.15 °C noise; one dropout, stuck reading and spike per zone). On the same exogenous run, out-of-band batch-hours are **P0 188.79, P0f 113.41, P4nv 29.31, P4 2.75**. Validation detects **60/60 dropouts**, **0/60 stuck readings**, **5/60 spikes**, with **0.66 false alarms per zone-week**. Stuck and spike fail their 90%/70% targets because the rules need 2.0 h of identical readings and a 1.0 °C spike sits at the rate bound. Scenarios A–E cannot test any of this: their readings are perfect (noise 0).

Files: `results/v3/summary.csv` (F rows), `results/v3/paired.csv` (F vs P0/P0f/P4nv), `results/v3/detection.csv` (rates and false alarms), `pages/11_Fault_Demo.py`.

## 5. What if life_scale is wrong?

The frozen default is **0.25**. Moving it ±25%/±50% keeps the sign of the A spoilage difference but changes its size: **−0.40 pp at ×0.5, −0.77 at ×0.75, −0.99 at ×1.25, −0.89 at ×1.5**, against **−0.65 pp** at the default; all four intervals exclude zero. A out-of-band moves from **−35.5 to −80.7 batch-h** against **−67.0** at the default. Calibrations that target P0 spoilage of 5%, 10% and 15% are matched within 0.2 pp; **25% is unreachable** — P0 spoilage saturates at **23.8%** even at life_scale 0.001, so the 25% row bounds the range rather than matching it. Conclusion: the direction is robust; the magnitude is not precise.

Files: `results/audit/tornado.csv` (factor `life`), `results/audit/calibration.csv`, `results/audit/robustness.csv`, `config.yaml` (`life.life_scale`).

## 6. Are the safety overrides tuned or unstable?

They are fixed rules from the proposal, not tuned: all stages run when a batch's believed damage exceeds **0.9** or a zone is within **0.3 °C** of its band top (`thermal.override_damage`, `override_band_margin_c`, both SOURCE). They fire often in the weak baseline: in A, **P0s 274 ticks (20.4% of 1,344)** versus **P4 26 (2.0%)**; in B, **18.2 (1.4%)** versus **8.5 (0.6%)**. The high P0 rate is a symptom of the room sitting near its band top, not of a tuned threshold. P4's tighter control cuts firing by about 90%, but that is a consequence of the agent policy, not a change to the rule.

Files: `agents.py` (`safety_override`), `config.yaml` (`thermal.override_*`), `results/v3/summary.csv` (`overrides`; ticks = 14 days × 24 / 0.25 h = 1,344).

## 7. Why does zone 3 sit at its band floor?

Zone 3 is the warm banana room: band **13.1–15.0 °C**, setpoint **13.6 °C** (`config.yaml`, `zones.A.zone3`). Its floor is **13.1 °C**, deliberately above banana's 13.0 °C chilling limit; the controller's hard floor clamps any cooling pulse there (`thermal.hard_floor_c`, `sim.py`). In the seed-1 A run it averages **13.87 °C (P0)** and **13.61 °C (P4)**, ranging 13.1–14.74; the dashboard's final snapshot reads **13.11 °C** because the last cooling pulse ended on the clamp, not because the room sat there all run (23 P0 ticks and 8 P4 ticks at 13.1). It is the intended floor, not a fault.

Files: `config.yaml` (`zones.A.zone3`), `thermal.py`, `sim.py`; run values from the dashboard (scenario A, seed 1).

## 8. Why do 8 of 10 hypotheses fail?

They set ambitious directional targets against a strong P0s baseline, and the policy is not allowed to change demand:

| # | Target | Measured | Verdict |
| --- | --- | --- | --- |
| H1 | P4 spoilage in A ≥25% below P0s | −5.9% | FAIL |
| H2a | P4 cost/t in B ≥5% below P0s | −0.6% | FAIL |
| H2b | P4 cost/t in B-stress ≥10% below P0s | −5.1% | FAIL |
| H3 | P4 peak share in B ≥30% below P0s | −10.7% | FAIL |
| H4 | P4 out-of-band never above P0s | worst +0.2 batch-h | FAIL |
| H-F1 | F: P4 no more out-of-band than P0s/P0f/P4nv | −186.0 / −110.7 / −26.6 | PASS |
| H-F2 | Detection ≥90/90/70%; <1 false alarm | 100% / 0% / 8%, 0.66 | FAIL |
| H-F3 | F: P4 spoilage no higher than P0s | −6.0% | PASS |
| H-G1 | G: spoilage no higher and life estimate closer | −6.9% | FAIL |
| H-6 | B-stress: out-of-band no more than P0s at 0.3 °C | +0.2 batch-h | FAIL |

The failures are informative: the guardrail and validation hypotheses pass; the spoilage and tariff claims do not, and the +0.2 batch-h in H4/H-6 is the staging lane, not a temperature excursion.

Files: `results/v3/cp_fix_hypotheses.csv`, `results/v3/summary.csv`, `results/v3/paired.csv`, `results/v3/detection.csv`; formulas in `scripts/cp_fix_compare.py`.
