"""Shared Streamlit helpers: theme, shell, badges and cached engine access.

The pages contain no decision logic: they call the simulator, the shelf-life and
slotting functions, and the result CSVs, then render what comes back.
"""

from __future__ import annotations

import copy
import pickle
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Precomputed default runs, built by scripts/precompute.py and shipped with the app.
CACHE_DIR = Path(__file__).resolve().with_name("cache")

import kpis
import learning
import policies
from crops import load_crops
from model import Batch, State
from params import config_with, load_config
from scenarios import SCENARIO_LABELS, SCENARIO_NAMES, build_scenario
from sim import RunResult, Simulator

RESULTS = Path(__file__).resolve().parent / "results"

FONT = "Inter, system-ui, Segoe UI, Roboto, sans-serif"
COLOURS = {
    "forest900": "#0F3D2A",
    "forest700": "#1F6B45",
    "forest100": "#E3F1E9",
    "navy900": "#0B1F33",
    "navy700": "#17324D",
    "arctic500": "#3BA3D0",
    "ice100": "#E6F4FA",
    "bg": "#F6F9F8",
    "surface": "#FFFFFF",
    "border": "#D5E0DB",
    "text": "#12261E",
    "muted": "#5B6F66",
    "safe": "#1F7A4A",
    "watch": "#5C4300",
    "critical": "#C23B3B",
}
STATEMENT = "Simulation results under stated assumptions, not field measurements."

