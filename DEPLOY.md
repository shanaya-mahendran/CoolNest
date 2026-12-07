# DEPLOY.md — putting CoolNest online

Written for someone who has never deployed anything. Every command is copy-paste.
The app is a plain Streamlit script: no database, no secrets, no login, no API keys.

Tested environment (this is what `requirements.txt` pins):

| Package | Version |
| --- | --- |
| Python | 3.14.2 locally; **choose 3.13 on the host** (see §2) |
| streamlit | 1.68.0 |
| pandas | 3.1.2 |
| numpy | 2.5.5 |
| scipy | 1.18.1 |
| plotly | 7.2.0 |

`requirements.txt` is the complete deploy set: direct dependencies only, every one with
Linux wheels. The full transitive freeze of the Windows development machine is in
`dev/requirements.lock.txt`, which no host installs.

---

## 0. Check it runs locally first

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows;  source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
streamlit run app.py
```

The browser opens at `http://127.0.0.1:8501`. If that works, hosting will work.

Run the tests too (2-3 minutes; the v2 reproducibility gate is part of it):

```bash
pytest
```

---

## 1. Put the code on GitHub

1. Create an empty **public** repository at <https://github.com/new>, named
   `coolnest`. Do not add a README, .gitignore or licence — the repo already has them.
2. In the project folder:

```bash
git add -A
git commit -m "CoolNest v3"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/coolnest.git
git push -u origin main
```

Use a personal access token as the password if GitHub asks (Settings → Developer
settings → Tokens (classic) → `repo` scope).

**What must be in the repo for the app to work**

- `app.py`, `pages/`, and every `.py` module at the root (`sim.py`, `ui.py`, …).
- `config.yaml` and `config_v3.yaml`: without them nothing loads.
- `results/v3/*.csv` and `results/v2/*.csv`: the read-only pages (Test Results,
  Reports) load their tables from these files. Missing CSVs make those pages show a
  clear error, not wrong numbers.
- `requirements.txt` (the only file the host installs), and `cache/` for the fast
  first page. `requirements-dev.txt` and `dev/` are for the team, not the host.

**What must not be in it**: `.venv/`, `__pycache__/`, `.env`, any token. The
`.gitignore` already handles the first two.

---

## 2. Streamlit Community Cloud (free, public)

1. Go to <https://share.streamlit.io> and sign in with GitHub.
2. **Create app** → **Deploy a public app from GitHub**.
3. Fill in:
   - Repository: `YOUR-USERNAME/coolnest`
   - Branch: `main`
   - Main file path: `app.py`
   - Advanced settings → Python version: **3.13** — Streamlit Community Cloud reads
     this dropdown at deploy time. It does not read a `runtime.txt`; there is none.
4. **Deploy**. The first build takes 2-5 minutes.
5. When it is up, open **the app's ⋮ menu → Settings → Sharing** and make sure it is
   public (anyone with the link), because the submission must open without a login.

Rebooting after a change: push to `main`; the app rebuilds automatically. If it does
not, use **⋮ → Reboot app**.

### Checking a deployment

```bash
python scripts/smoke_url.py https://YOUR-APP.streamlit.app
```

It checks the health endpoint, the root page and all twelve pages and prints
`ok`/`FAIL` per line. A 200 means the server answered and the page exists.
Streamlit renders in the browser, so also open the link and click through the
sidebar once.

---

## 3. When something goes wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ModuleNotFoundError` | a package missing from `requirements.txt` | add it pinned, push |
| `ConfigError: missing config key` | `config_v3.yaml` not committed | commit it, reboot |
| Test Results says the CSV is missing | `results/v3/*.csv` not committed | commit them, reboot |
| App killed / "out of memory" | the free tier gives ~1 GB | see the memory note below |
| Blank page, no error | browser cache | hard refresh, or reboot the app |
| Build fails on Python version | the Advanced-settings version was not set | edit the app, pick 3.13 under Advanced settings, reboot |

**Memory.** The free tier allows about 1 GB per app. CoolNest holds one 14-day run
in memory per (scenario, policy, seed) it displays, cached. If a page is killed:

1. open the app with a lighter default (scenario A, policy P0, seed 1 — already the
   default);
2. avoid "Run to end" in the Live Room on a phone;
3. or move to a paid tier / Hugging Face with more RAM.

Measured on the development machine: see the table in §5.

---

## 4. Hugging Face Spaces (fallback)

1. <https://huggingface.co/new-space> → SDK: **Streamlit** → name `coolnest`.
2. Clone the empty space and copy the project in:

```bash
git clone https://huggingface.co/spaces/YOUR-USERNAME/coolnest hf-coolnest
cd hf-coolnest
cp -r /path/to/coolnest/* .
```

3. Spaces needs a `README.md` at the root with this header (the file this project
   ships is `README.md`, so add the header if it is missing):

```yaml
---
title: CoolNest
emoji: ❄️
colorFrom: green
colorTo: blue
sdk: streamlit
sdk_version: 1.68.0
app_file: app.py
pinned: false
---
```

4. `git add -A && git commit -m "CoolNest" && git push`.

Spaces installs `requirements.txt` itself. The free CPU tier has more RAM than
Streamlit's free tier and sleeps after inactivity, so the first load is slower.

---

## 5. Measured on the development machine

| Check | Result | Target |
| --- | --- | --- |
| Server health after `streamlit run app.py` | 1.12 s | under 5 s |
| First dashboard paint, cold start | **1.83 s** | under 3 s |
| Peak resident memory (process tree, psutil) | **241 MB** | under 800 MB |
| Root page response | HTTP 200 | 200 |
| `pytest` | green | green |

Regenerate the numbers with:

```bash
python scripts/measure_startup.py
```

---

## 6. Known limits of this deployment

- The app is public and read-only: no login, no uploads persisted, no database.
- The Inventory page accepts a CSV in the browser session only; nothing is stored.
- Everything on screen is simulation output. The footer on every page says so.
