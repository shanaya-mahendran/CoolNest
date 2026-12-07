# PREREG_v4 — Amendment 1 (spike detection and false alarms)

**Filed 2026-12-07, after the stage-2 failure and before any re-run.** This
amendment does not rescue the original test and does not move a target: the
original stage-2 result stands in `results/v4/RESULTS_v4.md` and is reported as a
failure. It fixes how the *measurement* is defined, which the pre-registration
left as the v3 definition.

## What the original test measured, and what it returned

Stage 2 ran once on the v4 arm (hash `af48512d172fab10`, seeds 1–20):
dropout 98%, stuck 98%, spike **8%**, **1.12** false alarms per zone-week, against
targets of 90/90/70% and < 1. The stage stopped the arm, as the stop rule requires.

## Why the spike measurement was mis-specified

`kpis.detection_metrics` credits a fault when a flag lands within one hour of the
**window's start**. That is sensible for a dropout (the reading disappears at the
start) and for a stuck probe (it freezes at the start). It is not sensible for a
spike fault, which is a **12-hour window with a 2% chance of a ±1.0 °C offset on
each tick**: the first spike can arrive hours after the window starts, so the
window cannot be credited however well the rule works.

The same function also counts a flag as a **false alarm** unless it lands within
±1 h of some fault's *start*. A correct spike flag raised four hours into a spike
window therefore counts as a false alarm. That penalises the 5σ check twice: once
for not being at the window start, once for firing correctly inside the window.

## Amendment (applies to v4 only; v3 defaults are unchanged)

1. **Spike detection is counted per injected spike tick.** Ground truth is every
   logged reading inside a spike window whose offset from the true temperature
   exceeds 0.6 °C (±1.0 °C offset against 0.15 °C noise). A spike tick is
   **detected** if the validation layer raises a flag on that zone within
   `v3.detection.window_h` (1 h) of it. Rate = detected ticks / spike ticks;
   latency = median of (flag time − spike tick).
2. **False alarms are counted against active faults.** A flag is a false alarm
   only if no fault window is active on that zone at that moment (no ±1 h
   widening). This is the quantity the target "< 1 per zone-week" always meant:
   a correct flag inside a fault is not an alarm.
3. **Targets are unchanged**: spike ≥ 70%, dropout ≥ 90%, stuck ≥ 90%, false
   alarms < 1 per zone-week.

Dropout and stuck keep the original start-anchored definition, because their fault
begins at the window start by construction.

## What this changes in the record

- The pre-amendment spike rate (8%) stays reported; it is not withdrawn.
- `kpis.detection_metrics` keeps its old behaviour when the new arguments are
  omitted, so every v3 number in `results/v3/` is reproduced exactly.
- This amendment is post-hoc. It cannot convert the original test into a pass,
  and no v3 result is re-judged against it.
