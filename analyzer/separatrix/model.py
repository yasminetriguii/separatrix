"""Service parameters and the timeout probability that couples queueing to retries."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.special import gammainc, gammaincc


@dataclass(frozen=True)
class ServiceParams:
    """A FIFO service with `workers` servers and clients that time out and retry.

    Rates are per second and durations are in seconds. The server does not learn
    that a client has given up, so abandoned requests still consume capacity.
    """

    arrival_rate: float
    service_rate: float
    workers: int
    timeout: float
    max_retries: int
    backoff: float

    def __post_init__(self) -> None:
        for name in ("arrival_rate", "service_rate", "timeout"):
            value = getattr(self, name)
            if not np.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number")
        if self.workers < 1 or self.max_retries < 0:
            raise ValueError("workers must be >= 1 and max_retries >= 0")
        if not np.isfinite(self.backoff) or self.backoff < 0:
            raise ValueError("backoff must be a non-negative finite number")

    @property
    def capacity(self) -> float:
        return self.workers * self.service_rate

    @property
    def utilization(self) -> float:
        return self.arrival_rate / self.capacity

    @property
    def retry_fraction(self) -> float:
        """Probability gamma that a failed attempt is retried.

        Chosen so total offered load is lambda / (1 - gamma * p), which equals
        lambda * (max_retries + 1) when every attempt fails (p = 1).
        """
        return self.max_retries / (self.max_retries + 1)

    @property
    def orbit_rate(self) -> float:
        """Rate at which a client waiting to retry re-enters the queue."""
        return 1.0 / (self.timeout + self.backoff)

    def with_arrival_rate(self, rate: float) -> "ServiceParams":
        return replace(self, arrival_rate=rate)

    def to_dict(self) -> dict:
        return asdict(self)


def timeout_probability(params: ServiceParams, backlog) -> np.ndarray:
    """P(an arrival that finds `backlog` requests in the system misses its timeout).

    The sojourn time is W + X, where W is Gamma(n, c*mu) with n = backlog - c + 1
    departures to wait for, and X is Exp(mu). The closed form follows by
    conditioning on W; it is extended to real-valued backlog for the fluid model.
    """
    q = np.asarray(backlog, dtype=float)
    n = np.maximum(q - params.workers + 1.0, 0.0)
    mu, tau, total = params.service_rate, params.timeout, params.capacity
    result = np.full(q.shape, np.exp(-mu * tau))
    waiting = n > 0
    if not np.any(waiting):
        return result
    shape = n[waiting]
    if params.workers == 1:
        result[waiting] = gammaincc(shape + 1.0, mu * tau)
        return result
    late_wait = gammaincc(shape, total * tau)
    on_time_wait = gammainc(shape, (total - mu) * tau)
    with np.errstate(divide="ignore"):
        log_term = (
            shape * np.log(total / (total - mu)) - mu * tau + np.log(on_time_wait)
        )
    result[waiting] = np.clip(late_wait + np.exp(log_term), 0.0, 1.0)
    return result
