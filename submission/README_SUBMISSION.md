# CoolNest — submission README

**Prototype:** `[PROTOTYPE LINK — paste the Streamlit Community Cloud URL here]`

Open it in a browser. **There is no login, no sign-up and no installation.** If the
app has been idle it may take ~30 seconds to wake; that is the free host, not the app.

**Repository:** `[GITHUB LINK]`

**Simulation results under stated assumptions, not field measurements.** Every number
in the app, the report and the results folder comes from the simulation model described
in `PREREG_v3.md` and `DECISIONS.md`. Nothing is a field measurement.

---

## What it is

A cold-chain decision support prototype for a small Sri Lankan cold-store network:

- **Four crops** — banana, papaya, tomato, okra — each with its own safe temperature
  band, Q10 shelf life and chilling threshold.
- **One simulation engine** run for fourteen days at fifteen-minute ticks, with
  separate random streams for arrivals, door openings, buyer orders, sensor faults and
  stock records.
- **Ten policy entries** from a dumb baseline to the agent-based CoolNest policy, plus
  a fail-safe heuristic on the same sensor data, an ablation of the validation layer,
  and P1f (rules + fail-safe), the cheap-upgrade arm added for the audit.
- **Eight scenarios**: representative warehouse, small shared room (base and stress
  tariff), demand peak, power interruption, hot spell, sensor faults, missing stock
  records.

## The five things to look at

1. **Dashboard** — live KPIs for the chosen scenario, policy and seed, with the zone
   status chips and, in scenario F, the instrumentation panel (true temperature, sensor
   reading and the temperature the controller acted on, with fault windows shaded).
2. **Live Room** — step the real engine a tick at a time, register a receipt, accept or
   override the suggested slot with a reason, place a buyer order, **inject a sensor
   fault live** and watch the control temperature respond.
3. **Fault Demo** — one seed, four policies side by side: naive, fail-safe, P4 without
   validation, P4 with it.
4. **Test Results** — T1 (scenarios A and B) and T2 (C, D, E, F, G) in the brief's
   input / baseline / result / metric / limit format, generated from the CSVs, with a
   detection table and a v2-versus-v3 comparison.
5. **Reports** — the headline findings, the hypotheses with PASS or FAIL, and the
   limitations.

## What is in this folder

| File | What it is |
| --- | --- |
| `CoolNest_Technical_Report.pdf` | The technical report (five pages or fewer, six sections, references excluded from the page count) |
| `VALUE_AUDIT.md` | The value and validity audit: fit matrix, component attribution, sensitivity, pilot design and verdict |
| `DEMO_SCRIPT.md` | The timed 4:30 demo script |
| `SUBMISSION_CHECKLIST.md` | Every deliverable with where it lives and its status |
| `screenshots/` | Every page at 1440 px and 820 px |
| `CoolNest_source.zip` | The source as submitted |

## Honesty notes

- The sensor model is synthetic: Gaussian noise plus scripted dropouts, stuck readings
  and spikes. It does not model drift, offset error or probe condensation.
- Spoilage gains over the baseline are small, and the report says so.
- Where the brief sets no target, the app's verdict is "no target" rather than a
  comparison against a baseline that was never a target.
- Every hypothesis in `PREREG_v3.md` is reported PASS or FAIL, including the ones that
  failed.
- AI tools were used and are disclosed in the report.

## Running it yourself

```bash
pip install -r requirements.txt
pytest                                  # includes the v2 reproducibility gate
python run_v3.py                        # regenerates every v3 number and RESULTS.md
python audit.py                         # regenerates results/audit/*.csv and VALUE_AUDIT.md
streamlit run app.py
```

Windows note: the tested environment is Python 3.14 with the versions pinned in
`requirements.txt`; see `DEPLOY.md` for hosting.
