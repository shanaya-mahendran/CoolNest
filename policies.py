"""The policies as configuration entries (Round 1 proposal, section 1 rule 8).

A policy is a small record that selects a slotting function, a picking function
and a cooling function, plus two v3 switches (sensor validation, missing-record
handling). There is no per-policy code path in the engine: the simulator always
calls the same functions, and the ablations P3h and P4nv are configuration
entries, not branches.

Policy labels are exactly as fixed in Round 1 proposal, section 2, plus the two
v3 baselines P0f (fail-safe heuristic) and P4nv (P4 without validation).
"""

from __future__ import annotations

from dataclasses import dataclass

import agents
import p5
import slotting
import thermal
from model import State, Zone

P0 = "P0"
P0M = "P0m"
P0F = "P0f"
P1 = "P1"
P1F = "P1f"
P2 = "P2"
P3 = "P3"
P3H = "P3h"
P4 = "P4"
P5 = "P5"
P4NV = "P4nv"

POLICY_ORDER: tuple[str, ...] = (P0M, P0, P0F, P1, P1F, P2, P3, P3H, P4, P4NV)

POLICY_LABELS: dict[str, str] = {
    P0M: "P0m mixed storage",
    P0: "P0s safety-checked baseline",
    P0F: "P0f fail-safe heuristic",
    P1: "P1 rules",
    P1F: "P1f rules + fail-safe",
    P2: "P2 price rule",
    P3: "P3 zone agents",
    P3H: "P3h ablation",
    P4: "P4 CoolNest",
    P4NV: "P4nv no sensor validation",
}

# Fixed policy colours for every chart in the app (UI style guide).
POLICY_COLOURS: dict[str, str] = {
    P0M: "#9E9E9E",
    P0: "#78909C",
    P0F: "#5C6BC0",
    P1: "#3BA3D0",
    P1F: "#2E86AB",
    P2: "#E0A100",
    P3: "#1B998B",
    P3H: "#7E57C2",
    P4: "#1F6B45",
    P4NV: "#8BC34A",
}
POLICY_LINE_WIDTHS: dict[str, float] = {
    P0: 2.0,
    P0M: 2.0,
    P0F: 2.0,
    P1: 2.0,
    P1F: 2.0,
    P2: 2.0,
    P3: 2.0,
    P3H: 2.0,
    P4: 3.0,
    P4NV: 2.0,
}
POLICY_DASH: dict[str, str] = {P1F: "dashdot", P3H: "dash", P4NV: "dot"}


@dataclass(frozen=True)
class Policy:
    """A policy entry: function selectors plus its presentation metadata."""

    key: str
    label: str
    slotting: str
    picking: str
    cooling: str
    validation: bool = False
    records: str = "naive"


# -- cooling functions -----------------------------------------------------
def _floor_c(state: State, zone: Zone) -> float:
    mins, _ = state.resident_crop_bands(zone.id)
    return thermal.hard_floor_c(zone.band_min_c, mins)


def _ceiling_c(state: State, zone: Zone) -> float:
    """The temperature this policy may never deliberately coast above.

    v2 value: the zone band top, lowered by any resident crop. With
    ``v3.coast_ceiling.enabled`` it becomes band top minus the proposal's own
    0.3 C safety margin, because the spec calls safety limits hard constraints.
    A zone whose reading is not trusted (validation layer, WP3) is held another
    0.5 C lower, so cooling starts earlier while the sensor is suspect.
    """
    _, maxs = state.resident_crop_bands(zone.id)
    ceiling = thermal.hard_ceiling_c(zone.band_max_c, maxs)
    if bool(state.config.get("v3.coast_ceiling.enabled")):
        ceiling -= float(state.config.get("v3.coast_ceiling.margin_c"))
    ceiling -= float(zone.sensor_margin_c)
    return ceiling


def _thermostat(zone: Zone, target_c: float) -> int:
    """Hysteresis on the *reading* the controller sees, never on the truth."""
    if zone.sensed_c >= target_c + zone.hysteresis_c:
        return zone.n_stages
    if zone.sensed_c <= target_c:
        return 0
    return min(zone.stages_on, zone.n_stages)


def cool_fixed_setpoint(state: State, zone: Zone) -> int:
    """Hold the zone's fixed setpoint with hysteresis (P0, P1)."""
    floor = _floor_c(state, zone)
    if zone.sensed_c <= floor:
        return 0
    return _thermostat(zone, max(zone.setpoint_c, floor))