CSS = """
<style>
.block-container {padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1320px;}
html, body, [class*="css"] {font-family: Inter, system-ui, Segoe UI, Roboto, sans-serif;
  font-size: 15px; line-height: 1.5;}
h1 {font-size: 2.05rem; color: #0F3D2A; letter-spacing: -0.015em; margin: 0 0 0.25rem 0;}
h2 {font-size: 1.32rem; color: #0F3D2A; letter-spacing: -0.01em; margin: 1.6rem 0 0.45rem 0;
  padding-bottom: 0.3rem; border-bottom: 1px solid #D5E0DB;}
h3 {font-size: 1.08rem; color: #17324D; margin: 1.1rem 0 0.3rem 0;}
p, li {font-size: 15px; line-height: 1.55;}
[data-testid="stCaptionContainer"] p {font-size: 13.5px; line-height: 1.5;}
[data-testid="stSidebar"] {background: #0B1F33;}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {padding-top: 0.6rem;}
[data-testid="stSidebar"] * {color: #E6F4FA;}
[data-testid="stSidebar"] label {color: #B9CEDC; font-size: 13.5px;}
[data-testid="stSidebarNav"] ul li:first-child a span:last-child {display: none;}
[data-testid="stSidebarNav"] ul li:first-child a::after {content: "Dashboard";
  color: #E6F4FA; font-size: 14px;}
/* Selects are react-aria comboboxes here, not BaseWeb: the control is a
   role="group" wrapper around an input[role="combobox"]. Every rule below is
   matched against that markup, verified in the running app. */
[data-testid="stSidebar"] [data-testid="stSelectbox"] div[role="group"] {
  background: #FFFFFF; border: 1px solid #334F68; border-radius: 8px;
  min-height: 38px;}
[data-testid="stSidebar"] [data-testid="stSelectbox"] input[role="combobox"] {
  color: #0B1F33 !important; background: transparent !important;
  caret-color: #0B1F33;}
[data-testid="stSidebar"] [data-testid="stSelectbox"] input[role="combobox"]::placeholder {
  color: #5B6F66 !important; opacity: 1;}
[data-testid="stSidebar"] [data-testid="stSelectbox"] button {color: #0B1F33 !important;}
[data-testid="stSidebar"] [data-testid="stSelectbox"] button svg {fill: #0B1F33 !important;
  color: #0B1F33 !important;}
/* The options list is portalled outside the sidebar, so it is keyed on roles. */
div:has(> [role="listbox"]) {background: #FFFFFF; border: 1px solid #D5E0DB;
  border-radius: 8px; box-shadow: 0 6px 18px rgba(11,31,51,0.12);}
[role="listbox"] {background: #FFFFFF;}
[role="listbox"] [role="option"] {color: #0B1F33 !important; background-color: #FFFFFF;}
[role="listbox"] [role="option"]:hover,
[role="listbox"] [role="option"][data-hovered],
[role="listbox"] [role="option"][data-focused] {background-color: #E6F4FA !important;
  color: #0B1F33 !important;}
[role="listbox"] [role="option"][aria-selected="true"] {background-color: #1F6B45 !important;
  color: #FFFFFF !important;}
/* Slider unchanged: label and tick values stay light on the navy surface. */
[data-testid="stSidebar"] [data-baseweb="slider"] div {color: #E6F4FA !important;}
[data-testid="stSidebar"] [data-baseweb="input"] input {color: #E6F4FA !important;}
/* One rhythm for the sidebar: 16px between elements, no doubled margins. */
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap: 16px;}
[data-testid="stSidebar"] [data-testid="stElementContainer"] {margin: 0;}
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] {margin-bottom: 2px;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {margin: 0;}
[data-testid="stSidebar"] [data-testid="stSelectbox"],
[data-testid="stSidebar"] [data-testid="stSlider"] {margin-bottom: 0;}
[data-testid="stSidebar"] hr {margin: 0; border-color: #1E3A55;}
[data-testid="stSidebar"] [data-testid="stPageLink"] a {color: #E6F4FA; padding: 1px 0;}
[data-testid="stSidebar"] [data-testid="stPageLink"] a p {font-size: 14px;}
[data-testid="stSidebar"] [data-testid="stPageLink"] a:hover {color: #FFFFFF;}
.cn-card {background:#FFFFFF;border:1px solid #D5E0DB;border-radius:12px;padding:16px 18px;
  box-shadow:0 1px 3px rgba(11,31,51,0.08);height:100%;}
.cn-card h4 {margin:0 0 6px 0;font-size:13px;letter-spacing:0.04em;text-transform:uppercase;color:#5B6F66;}
.cn-value {font-size:30px;font-weight:700;color:#12261E;font-variant-numeric:tabular-nums;line-height:1.15;}
.cn-delta {font-size:13px;color:#5B6F66;margin-top:4px;line-height:1.45;}
.cn-badge {display:inline-block;padding:4px 12px;border-radius:999px;font-size:12px;
  letter-spacing:0.08em;text-transform:uppercase;font-weight:700;}
.cn-badge-sim {background:#EEE9F7;color:#4B3A82;}
.cn-badge-scn {background:#E6F4FA;color:#17506E;}
.cn-badge-seed {background:#E3F1E9;color:#1F7A4A;}
.cn-badge-risk {background:#FFF1CC;color:#5C4300;}
.cn-badge-crit {background:#C23B3B;color:#FFFFFF;}
.cn-stmt {font-size:13.5px;color:#5B6F66;border-left:3px solid #3BA3D0;padding-left:12px;margin:10px 0 18px 0;line-height:1.5;max-width:95ch;}
.cn-decision {border-left:4px solid #C23B3B;background:#FFFFFF;border:1px solid #D5E0DB;
  border-left-width:4px;border-radius:12px;padding:12px 14px;margin-bottom:10px;}
.cn-decision p {margin:0 0 4px 0;font-size:14px;line-height:1.5;color:#12261E;}
.cn-decision .why {color:#5B6F66;font-size:13.5px;}
.cn-bar {height:8px;border-radius:999px;background:#E3F1E9;overflow:hidden;}
.cn-slot {border-radius:6px;padding:7px 0;text-align:center;font-size:12px;font-weight:600;}
.cn-side-title {font-size:22px;font-weight:700;letter-spacing:-0.02em;}
.cn-side-sub {font-size:13px;color:#B9CEDC;margin-bottom:0;line-height:1.45;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {color:#B9CEDC;font-size:13px;}
.cn-zone-head {font-size:14px;color:#12261E;margin:0 0 8px 0;line-height:1.4;}
.cn-zone-meta {font-size:13px;color:#5B6F66;margin-top:2px;}
.cn-legend {font-size:13.5px;color:#5B6F66;line-height:1.7;margin:6px 0 0 0;}
.cn-legend span {display:inline-block;margin-right:16px;white-space:nowrap;}
.cn-decision .level {font-weight:700;}
</style>
"""


