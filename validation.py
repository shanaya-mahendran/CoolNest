"""WP3: the sensor validation layer, used by P4 only (P4nv is the ablation).

Per zone, per tick, five checks:

* **range**   -- a reading outside -5..45 C is not weather.
* **missing** -- no reading at all.
* **stuck**   -- 8 or more identical consecutive readings while the sensor has
  noise (with sigma > 0, eight identical values is a coincidence of about 1e-14).
* **rate**    -- a jump larger than the physically possible per-tick change. The
  bound is *derived* from the thermal parameters (UA, C, the hottest outside air
  in the scenario, the door impulse), not typed in; see ``rate_bound_c``.
* **residual** -- the reading sits more than 1.5 C away from the estimator for 3
  consecutive ticks.

The estimator is a first-order observer on the same lumped model the physics
uses: it steps the thermal model with the cooling stages the controller just
chose, the outside air and the *expected* door load (a controller cannot see a
door opening before it happens), then absorbs a fraction ``k`` of each valid
reading.

Output per zone: the control temperature, the status (OK / ESTIMATE /
FAULT-SUSPECT) and the age since the last valid reading. While a zone is not OK
the controller uses the estimate and the policy adds the safety margin to the
coast ceiling and the override trigger. Recovery needs 4 consecutive valid
readings within 1.0 C of the estimate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import thermal
from model import Zone
from params import Config
from sensors import SensorReading

OK = "OK"
ESTIMATE = "ESTIMATE"
SUSPECT = "FAULT-SUSPECT"
STATUSES: tuple[str, ...] = (OK, ESTIMATE, SUSPECT)


@dataclass(frozen=True)
class ValidationResult:
    """What the controller should use for this zone on this tick."""

    control_c: float
    status: str
    margin_c: float
    checks: tuple[str, ...]
    newly_flagged: bool
    age_h: float


def expected_door_load_w(zone: Zone) -> float:
    """Mean door heat expressed as a steady load, for the estimator only."""
    return zone.door_openings_per_h * zone.door_heat_j / 3600.0


def rate_bound_c(
    config: Config,
    zones: dict[str, Zone],
    outside_max_c: float,
    dt_h: float,
    capacities_j_per_k: dict[str, float] | None = None,
) -> float:
    """The largest temperature change one tick can physically produce.

    Door impulse plus the drift towards the hottest achievable steady state with
    the compressor off: ``(T_inf - band_min) * (1 - exp(-dt/tau))``. Computed for
    the fastest-responding zone, then multiplied by the configured margin (1.0 =
    no extra slack).
    """
    dt_s = float(dt_h) * 3600.0
    margin = float(config.get("v3.validation.rate_margin"))
    bound = 0.0
    for zone in zones.values():
        capacity = float(
            capacities_j_per_k.get(zone.id, zone.thermal_capacity_j_per_k)
            if capacities_j_per_k
            else zone.thermal_capacity_j_per_k
        )
        if capacity <= 0 or zone.ua_w_per_k <= 0:
            continue
        tau_s = capacity / zone.ua_w_per_k
        t_inf = float(outside_max_c) + zone.product_heat_w / zone.ua_w_per_k
        drift = abs(t_inf - zone.band_min_c) * (1.0 - math.exp(-dt_s / tau_s))
        impulse = zone.door_heat_j / capacity
        bound = max(bound, drift + impulse)
    return bound * margin


class Validator:
    """Per-zone estimator plus the five checks; one instance per P4 run."""

    def __init__(
        self,
        config: Config,
        zones: dict[str, Zone],
        outside_max_c: float,
        dt_h: float,
        noise_sigma_c: float,
    ) -> None:
        self.config = config
        self.dt_h = float(dt_h)
        self.sigma = float(noise_sigma_c)
        self.outside_max_c = float(outside_max_c)
        # The derived bound applies to the *true* temperature; the check runs on a
        # noisy reading, where one tick of noise alone is sigma*sqrt(2) ~ 0.21 C.
        # The threshold therefore uses the larger of the derived physical bound and
        # the brief's plausible-change value (1.0 C/tick). With sigma 0.15 that is
        # 4.8 noise sigmas, so ordinary noise can never trip it, and it stays a
        # physical limit rather than a tuned knob.
        self.derived_rate_bound = rate_bound_c(config, zones, outside_max_c, dt_h)
        self.plausible_rate = float(
            config.get("v3.validation.plausible_rate_c_per_tick")
        )
        self.rate_bound = max(self.derived_rate_bound, self.plausible_rate)
        self.stuck_ticks = int(config.get("v3.validation.stuck_run_ticks"))
        self.residual_limit = float(config.get("v3.validation.residual_limit_c"))
        self.residual_ticks = int(config.get("v3.validation.residual_ticks"))
        self.gain = float(config.get("v3.validation.estimator_gain"))
        self.margin = float(config.get("v3.validation.safety_margin_c"))
        self.recover_ticks = int(config.get("v3.validation.recover_ticks"))
        self.recover_tolerance = float(config.get("v3.validation.recover_tolerance_c"))
        self.min_c = float(config.get("v3.validation.range_min_c"))
        self.max_c = float(config.get("v3.validation.range_max_c"))
        self._est: dict[str, float] = {z.id: z.temp_c for z in zones.values()}
        self._status: dict[str, str] = {z.id: OK for z in zones.values()}
        self._valid_run: dict[str, int] = {z.id: 0 for z in zones.values()}
        self._residual_run: dict[str, int] = {z.id: 0 for z in zones.values()}
        self._flagged: dict[str, bool] = {z.id: False for z in zones.values()}
        self._age_h: dict[str, float] = {z.id: 0.0 for z in zones.values()}
        self._previous: dict[str, float | None] = {z.id: None for z in zones.values()}

    # -- the observer ----------------------------------------------------
    def _predict(self, zone: Zone, outside_c: float, stages_on: int, capacity_c: float) -> float:
        q_cool_w = thermal.q_cool(zone.stage_capacities_w, stages_on)
        q_load_w = zone.product_heat_w + expected_door_load_w(zone)
        return thermal.zone_temperature_step(
            temp_c=self._est[zone.id],
            dt_s=self.dt_h * 3600.0,
            outside_c=outside_c,
            ua_w_per_k=zone.ua_w_per_k,
            thermal_capacity_j_per_k=capacity_c,
            q_load_w=q_load_w,
            q_cool_w=q_cool_w,
        )

    def step(
        self,
        zone: Zone,
        reading: SensorReading,
        outside_c: float,
        stages_on: int,
        capacity_c: float,
    ) -> ValidationResult:
        """Advance the estimator for one zone, run the checks, return the usable value."""
        zone_id = zone.id
        predicted = self._predict(zone, outside_c, stages_on, capacity_c)
        checks: list[str] = []
        value = reading.reading

        if value is None:
            checks.append("missing")
            self._previous[zone_id] = None  # do not rate-check the first value back
        else:
            value = float(value)
            if not (self.min_c <= value <= self.max_c):
                checks.append("out of range")
            if self.sigma > 0 and reading.identical_ticks >= self.stuck_ticks:
                checks.append("stuck")
            previous = self._previous[zone_id]
            if previous is not None and abs(value - previous) > self.rate_bound:
                checks.append("rate of change")
            if abs(value - predicted) > self.residual_limit:
                self._residual_run[zone_id] += 1
            else:
                self._residual_run[zone_id] = 0
            if self._residual_run[zone_id] >= self.residual_ticks:
                checks.append("residual")
            # v4: a single reading more than 5 sigma from the estimator is a
            # spike. Under Gaussian noise the two-sided false-alarm probability
            # is 5.7e-7 per tick, below 1e-6; ordinary model error is checked by
            # the F false-alarm rate, not assumed away.
            if bool(self.config.get("v4.sensor.spike_enabled")) and self.sigma > 0:
                limit = float(self.config.get("v4.sensor.spike_sigma")) * self.sigma
                if abs(value - predicted) > limit:
                    checks.append("spike")
            self._previous[zone_id] = value

        newly_flagged = False
        if checks:
            # Not trusted: the estimate propagates through the thermal model and
            # the policy tightens its safety limits by the margin.
            self._est[zone_id] = predicted
            self._valid_run[zone_id] = 0
            self._age_h[zone_id] += self.dt_h
            if not self._flagged[zone_id]:
                newly_flagged = True
                self._flagged[zone_id] = True
            self._status[zone_id] = SUSPECT
            status = SUSPECT
            control = predicted
            margin = self.margin
        else:
            # A valid reading: absorb it with the first-order observer.
            estimate = predicted + self.gain * (float(value) - predicted)
            self._est[zone_id] = estimate
            close_enough = abs(float(value) - predicted) <= self.recover_tolerance
            self._valid_run[zone_id] = self._valid_run[zone_id] + 1 if close_enough else 0
            self._age_h[zone_id] = 0.0
            if self._flagged[zone_id]:
                if self._valid_run[zone_id] >= self.recover_ticks:
                    self._flagged[zone_id] = False
                    status = OK
                else:
                    status = ESTIMATE
            else:
                status = OK
            self._status[zone_id] = status
            control = float(value) if status == OK else estimate
            margin = 0.0 if status == OK else self.margin
        return ValidationResult(
            control_c=control,
            status=status,
            margin_c=margin,
            checks=tuple(checks),
            newly_flagged=newly_flagged,
            age_h=self._age_h[zone_id],
        )

    @property
    def estimate(self) -> dict[str, float]:
        return dict(self._est)
