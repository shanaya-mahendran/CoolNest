"""Learning loop: a per-crop correction factor on the decay rate.

The engine accumulates damage at ``k / L(T)`` where ``k`` starts at 1.0. Each
dispatch gives a reject observation: how much of the modelled life was actually
used. Rejects feed an exponential smoothing update (alpha = 0.2, from config).

The loop is demonstrated without fake field data: a hidden *true* decay rate is
injected into a synthetic dispatch stream and the estimate must converge towards
it. The shelf-life page plots the trajectory; the test asserts convergence.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from params import Config


@dataclass(frozen=True)
class ConvergenceResult:
    true_multiplier: float
    final_estimate: float
    estimates: list[float]
    rejects: int
    batches: int
    tolerance: float

    @property
    def converged(self) -> bool:
        return abs(self.final_estimate - self.true_multiplier) <= self.tolerance


def run_convergence_test(
    config: Config,
    seed: int = 11,
    batches: int = 240,
    noise: float = 0.02,
) -> ConvergenceResult:
    """Inject a hidden true decay rate and learn it back from dispatch rejects.

    Each synthetic batch spends ``dwell`` hours at a constant reference
    temperature. The true damage is ``true_multiplier * dwell / L_ref`` and the
    modelled damage is ``estimate * dwell / L_ref``, so the observation at
    dispatch is the ratio of the two, with a little measurement noise.
    """
    alpha = float(config.get("learning.alpha"))
    if not 0.0 < alpha <= 1.0:
        raise ValueError("learning.alpha must be in (0, 1]")
    true_multiplier = float(config.get("learning.true_decay_multiplier"))
    tolerance = float(config.get("learning.convergence_tolerance"))
    reference_life = 240.0
    rng = np.random.default_rng(int(seed))

    estimate = 1.0
    estimates = [estimate]
    rejects = 0
    for _ in range(int(batches)):
        dwell_h = float(rng.uniform(24.0, 120.0))
        true_loss = min(0.999, true_multiplier * dwell_h / reference_life)
        predicted_loss = min(0.999, max(1e-6, estimate * dwell_h / reference_life))
        observation = min(4.0, true_loss / predicted_loss) * (1.0 + rng.normal(0.0, noise))
        observation = max(1e-3, observation)
        # Multiplicative smoothing: k <- (1-a)k + a*g, which converges to g.
        estimate = estimate * ((1.0 - alpha) + alpha * observation)
        estimates.append(estimate)
        # a reject is a dispatch where the true life was clearly shorter than predicted
        if observation > 1.0 + 0.05:
            rejects += 1
    return ConvergenceResult(
        true_multiplier=true_multiplier,
        final_estimate=estimate,
        estimates=estimates,
        rejects=rejects,
        batches=int(batches),
        tolerance=tolerance,
    )
