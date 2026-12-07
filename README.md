# CoolNest

Cold-chain decision support for a small Sri Lankan cold-store network: a simulation
model of four crops in a multi-room store, a set of policies from a naive thermostat to
agent-based control, a sensor-fault layer with validation, and a Streamlit prototype
that shows every number from the event log.

**Simulation results under stated assumptions, not field measurements.** No real-world
saving is claimed anywhere in this repository.

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate                # source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
streamlit run app.py
```

Regenerate every v3 number (about an hour: 8 scenarios x 10 policies x 20 seeds, plus
the v2 arm and two sweeps):

```bash
python run_v3.py            # writes results/v3/*.csv and results/v3/RESULTS.md
python run_v3.py --fast     # seeds 1-2, for a quick look
```

## Tests

```bash
pytest
```

Includes `tests/test_v2_regression.py`: with every v3 switch off, the engine must
reproduce the frozen v2 numbers for scenarios A–E, every v2 policy and seeds 1–3
exactly. That test is the reason the v2 and v3 results can be compared at all.

## What is where

| Path | What it is |
| --- | --- |
| `sim.py` | The one tick loop: arrivals, doors, cooling, dispatch, spoilage, logging |
| `model.py` | Batch damage (true and believed), zones, orders |
| `policies.py` | Every policy entry: slotters, pickers, agents, P0f, P4, P4nv |
| `sensors.py` | WP1: noise, dropouts, stuck readings, spikes, fault schedule |
| `validation.py` | WP3: range, missing, stuck, rate, residual checks and the estimator |
| `thermal.py` | Zone physics and the product thermal mass (WP7) |
| `kpis.py` | Every KPI, computed from the event log |
| `scenarios.py` | A, B, B-stress, C, D, E, F, G |
| `config.yaml` | Every parameter with its provenance tag; the `v3:` block |
| `config_v3.yaml` | The v3 overlay; `load_config(v3=True)` |
| `run_v3.py` | One-command v3 experiment and report |
| `results/v2/` | The frozen v2 numbers |
| `results/v3/` | The v3 numbers and `RESULTS.md` |
| `app.py`, `pages/` | The Streamlit prototype, twelve pages |
| `PREREG_v3.md` | The pre-registration: parameters, thresholds, hypotheses |
| `DECISIONS.md` | Every judgement call, dated, including the ones that changed |
| `DEPLOY.md` | How to put it online |
| `submission/` | Report PDF, demo script, screenshots, checklist |

## Honesty notes

- Eight of the ten pre-registered hypotheses fail, and they are reported as failures.
- The sensor model is synthetic; there is no field data behind any number here.
- The spoilage gains over the baseline are small, and the report says why.
- Every parameter is tagged SOURCE (with a citation) or ASSUMPTION (with a reason);
  the loader refuses unknown keys.
