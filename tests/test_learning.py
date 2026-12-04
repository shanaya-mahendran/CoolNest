"""Gate G7: the learning loop converges on an injected hidden decay rate."""

from __future__ import annotations

import pytest

from learning import run_convergence_test


def test_estimate_converges_on_the_injected_rate(config):
    result = run_convergence_test(config)
    assert result.converged, (
        f"estimate {result.final_estimate:.3f} did not reach "
        f"{result.true_multiplier:.3f} within {result.tolerance}"
    )
    assert result.rejects > 0
    assert len(result.estimates) == result.batches + 1


def test_estimate_starts_at_one_and_moves_upwards(config):
    result = run_convergence_test(config)
    assert result.estimates[0] == pytest.approx(1.0)
    assert result.final_estimate > result.estimates[0]
    assert result.estimates[-1] == pytest.approx(result.final_estimate)


def test_convergence_is_reproducible(config):
    first = run_convergence_test(config, seed=7)
    second = run_convergence_test(config, seed=7)
    assert first.final_estimate == pytest.approx(second.final_estimate)
