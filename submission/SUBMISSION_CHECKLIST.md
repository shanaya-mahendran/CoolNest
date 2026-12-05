# SUBMISSION_CHECKLIST.md

Every deliverable of Round 2, where it lives, and its status. Status words:
**done** = produced and verified here; **needs you** = only the team can finish it.

## 1. Research and model (v3)

| Deliverable | Where | Status |
| --- | --- | --- |
| Frozen v2, reproducible | git tag `v2-frozen`, `results/v2/`, `tests/test_v2_regression.py` | done — gate green |
| Pre-registration before experiments | `PREREG_v3.md` (committed, never edited) | done |
| Parameter provenance | `config.yaml` + `config_v3.yaml`; Assumptions page | done — 209 params, hash in the app footer |
| Four crops, one engine, no per-policy branches | `sim.py`, `policies.py` | done |
| Determinism, separate RNG streams | `SeedSequence.spawn(5)` in `sim.py`; `tests/test_v3_model.py` | done |
| WP1 sensor faults | `sensors.py`, scenario F schedule | done |
| WP2 controllers use readings and beliefs | `policies.py`, `model.py` | done |
| WP3 validation layer for P4 | `validation.py` | done |
| WP4 detection metrics | `kpis.detection_metrics`, `results/v3/detection.csv` | done |
| WP5 scenarios F and G | `scenarios.py` | done |
| WP6 hard coast ceiling | `policies._ceiling_c`, v2-vs-v3 table | done |
| WP7 product thermal mass | `thermal.py`, occupancy sweep | done |
| All experiments re-run | `python run_v3.py` → `results/v3/*.csv` + `RESULTS.md` | done |
| Hypotheses H1–H4, H-F1..3, H-G1, H-6 with PASS/FAIL | `results/v3/RESULTS.md`, Test Results page, report §4 | done |

## 2. Prototype

| Deliverable | Where | Status |
| --- | --- | --- |
| Streamlit app, configured | `app.py`, `ui.py`, `pages/` | done — 12 page smoke tests green |
| Zone status chips + instrumentation panel | `app.py` | done |
| Sensor alerts / detection table | Test Results page | done |
| Fault Demo page | `pages/11_Fault_Demo.py` | done |
| Live Room with fault injection | `pages/7_Live_Room.py`, `liveroom.py` | done |
| T1 = A, B / T2 = C, D, E, F, G with P0m, P0s, P0f | `pages/8_Test_Results.py` | done |
| v2-versus-v3 tables | Test Results page | done |
| No "not implemented" left for F | `pages/8_Test_Results.py` | done |

## 3. Deployment

| Deliverable | Where | Status |
| --- | --- | --- |
| Pinned dependencies | `requirements.txt` (runtime, Linux), `dev/requirements.lock.txt` (Windows freeze, never deployed) | done |
| Python version for the host | 3.13, chosen in Advanced settings at deploy time — see `DEPLOY.md` §2 | done |
| Fast first load | `cache/` precomputed runs, 1.83 s to first paint | done |
| Deployment guide | `DEPLOY.md` | done |
| Public URL smoke check | `scripts/smoke_url.py` | done (script); needs a live URL to run |
| Start-up and memory measured | `scripts/measure_startup.py` | done — 1.4 s to health |
| Deployed, public, no login | Streamlit Community Cloud | **needs you** — push the repo, then follow `DEPLOY.md` |

## 4. Submission pack

| Deliverable | Where | Status |
| --- | --- | --- |
| Technical report, ≤5 pages, six sections | `submission/CoolNest_Technical_Report.pdf` | done — page count verified by `scripts/count_pdf_pages.py` |
| Demo video script, 4:30 | `submission/DEMO_SCRIPT.md` | done; the video itself is **needs you** |
| Prototype link | `submission/README_SUBMISSION.md` | **needs you** — paste the URL |
| Repository link | `submission/README_SUBMISSION.md` | **needs you** |
| Screenshots, every page, 1440 px and 820 px | `submission/screenshots/` | done |
| Source archive | `submission/CoolNest_source.zip` | done |
| Team names and roles | cover line of the report, README | **needs you** |

## 5. Honesty checks (the ones that lose marks if missed)

- [x] The phrase "simulation results under stated assumptions, not field measurements"
      appears in the report, the README and every app page footer.
- [x] No real-world saving is claimed anywhere.
- [x] Every hypothesis is reported PASS **or FAIL**.
- [x] The v2 reproducibility gate runs in `pytest`, not just in a note.
- [x] Where the brief sets no target, the app says "no target".
- [x] AI tool use is disclosed in the report.
- [x] No login, no tracking, no stored uploads.

## 6. Last ten minutes before you submit

1. `pytest` → all green.
2. Open the deployed link in a private window (no login) and click through the sidebar.
3. `python scripts/smoke_url.py <url>` → every line `ok`.
4. Play the video once with the clock visible; it must stop under 5:00.
5. Open the PDF: 5 pages, six numbered sections.
6. Check the prototype link in `README_SUBMISSION.md` is the live one.
