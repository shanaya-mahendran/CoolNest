"""Honeybee-inspired zone agents: response thresholds, no central controller.

Each cooling zone has N agents. Agent i has threshold theta_i spread linearly over
[theta_min, theta_max]. The stimulus s is the normalised loss rate of the batches
in the zone plus closeness to the zone band top. Agent i is ON when
s > theta_i * pi(t), where pi is the electricity tariff factor (above 1 at peak,
below 1 off-peak). The P3h ablation uses the same code path with theta = 1.

The stochastic variant P_i = s^n / (s^n + (theta_i * pi)^n) sits behind a config
flag and is off by default.
"""

from __future__ import annotations

import numpy as np

import shelflife
from model import State, Zone
from params import Config

ON = True


def build_agents(config: Config, mode: str = "spread") -> np.ndarray:
    """Threshold vector for one zone.

    mode "spread": thresholds spread linearly over the configured range (P3, P4).
    mode "identical": every threshold is theta_p3h (the P3h ablation).
    """
    n_agents = int(config.get("agents.n_agents"))
    if n_agents < 1:
        raise ValueError("agents.n_agents must be at least 1")
    if mode == "identical":
        return np.full(n_agents, float(config.get("agents.theta_p3h")), dtype=float)
    if mode != "spread":
        raise ValueError(f"unknown agent threshold mode: {mode!r}")
    low = float(config.get("agents.theta_min"))
    high = float(config.get("agents.theta_max"))
    if low > high:
        raise ValueError("agents.theta_min must not exceed agents.theta_max")
    return np.linspace(low, high, n_agents)


def stimulus(state: State, zone: Zone) -> float:
    """s = (max loss rate in zone / reference loss rate) + closeness.

    The reference loss rate is the loss rate at the zone setpoint for the most
    sensitive resident crop, so s is about 1 when the zone sits on its setpoint.
    Closeness rises from 0 to 1 as the zone approaches the top of its band.
    """
    batches = state.resident_batches(zone.id)
    span = float(state.config.get("agents.closeness_span_c"))
    top = zone.band_max_c
    # A controller reads the reading, never the truth (WP2).
    seen = zone.sensed_c
    closeness = 0.0
    if span > 0:
        closeness = min(1.0, max(0.0, (seen - (top - span)) / span))
    if not batches:
        return 1.0 + closeness
    reference = 0.0
    for batch in batches:
        crop = state.crops[batch.crop]
        reference = max(
            reference, shelflife.loss_rate_per_h(crop, zone.setpoint_c, state.life_scale)
        )
    if reference <= 0:
        return 1.0 + closeness
    max_loss = max(
        shelflife.loss_rate_per_h(state.crops[batch.crop], seen, state.life_scale)
        for batch in batches
    )
    return max_loss / reference + closeness


def safety_override(state: State, zone: Zone) -> tuple[bool, str]:
    """Hard safety rule, evaluated before any cost logic (Round 1 proposal, section 3).

    All cooling stages go on, regardless of price, when any batch in the zone
    has damage above the override limit, or when the zone sits close to the top
    of its band. Returns (fired, reason).
    """
    limit = float(state.config.get("thermal.override_damage"))
    # The trigger reads the reading and the believed damage (WP2), and it is
    # tightened by the validation layer's margin when the sensor is suspect (WP3).
    margin = float(state.config.get("thermal.override_band_margin_c")) + float(
        zone.sensor_margin_c
    )
    for batch in state.resident_batches(zone.id):
        if batch.belief > limit:
            return True, "batch near its limit"
    if zone.sensed_c >= zone.band_max_c - margin:
        return True, "zone near band top"
    return False, ""


def on_votes(
    thresholds: np.ndarray,
    stimulus_value: float,
    tariff_factor_value: float,
    stochastic: bool,
    steepness: float,
) -> int:
    """Number of agents whose threshold is passed (deterministic default)."""
    s = float(stimulus_value)
    scale = float(tariff_factor_value)
    if s <= 0 or scale <= 0:
        return 0
    if stochastic:
        probabilities = (s**steepness) / (
            s**steepness + (thresholds * scale) ** steepness
        )
        return int(np.rint(float(probabilities.sum())))
    return int(np.count_nonzero(s > thresholds * scale))


def stages_from_votes(votes: int, n_agents: int, n_stages: int) -> int:
    """Stage k is on when at least k/n_stages of the agents vote on."""
    if n_agents <= 0 or n_stages <= 0:
        return 0
    count = 0
    for k in range(1, n_stages + 1):
        if votes > (k - 1) * n_agents / n_stages:
            count = k
    return count