def page_setup(title: str) -> None:
    st.set_page_config(page_title=f"CoolNest · {title}", page_icon="❄️", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def get_config():
    """The v3 model: v3 switches on, plus the v2 chilling term.

    ``config.yaml`` alone is the frozen v2 path (every v3 flag off). The app shows
    the shipped v3 model, so it loads the overlay; every number on every page comes
    from a run with this exact config hash, which ``banner`` displays.
    """
    return config_with(load_config(v3=True), {"life.chilling.enabled": True})


@st.cache_resource(show_spinner=False)
def get_crops(config_hash: str):
    return load_crops(get_config())


def _run_payload(run: RunResult) -> dict:
    return {
        "kpis": dict(run.kpis),
        "events": run.events_frame,
        "temperatures": run.temperature_frame(),
        # v3 instrumentation: one row per zone-tick (true, reading, control) and the
        # ground-truth fault windows. Both are empty unless the sensor model ran.
        "sensors": run.sensor_frame(),
        "faults": list(run.sensor_faults),
        "final_batches": list(run.final_batches),
        "final_temps": dict(run.final_temps),
        "config_hash": run.config_hash,
        "scenario": run.scenario,
        "policy": run.policy,
        "seed": run.seed,
    }


def _precomputed(scenario: str, policy: str, seed: int, config_hash: str) -> dict | None:
    """A run built ahead of time by ``scripts/precompute.py`` and committed.

    The default pages (dashboard, and the four Fault Demo policies) are the slow part
    of a cold start. Their payloads ship in ``cache/`` keyed by the config hash, so a
    first visit reads a pickle instead of stepping the engine; anything else still
    runs live and is cached in memory by ``get_run`` below.
    """
    path = CACHE_DIR / f"{scenario}_{policy}_{int(seed)}.pkl"
    try:
        with path.open("rb") as handle:
            blob = pickle.load(handle)
    except (OSError, pickle.UnpicklingError, EOFError, AttributeError):
        return None
    if blob.get("config_hash") != config_hash:
        return None
    return blob.get("payload")


@st.cache_data(show_spinner="Running the simulation for this seed...")
def get_run(scenario: str, policy: str, seed: int, config_hash: str) -> dict:
    """One live engine run, cached on scenario, policy, seed and config hash."""
    cached = _precomputed(scenario, policy, seed, config_hash)
    if cached is not None:
        return cached
    config = get_config()
    simulator = Simulator(config, build_scenario(scenario, config))
    return _run_payload(simulator.run(policy, int(seed)))


@st.cache_resource(show_spinner=False)
def get_state(scenario: str, policy: str, seed: int, config_hash: str) -> State:
    """Rebuild the engine state at the end of a run (read-only, for the map)."""
    config = get_config()
    simulator = Simulator(config, build_scenario(scenario, config))
    payload = get_run(scenario, policy, seed, config_hash)
    zones = copy.deepcopy(simulator.zones)
    for zone_id, temperature in payload["final_temps"].items():
        if zone_id in zones:
            zones[zone_id].temp_c = float(temperature)
    batches = {
        row["id"]: Batch(
            id=row["id"],
            crop=row["crop"],
            kg=float(row["kg"]),
            arrival_h=0.0,
            ripeness=1,
            damage=float(row["damage"]),
            slot_id=row["slot_id"] or None,
            status=row["status"],
        )
        for row in payload["final_batches"]
    }
    return State(
        t_h=float(config.get("sim.days")) * 24.0,
        zones=zones,
        slots=simulator.slots,
        batches=batches,
        orders=[],
        crops=get_crops(config.config_hash),
        life_scale=float(config.get("life.life_scale")),
        tariff_case=build_scenario(scenario, config).tariff_case,
        config=config,
        adjacency=simulator.adjacency,
    )


@st.cache_data(show_spinner=False)
def load_results(filename: str) -> pd.DataFrame | None:
    """A results CSV, preferring the current model's folder over the v2 record."""
    for folder in (RESULTS / "v3", RESULTS):
        path = folder / filename
        if path.exists():
            return pd.read_csv(path)
    return None


def latest_model(frame: pd.DataFrame | None) -> pd.DataFrame | None:
    """The newest model arm in a results CSV.

    The v2 CSVs carry a ``version`` column (v1 and v2 side by side); the v3 CSVs
    carry one model and no column. Pages ask for "the model the app shows" and this
    answers it either way, instead of hard-coding a version string.
    """
    if frame is None or "version" not in frame.columns:
        return frame
    return frame[frame["version"] == frame["version"].max()]


def sensor_status(payload: dict) -> dict[str, str]:
    """The last known validation status per zone (empty when there is no sensor)."""
    frame = payload.get("sensors")
    if frame is None or not len(frame):
        return {}
    last = frame.sort_values("t_h").groupby("zone_id").tail(1)
    return {row.zone_id: row.status for row in last.itertuples()}


def zone_chip(zone_id: str, payload: dict, band: tuple[float, float], temp_c: float) -> str:
    """One small zone card: temperature, band and sensor status."""
    status = sensor_status(payload).get(zone_id, "")
    if status in ("FAULT-SUSPECT", "ESTIMATE"):
        colour, label = "#C62828", f"sensor: {status.lower()}"
    elif status:
        colour, label = COLOURS["safe"], "sensor: ok"
    else:
        colour, label = COLOURS["muted"], "sensors: perfect (noise 0)"
    # Inline styles: the chip must not depend on a stylesheet rule being present.
    return (
        "<div style='background:#FFFFFF;border:1px solid #D5E0DB;"
        f"border-left:4px solid {colour};border-radius:10px;padding:10px 12px;height:100%'>"
        f"<p style='margin:0;font-weight:600;color:#17324D'>{zone_id}</p>"
        f"<p style='margin:2px 0;font-size:20px;color:#12261E'>{temp_c:.1f} °C</p>"
        f"<p style='margin:0;font-size:12px;color:#5B6F66'>band "
        f"{band[0]:.1f}–{band[1]:.1f} °C</p>"
        f"<p style='margin:0;font-size:12px;color:{colour}'>{label}</p></div>"
    )


@st.cache_data(show_spinner="Running the injected-rate convergence test...")
def learning_result(config_hash: str) -> dict:
    config = get_config()
    result = learning.run_convergence_test(config)
    return {
        "true_multiplier": result.true_multiplier,
        "estimates": list(result.estimates),
        "rejects": result.rejects,
        "batches": result.batches,
        "converged": result.converged,
        "tolerance": result.tolerance,
        "final_estimate": result.final_estimate,
    }


def sidebar() -> tuple[str, int, str]:
    """The shared controls: scenario, seed, policy, tariff case and role."""
    config = get_config()
    seeds = [int(seed) for seed in config.get("sim.seeds")]
    with st.sidebar:
        st.markdown(
            "<div class='cn-side-title'>❄ CoolNest</div>"
            "<div class='cn-side-sub'>Legacy Aurora · NEXUS 2026 · decision layer for cold rooms</div>",
            unsafe_allow_html=True,
        )
        st.divider()
        scenario = st.selectbox(
            "Scenario",
            list(SCENARIO_NAMES),
            index=list(SCENARIO_NAMES).index(st.session_state.get("scenario", "A")),
            format_func=lambda name: SCENARIO_LABELS[name],
        )
        st.session_state["scenario"] = scenario
        seed = st.slider("Seed", min_value=seeds[0], max_value=seeds[-1], value=int(st.session_state.get("seed", 1)))
        st.session_state["seed"] = int(seed)
        policy = st.selectbox(
            "Policy",
            list(policies.POLICY_ORDER),
            index=list(policies.POLICY_ORDER).index(st.session_state.get("policy", "P4")),
            format_func=lambda key: policies.POLICY_LABELS[key],
        )
        st.session_state["policy"] = policy
        day_price = float(config.get("tariff.price_day_lkr_per_kwh"))
        if scenario.startswith("B"):
            ratio = "1 : 2 : 0.5" if scenario == "B-stress" else "1 : 1.2 : 0.5"
            case = "stress" if scenario == "B-stress" else "base"
            st.caption(
                f"Tariff case: {case} — day : peak : off-peak = {ratio} "
                f"of Rs {day_price:,.0f}/kWh"
            )
        else:
            st.caption(
                f"Tariff case: flat — one price all day at Rs {day_price:,.0f}/kWh "
                "(tariff factor 1)"
            )
        st.divider()
        st.session_state["role"] = st.selectbox(
            "Role", ["Reviewer", "Operator", "Supervisor"], index=["Reviewer", "Operator", "Supervisor"].index(st.session_state.get("role", "Reviewer"))
        )
        st.caption(f"Config hash {config.config_hash} · {config.get('sim.days')} days · {config.get('sim.tick_h')} h ticks")
    return scenario, int(seed), policy


def banner(scenario: str, seed: int, policy: str, extra: str = "") -> None:
    """The SIMULATION badge, scenario, seed and the statement line, every page."""
    policy_label = policies.POLICY_LABELS[policy]
    html = (
        f"<span class='cn-badge cn-badge-sim'>Simulation</span> "
        f"<span class='cn-badge cn-badge-scn'>Scenario {scenario}</span> "
        f"<span class='cn-badge cn-badge-seed'>Seed {seed}</span> "
        f"<span class='cn-badge cn-badge-scn'>{policy_label}</span>"
    )
    if extra:
        html += f" <span class='cn-badge cn-badge-risk'>{extra}</span>"
    st.markdown(html, unsafe_allow_html=True)
    st.markdown(f"<div class='cn-stmt'>{STATEMENT}</div>", unsafe_allow_html=True)


def chart_style(fig: go.Figure, title: str, y_title: str = "", height: int = 340) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=16, color=COLOURS["forest900"]), x=0.01),
        height=height,
        margin=dict(l=10, r=14, t=60, b=14),
        paper_bgcolor=COLOURS["surface"],
        plot_bgcolor=COLOURS["surface"],
        font=dict(family=FONT, size=13, color=COLOURS["text"]),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(size=12)),
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor="#E3EAE6", zeroline=False, title_text="simulated hours")
    fig.update_yaxes(gridcolor="#E3EAE6", zeroline=False, title_text=y_title)
    return fig


def kpi_card(label: str, value: str, delta: str = "", accent: str | None = None) -> str:
    colour = f"border-top:3px solid {accent};" if accent else ""
    delta_html = f"<div class='cn-delta'>{delta}</div>" if delta else ""
    return (
        f"<div class='cn-card' style='{colour}'>"
        f"<h4>{label}</h4><div class='cn-value'>{value}</div>{delta_html}</div>"
    )


def risk_style(remaining_fraction: float) -> tuple[str, str, str]:
    """Colour, word and icon for a remaining-life fraction (never colour alone)."""
    if remaining_fraction < 0.2:
        return COLOURS["critical"], "Critical", "⛔"
    if remaining_fraction < 0.5:
        return "#FFF1CC", "Watch", "⚠️"
    return COLOURS["forest100"], "Safe", "✅"


def format_tonnes(kg: float) -> str:
    return f"{kg / 1000.0:,.1f} t"


def format_lkr(value: float) -> str:
    return f"Rs {value:,.0f}"


def batches_at_risk(payload: dict, threshold: float = 0.3) -> int:
    return sum(
        1
        for row in payload["final_batches"]
        if float(row["remaining_life_frac"]) < threshold
    )
