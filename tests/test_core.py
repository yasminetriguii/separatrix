
import numpy as np
import pytest

from separatrix.assess import assess, estimate_params
from separatrix.fluid import (STABLE, VULNERABLE, collapses, equilibria, rhs, safeguards,
                              separatrix, surge_state, surge_tolerance)
from separatrix.markov import generator, risk_surface
from separatrix.model import ServiceParams, timeout_probability
from separatrix.simulate import Safeguard, simulate

BASE = ServiceParams(56, 10, 8, 2.0, 3, 0.5)
SMALL = ServiceParams(15, 10, 2, 0.8, 3, 0.3)


@pytest.mark.parametrize("workers,backlog", [(1, 5), (8, 3), (8, 120), (8, 156), (8, 170)])
def test_timeout_probability_matches_sampling(workers, backlog):
    params = ServiceParams(5, 10, workers, 2.0 if workers > 1 else 0.6, 3, 0.5)
    rng = np.random.default_rng(0)
    waits = max(backlog - workers + 1, 0)
    wait = rng.gamma(waits, 1 / params.capacity, 200_000) if waits else 0.0
    sampled = np.mean(wait + rng.exponential(0.1, 200_000) > params.timeout)
    assert timeout_probability(params, [backlog])[0] == pytest.approx(sampled, abs=0.005)


def test_timeout_probability_is_monotone_and_finite():
    values = timeout_probability(BASE, np.linspace(0, 20_000, 5_000))
    assert np.all(np.isfinite(values)) and np.all(np.diff(values) >= -1e-9)
    assert values[-1] == pytest.approx(1.0)


def test_saddle_is_an_equilibrium_that_uses_exactly_the_spare_capacity():
    eq = equilibria(BASE)
    assert eq.regime == VULNERABLE
    assert np.allclose(rhs(BASE, *eq.saddle), 0, atol=1e-6)
    assert BASE.orbit_rate * eq.saddle[1] == pytest.approx(BASE.capacity - BASE.arrival_rate)


def test_regime_boundary_is_capacity_over_attempts():
    edge = safeguards(BASE)["max_safe_arrival_rate"]
    assert equilibria(BASE.with_arrival_rate(edge * 0.99)).regime == STABLE
    assert equilibria(BASE.with_arrival_rate(edge * 1.01)).regime == VULNERABLE


def test_separatrix_divides_recovery_from_collapse():
    curve = separatrix(BASE)
    for q in (60.0, 120.0, 150.0):
        o = np.interp(q, curve[:, 0], curve[:, 1])
        assert not collapses(BASE, q, o * 0.97)
        assert collapses(BASE, q, o * 1.03)


@pytest.mark.parametrize("params,factor", [
    (BASE, 2.0), (BASE, 4.0), (BASE.with_arrival_rate(48), 2.0),
    (ServiceParams(70, 5, 20, 2.0, 1, 3.0), 2.5)])
def test_tolerance_agrees_with_direct_recovery_check(params, factor):
    limit = surge_tolerance(params, factor)
    assert not collapses(params, *surge_state(params, factor, 0.98 * limit))
    assert collapses(params, *surge_state(params, factor, 1.02 * limit))


def test_tolerance_matches_simulation():
    limit = surge_tolerance(BASE, 2.0)
    outcomes = {scale: np.mean([
        simulate(BASE, 90, seed, (15, scale * limit, 2.0)).collapsed(BASE)
        for seed in range(20)]) for scale in (0.5, 1.7)}
    assert outcomes[0.5] <= 0.1 and outcomes[1.7] >= 0.9


def test_generator_rows_sum_to_zero():
    matrix = generator(SMALL, 25, 20)
    assert np.allclose(matrix.sum(axis=1), 0, atol=1e-9)


def test_collapse_time_matches_simulation():
    surface = risk_surface(SMALL)
    boundary = surface.probability.shape[0] - 1
    times = []
    for seed in range(40):
        run = simulate(SMALL, 1500, seed)
        hit = np.nonzero(run.backlog >= boundary)[0]
        times.append(hit[0] if hit.size else 1500)
    assert surface.mean_time_to_collapse == pytest.approx(np.mean(times), rel=0.5)


def test_collapse_probability_near_half_at_saddle():
    surface = risk_surface(BASE)
    assert 0.35 < surface.at(*equilibria(BASE).saddle) < 0.65
    assert surface.at(6, 0) < 1e-6 and surface.at(260, 150) > 0.99


@pytest.mark.parametrize("safeguard", [
    Safeguard(retry_budget=0.2), Safeguard(queue_limit=78), Safeguard(max_wait=1.5)])
def test_safeguards_restore_service(safeguard):
    surge = (15, 10.0, 2.0)
    assert simulate(BASE, 120, 1, surge).collapsed(BASE)
    assert not simulate(BASE, 120, 1, surge, safeguard).collapsed(BASE)


def test_discarding_only_expired_requests_does_not_restore_service():
    guard = Safeguard(max_wait=BASE.timeout)
    assert simulate(BASE, 120, 1, (15, 10.0, 2.0), guard).collapsed(BASE)


@pytest.mark.parametrize("change", [
    {"arrival_rate": 0}, {"timeout": float("nan")}, {"workers": 0}, {"max_retries": -1}])
def test_invalid_parameters_are_rejected(change):
    with pytest.raises(ValueError):
        ServiceParams(**{**BASE.to_dict(), **change})


def _document(duration, goodput_tail):
    config = {"workers": 8, "timeout": 2.0, "max_retries": 3, "backoff": 0.5,
              "surge_start": 15, "surge_duration": duration, "surge_factor": 2.0,
              "retry_budget": None, "queue_limit": None, "max_wait": None, "horizon": 75}
    return {"id": "t", "config": config, "fresh": [56] * 75, "backlog": [6] * 75,
            "goodput": [56] * 40 + [goodput_tail] * 35,
            "server": {"completed": 4000, "busy_seconds": 400.0}}


def test_assessment_calibrates_and_compares():
    assert estimate_params(_document(2.0, 56)).service_rate == pytest.approx(10.0)
    assert assess(_document(2.0, 56))["agrees"]
    failed = assess(_document(9.0, 0))
    assert failed["predicted_collapse"] and failed["observed_collapse"]
    assert not assess(_document(2.0, 0))["agrees"]
