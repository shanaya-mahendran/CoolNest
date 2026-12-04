"""The six policies as configuration entries (Round 1 proposal, section 1 rule 8).

A policy is a small record that selects a slotting function, a picking function
and a cooling function. There is no per-policy code path in the engine: the
simulator always calls the same three functions, and the ablation of P3 (P3h) is a
configuration entry, not a branch.

Policy labels are exactly as fixed in Round 1 proposal, section 2.
"""

from __future__ import annotations

from dataclasses import dataclass

import agents
import slotting
import thermal
from model import State, Zone

P0 = "P0"
P0M = "P0m"
P1 = "P1"
P2 = "P2"
P3 = "P3"
P3H = "P3h"
P4 = "P4"

POLICY_ORDER: tuple[str, ...] = (P0M, P0, P1, P2, P3, P3H, P4)

POLICY_LABELS: dict[str, str] = {
    P0M: "P0m mixed storage",
    P0: "P0s safety-checked baseline",
    P1: "P1 rules",
    P2: "P2 price rule",
    P3: "P3 zone agents",
    P3H: "P3h ablation",
    P4: "P4 CoolNest",
}

# Fixed policy colours for every chart in the app (UI style guide).
POLICY_COLOURS: dict[str, str] = {
    P0M: "#9E9E9E",
    P0: "#78909C",
    P1: "#3BA3D0",
    P2: "#E0A100",
    P3: "#1B998B",
    P3H: "#7E57C2",
    P4: "#1F6B45",
}
POLICY_LINE_WIDTHS: dict[str, float] = {P0: 2.0, P1: 2.0, P2: 2.0, P3: 2.0, P3H: 2.0, P4: 3.0}
POLICY_DASH: dict[str, str] = {P3H: "dash"}


@dataclass(frozen=True)
class Policy:
    """A policy entry: three function selectors plus its presentation metadata."""

    key: str
    label: str
    slotting: str
    picking: str
    cooling: str


# -- cooling functions -----------------------------------------------------
def _floor_c(state: State, zone: Zone) -> float:
    mins, _ = state.resident_crop_bands(zone.id)
    return thermal.hard_floor_c(zone.band_min_c, mins)


def _ceiling_c(state: State, zone: Zone) -> float:
    _, maxs = state.resident_crop_bands(zone.id)
    return thermal.hard_ceiling_c(zone.band_max_c, maxs)


def _thermostat(zone: Zone, target_c: float) -> int:
    if zone.temp_c >= target_c + zone.hysteresis_c:
        return zone.n_stages
    if zone.temp_c <= target_c:
        return 0
    return min(zone.stages_on, zone.n_stages)


def cool_fixed_setpoint(state: State, zone: Zone) -> int:
    """Hold the zone's fixed setpoint with hysteresis (P0, P1)."""
    floor = _floor_c(state, zone)
    if zone.temp_c <= floor:
        return 0
    return _thermostat(zone, max(zone.setpoint_c, floor))


def cool_price_threshold(state: State, zone: Zone) -> int:
    """Single price-threshold rule: pre-cool off-peak, coast at peak (P2)."""
    floor = _floor_c(state, zone)
    if zone.temp_c <= floor:
        return 0
    hour = state.t_h % 24.0
    period = thermal.tariff_period(hour, state.config)
    if period == thermal.OFFPEAK:
        # Pre-cool towards the bottom of the safe band while power is cheap.
        target = max(zone.band_min_c + 0.5, floor)
        return _thermostat(zone, target)
    if period == thermal.PEAK:
        # Coast: no cooling unless the zone is near the top of its band.
        if zone.temp_c >= zone.band_max_c - 0.5:
            return zone.n_stages
        return 0
    return cool_fixed_setpoint(state, zone)


def _cool_with_agents(state: State, zone: Zone, mode: str) -> int:
    floor = _floor_c(state, zone)
    if zone.temp_c <= floor:
        return 0
    hour = state.t_h % 24.0
    pi = thermal.tariff_factor(hour, state.config, state.tariff_case)
    s = agents.stimulus(state, zone)
    thresholds = agents.build_agents(state.config, mode)
    stochastic = bool(state.config.get("agents.stochastic"))
    steepness = float(state.config.get("agents.steepness_n"))
    votes = agents.on_votes(thresholds, s, pi, stochastic, steepness)
    count = agents.stages_from_votes(votes, len(thresholds), zone.n_stages)
    # Never deliberately coast above the crops' own ceiling (safety beats cost).
    if zone.temp_c >= _ceiling_c(state, zone):
        count = zone.n_stages
    return count


def cool_agents_spread(state: State, zone: Zone) -> int:
    """Diverse-threshold honeybee agents (P3, P4)."""
    return _cool_with_agents(state, zone, "spread")


def cool_agents_identical(state: State, zone: Zone) -> int:
    """Identical-threshold ablation of the bee principle (P3h)."""
    return _cool_with_agents(state, zone, "identical")


COOLERS = {
    "fixed_setpoint": cool_fixed_setpoint,
    "price_threshold": cool_price_threshold,
    "agents_spread": cool_agents_spread,
    "agents_identical": cool_agents_identical,
}

POLICIES: dict[str, Policy] = {
    P0M: Policy(P0M, POLICY_LABELS[P0M], "random_free", slotting.FIFO, "fixed_setpoint"),
    P0: Policy(P0, POLICY_LABELS[P0], "first_free", slotting.FIFO, "fixed_setpoint"),
    P1: Policy(P1, POLICY_LABELS[P1], "fefo_rules", slotting.FEFO, "fixed_setpoint"),
    P2: Policy(P2, POLICY_LABELS[P2], "first_free", slotting.FIFO, "price_threshold"),
    P3: Policy(P3, POLICY_LABELS[P3], "first_free", slotting.FIFO, "agents_spread"),
    P3H: Policy(P3H, POLICY_LABELS[P3H], "first_free", slotting.FIFO, "agents_identical"),
    P4: Policy(P4, POLICY_LABELS[P4], "fefo_rules", slotting.FEFO, "agents_spread"),
}


def get_policy(name: str) -> Policy:
    key = str(name)
    if key not in POLICIES:
        raise KeyError(f"unknown policy {name!r}; expected one of {POLICY_ORDER}")
    return POLICIES[key]


def slotter_for(policy: Policy):
    return slotting.SLOTTERS[policy.slotting]


def picker_for(policy: Policy):
    return slotting.PICKERS[policy.picking]


def cooler_for(policy: Policy):
    return COOLERS[policy.cooling]