def cool_fixed_setpoint_failsafe(state: State, zone: Zone) -> int:
    """P0f: the fixed setpoint plus a fail-safe for an untrusted reading.

    The "simple heuristic on the same data" baseline: if the reading is missing
    or has not changed for longer than ``v3.failsafe.stale_after_h``, run stage 1
    until readings are valid again. With no sensor model ``sensor_stale_h`` is
    always 0, so P0f is exactly P0.
    """
    stale_after = float(state.config.get("v3.failsafe.stale_after_h"))
    if zone.sensor_stale_h > stale_after:
        stage = int(state.config.get("v3.failsafe.hold_stage"))
        return max(1, min(stage, zone.n_stages))
    return cool_fixed_setpoint(state, zone)


def cool_price_threshold(state: State, zone: Zone) -> int:
    """Single price-threshold rule: pre-cool off-peak, coast at peak (P2)."""
    floor = _floor_c(state, zone)
    if zone.sensed_c <= floor:
        return 0
    hour = state.t_h % 24.0
    period = thermal.tariff_period(hour, state.config)
    if period == thermal.OFFPEAK:
        # Pre-cool towards the bottom of the safe band while power is cheap.
        target = max(zone.band_min_c + 0.5, floor)
        return _thermostat(zone, target)
    if period == thermal.PEAK:
        # Coast: no cooling unless the zone nears the top of its band. The
        # threshold may never sit above the hard ceiling (WP6).
        limit = zone.band_max_c - 0.5
        if bool(state.config.get("v3.coast_ceiling.enabled")) or zone.sensor_margin_c > 0:
            limit = min(limit, _ceiling_c(state, zone))
        if zone.sensed_c >= limit:
            return zone.n_stages
        return 0
    return cool_fixed_setpoint(state, zone)


def _cool_with_agents(state: State, zone: Zone, mode: str) -> int:
    floor = _floor_c(state, zone)
    if zone.sensed_c <= floor:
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
    if zone.sensed_c >= _ceiling_c(state, zone):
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
    "fixed_setpoint_failsafe": cool_fixed_setpoint_failsafe,
    "price_threshold": cool_price_threshold,
    "agents_spread": cool_agents_spread,
    "agents_identical": cool_agents_identical,
    "lookahead": p5.cool_lookahead,
}

POLICIES: dict[str, Policy] = {
    P5: Policy(
        key=P5,
        label="P5 look-ahead scheduler",
        slotting="fefo_rules",
        picking="fefo",
        cooling="lookahead",
        validation=True,
    ),
    P0M: Policy(P0M, POLICY_LABELS[P0M], "random_free", slotting.FIFO, "fixed_setpoint"),
    P0: Policy(P0, POLICY_LABELS[P0], "first_free", slotting.FIFO, "fixed_setpoint"),
    P0F: Policy(
        P0F,
        POLICY_LABELS[P0F],
        "first_free",
        slotting.FIFO,
        "fixed_setpoint_failsafe",
    ),
    P1: Policy(P1, POLICY_LABELS[P1], "fefo_rules", slotting.FEFO, "fixed_setpoint"),
    # Audit arm (2026-12-06): the cheapest realistic upgrade — P1's slotting and
    # picking plus a fixed setpoint and P0f's fail-safe on a stale reading. No
    # agents, no price rule, no validation layer.
    P1F: Policy(
        P1F,
        POLICY_LABELS[P1F],
        "fefo_rules",
        slotting.FEFO,
        "fixed_setpoint_failsafe",
    ),
    P2: Policy(P2, POLICY_LABELS[P2], "first_free", slotting.FIFO, "price_threshold"),
    P3: Policy(P3, POLICY_LABELS[P3], "first_free", slotting.FIFO, "agents_spread"),
    P3H: Policy(P3H, POLICY_LABELS[P3H], "first_free", slotting.FIFO, "agents_identical"),
    P4: Policy(
        P4,
        POLICY_LABELS[P4],
        "fefo_rules",
        slotting.FEFO,
        "agents_spread",
        validation=True,
        records="conservative",
    ),
    P4NV: Policy(
        P4NV,
        POLICY_LABELS[P4NV],
        "fefo_rules",
        slotting.FEFO,
        "agents_spread",
        validation=False,
        records="naive",
    ),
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
