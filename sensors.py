"""WP1: the per-zone sensor model and its fault generator.

A sensor sample is ``reading = true temperature + Gaussian noise``. The noise
sigma is a scenario property: 0.0 in A-E (so the frozen v2 record is reproduced
exactly) and 0.15 C in F (ASSUMPTION, see config.yaml).

Faults come from their **own** seeded RNG stream. For a given (scenario, seed)
the schedule is identical for every policy, and because the stream is spawned
from the seed rather than shared with arrivals, doors or orders, adding it cannot
move a single existing draw (``SeedSequence.spawn(4)`` leaves children 0-2
unchanged).

Three fault types, one instance of each per zone in scenario F:

* ``dropout``  -- no reading at all for 6 h.
* ``stuck``    -- the reading freezes at its pre-fault value for 4 h.
* ``spike``    -- a 12 h window in which every tick has a 2 % chance of a
  single-tick +/-1.0 C offset.

The windows start inside the first, second and last third of the run, so they
never overlap by construction rather than by rejection sampling.

This module holds *measurements only*. What a controller does with a bad reading
(hold the last value, pass it through, run a fail-safe stage, estimate) belongs to
the policy, and the validation layer lives in ``validation.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from params import Config

DROPOUT = "dropout"
STUCK = "stuck"
SPIKE = "spike"
FAULT_TYPES: tuple[str, ...] = (DROPOUT, STUCK, SPIKE)


@dataclass(frozen=True)
class Fault:
    """One ground-truth fault window on one zone."""

    kind: str
    zone_id: str
    start_h: float
    end_h: float

    def contains(self, t_h: float) -> bool:
        return self.start_h <= float(t_h) < self.end_h

    @property
    def duration_h(self) -> float:
        return self.end_h - self.start_h


def fault_schedule(
    config: Config,
    zone_ids: list[str] | tuple[str, ...],
    rng: np.random.Generator,
    start_h: float,
    days: float,
) -> tuple[Fault, ...]:
    """One dropout, one stuck window and one spike window per zone.

    Each window starts inside its own third of the run (``v3.sensors.
    third_window_frac``), which is what makes the windows non-overlapping.
    Drawing order is sorted by zone id so the schedule is reproducible.
    """
    frac = [float(v) for v in config.get("v3.sensors.third_window_frac")]
    if len(frac) != 6:
        raise ValueError("v3.sensors.third_window_frac must hold 6 numbers")
    run_h = float(days) * 24.0
    lengths = {
        DROPOUT: float(config.get("v3.sensors.dropout_h")),
        STUCK: float(config.get("v3.sensors.stuck_h")),
        SPIKE: float(config.get("v3.sensors.spike_window_h")),
    }
    spans = (
        (DROPOUT, frac[0], frac[1]),
        (STUCK, frac[2], frac[3]),
        (SPIKE, frac[4], frac[5]),
    )
    faults: list[Fault] = []
    for zone_id in sorted(zone_ids):
        for kind, low, high in spans:
            start = float(start_h) + float(rng.uniform(low, high)) * run_h
            faults.append(Fault(kind, zone_id, start, start + lengths[kind]))
    return tuple(faults)


@dataclass(frozen=True)
class SensorReading:
    """What the instrumentation reports for one zone on one tick.

    ``reading`` is ``None`` during a dropout. ``last_valid`` is the most recent
    usable value (the unity of a naive thermostat's hold). ``stale_h`` counts how
    long the reading has been missing or unchanged, which is the quantity P0f's
    fail-safe heuristic watches. ``identical_ticks`` counts consecutive identical
    readings, which is the stuck check's input. ``fault_kind`` is ground truth and
    is used only for logging and the detection metrics, never by a controller.
    """

    reading: float | None
    last_valid: float
    stale_h: float
    identical_ticks: int
    fault_kind: str

    @property
    def usable(self) -> bool:
        return self.reading is not None


class SensorSuite:
    """Samples every zone once per tick and applies the pre-generated faults."""

    def __init__(
        self,
        config: Config,
        noise_sigma_c: float,
        faults: tuple[Fault, ...],
        initial_temps: dict[str, float],
        dt_h: float,
    ) -> None:
        self.config = config
        self.sigma = max(0.0, float(noise_sigma_c))
        self.faults = tuple(faults)
        self.dt_h = float(dt_h)
        if self.dt_h <= 0:
            raise ValueError("sensor dt_h must be positive")
        self._last_valid: dict[str, float] = dict(initial_temps)
        self._previous: dict[str, float | None] = {zone: None for zone in initial_temps}
        self._identical: dict[str, int] = {zone: 0 for zone in initial_temps}
        self._missing_ticks: dict[str, int] = {zone: 0 for zone in initial_temps}
        self._stuck_value: dict[str, float | None] = {}
        self._stuck_window: dict[str, str] = {}
        # Latest sample per zone, so the caller can read it after stepping.
        self.current: dict[str, SensorReading] = {}

    @property
    def active(self) -> bool:
        """True when the suite can actually disagree with the truth."""
        return self.sigma > 0.0 or bool(self.faults)

    def _kind_at(self, zone_id: str, t_h: float) -> str:
        for fault in self.faults:
            if fault.zone_id == zone_id and fault.contains(t_h):
                return fault.kind
        return ""

    def step(
        self,
        t_h: float,
        truth_c: dict[str, float],
        rng: np.random.Generator,
    ) -> dict[str, SensorReading]:
        """Sample every zone at ``t_h`` and return the readings by zone id."""
        sigma = self.sigma
        spike_prob = float(self.config.get("v3.sensors.spike_prob_per_tick"))
        spike_size = float(self.config.get("v3.sensors.spike_magnitude_c"))
        readings: dict[str, SensorReading] = {}
        for zone_id in sorted(truth_c):
            true_c = float(truth_c[zone_id])
            kind = self._kind_at(zone_id, t_h)
            value: float | None = true_c + (float(rng.normal(0.0, sigma)) if sigma > 0 else 0.0)

            if kind == DROPOUT:
                value = None
            elif kind == STUCK:
                # Freeze at the value the sensor held when the fault began.
                key = f"{zone_id}|{t_h:.6f}"
                if self._stuck_window.get(zone_id) != "open":
                    self._stuck_value[zone_id] = self._last_valid.get(zone_id, true_c)
                    self._stuck_window[zone_id] = "open"
                value = self._stuck_value.get(zone_id, true_c)
            else:
                self._stuck_window.pop(zone_id, None)
                if kind == SPIKE and spike_prob > 0 and float(rng.random()) < spike_prob:
                    sign = 1.0 if float(rng.random()) < 0.5 else -1.0
                    value = float(value) + sign * spike_size

            previous = self._previous.get(zone_id)
            if value is None:
                self._missing_ticks[zone_id] = self._missing_ticks.get(zone_id, 0) + 1
                self._identical[zone_id] = 0
            else:
                self._missing_ticks[zone_id] = 0
                if previous is not None and float(previous) == float(value):
                    self._identical[zone_id] = self._identical.get(zone_id, 0) + 1
                else:
                    self._identical[zone_id] = 1
                self._last_valid[zone_id] = float(value)
            self._previous[zone_id] = value if value is None else float(value)

            missing_ticks = self._missing_ticks.get(zone_id, 0)
            # "Unchanged" also counts as stale for the fail-safe heuristic: an
            # unchanging probe is exactly what a stuck sensor looks like.
            unchanged_ticks = max(0, self._identical.get(zone_id, 0) - 1)
            stale_ticks = max(missing_ticks, unchanged_ticks)
            readings[zone_id] = SensorReading(
                reading=(None if value is None else float(value)),
                last_valid=float(self._last_valid.get(zone_id, true_c)),
                stale_h=stale_ticks * self.dt_h,
                identical_ticks=int(self._identical.get(zone_id, 0)),
                fault_kind=kind,
            )
        self.current = readings
        return readings
