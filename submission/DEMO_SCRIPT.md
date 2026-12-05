# DEMO_SCRIPT.md — four minutes thirty seconds

Total: **4:30**. Hard stop at 4:30; practice until it lands at 4:15 so a slow page
load does not push you over. Numbers quoted on screen come from the app and the CSVs;
this script names the place, not the value, so it cannot drift out of date.

Before recording: `streamlit run app.py` running, browser zoom 100 %, window 1440 px
wide, sidebar on **scenario F**, **policy P4**, **seed 1**. Close other tabs.

---

## 0:00–0:25 — What the problem is

**On screen:** Dashboard, scenario F.

> "Sri Lankan cold rooms lose produce to two different failures. One is heat: the room
> drifts outside a crop's safe band and nobody notices in time. The other is
> information: the sensor that is supposed to tell you the temperature is wrong, and
> every controller downstream believes it. CoolNest is a simulation of one cold-store
> network that answers both — it shows what a sensor fault costs and what catching it
> is worth."

**Say this, exactly once, early:**
> "Everything you are about to see is simulation under stated assumptions, not field
> measurements."

## 0:25–1:05 — The model (four crops, one engine, one loop)

**On screen:** Assumptions page, scroll the parameter table.

> "Four crops — banana, papaya, tomato, okra — each with its own safe band, its own
> Q10 shelf life and its own chilling threshold. Every value in this table carries a
> tag: SOURCE with a citation, or ASSUMPTION with the reason. Nothing is untagged;
> the loader refuses to start if it is. One engine runs every policy; a policy is a
> choice of three functions, not a branch in the loop."

## 1:05–1:45 — The sensor layer (WP1–WP3)

**On screen:** Dashboard → Instrumentation panel, zone 1.

> "Scenario F puts a 0.15 degree noise floor on every zone and, in each zone, one
> six-hour dropout, one four-hour stuck reading and one twelve-hour window of
> single-tick spikes. The dark line is the truth, the dotted line is what the sensor
> reported, the green line is what the controller acted on. Where the shading starts,
> the reading disappears and a naive thermostat keeps cooling against a number that no
> longer exists. The validation layer estimates instead: it steps the same thermal
> model with the stages it just chose and corrects towards each valid reading."

**Point at the ✕ markers:** "Every one of those is a tick where the layer stopped
trusting the probe, with the check that fired."

## 1:45–2:35 — Live Room with a fault injected live (brief item 5)

**On screen:** Live Room, scenario A, policy P0f (fail-safe).

1. Step 15 min twice. "This is the real engine, one tick at a time."
2. Register a receipt: 250 kg okra. "Predicted life and a suggested slot, from the
   same slotting rules the experiment uses."
3. **Override the suggested slot** with a reason. "The operator can disagree, and the
   reason is logged."
4. Place a buyer order. "The pick list and the temperatures respond."
5. Open **Inject a sensor fault** → dropout, zone 1, 6 h → **Inject now**.

> "Watch the zone card: the controller is now holding a frozen reading while the room
> warms. The fail-safe runs stage one until the reading is valid again. Same engine,
> same draws — the fault is the only thing that changed."

## 2:35–3:15 — Fault Demo, four policies side by side (brief item 2)

**On screen:** Fault Demo page.

> "One seed, four ways of believing a broken sensor: naive, the fail-safe heuristic,
> the agent controller without validation, and P4 with it. The table on the right is
> the price of each: out-of-band batch-hours, spoilage, energy. The naive line keeps
> cooling a room it can no longer see; P4 carries an estimate and a safety margin."

## 3:15–3:55 — Test Results: T1 and T2 (brief items 1 and 3)

**On screen:** Test Results page.

> "T1 is the two-scenario test: A for slotting and pick order, B for the tariff. T2 is
> the stress set: demand peak, outage, hot spell, sensor faults, missing records. Every
> row is input, both baselines, our result, the metric and the limit it is judged
> against — and where the brief sets no target, the verdict says 'no target' instead of
> inventing one. Detection is reported as measured: dropouts are caught inside the
> hour, a stuck probe cannot be caught that fast by its own rule, and a one-degree
> spike sits below the residual threshold. We report that rather than move the bar."

**Then:** open the v2-versus-v3 table.
> "The coast ceiling and the produce's own thermal mass change the same runs. Both
> models are in the same engine, behind flags, and a test proves the v2 numbers are
> reproduced exactly."

## 3:55–4:30 — What it is worth, and what it is not (brief item 4)

**On screen:** Reports page, then the Results section of the repository.

> "What the evidence supports: crop-aware slotting cuts time outside the safe band,
> and that is the largest and most consistent effect. Spoilage gains are small, because
> FEFO chooses which batch ships, not how much. Tariff-aware cooling depends on how much
> mass is in the room and on the peak-to-day price ratio — our own sensitivity section
> says what would have to be true. Sensor validation helps to exactly the extent the
> detection table shows. We claim no real-world savings. A real rollout needs a
> calibrated room, real tariff data and a pilot with temperature loggers before anyone
> quotes a number from this model."

---

## Cut list, if you are running long

1. Drop the second Step 15 min (0:10).
2. Skip the override reason in the Live Room (0:15).
3. Shorten the model section to the crop table only (0:15).

Never cut: the simulation statement, the FAIL disclosures, the limitations.
