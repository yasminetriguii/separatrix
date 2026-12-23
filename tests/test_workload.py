import asyncio

import pytest

import loadgen
import target


async def _run(config, monkeypatch):
    server = await asyncio.start_server(target.handle, "127.0.0.1", 0)
    monkeypatch.setattr(loadgen, "HOST", "127.0.0.1")
    monkeypatch.setattr(loadgen, "PORT", server.sockets[0].getsockname()[1])
    async with server:
        return await loadgen.Experiment(config).run()


def test_healthy_run_serves_all_requests(monkeypatch):
    result = asyncio.run(_run({"arrival_rate": 20, "horizon": 6, "surge_factor": 1.0}, monkeypatch))
    assert sum(result["errors"]) == 0
    assert sum(result["goodput"]) >= 0.9 * sum(result["fresh"])


def test_abandoned_requests_stay_queued(monkeypatch):
    result = asyncio.run(_run({"arrival_rate": 40, "service_rate": 1.0, "timeout": 0.3,
                               "workers": 2, "horizon": 5}, monkeypatch))
    assert result["server"]["backlog"] > 100


def test_queue_limit_rejects_excess(monkeypatch):
    result = asyncio.run(_run({"arrival_rate": 40, "service_rate": 1.0, "workers": 2,
                               "queue_limit": 5, "horizon": 4}, monkeypatch))
    assert result["server"]["rejected"] > 0 and max(result["backlog"]) <= 5
