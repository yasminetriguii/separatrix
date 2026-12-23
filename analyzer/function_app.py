"""HTTP API and queue-driven assessment for Separatrix."""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

import azure.functions as func

from separatrix.assess import assess
from separatrix.fluid import (VULNERABLE, equilibria, safeguards, separatrix,
                              surge_tolerance)
from separatrix.markov import risk_surface
from separatrix.model import ServiceParams

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

FIELDS = {"arrival_rate": (0.1, 500.0), "service_rate": (0.1, 1000.0), "workers": (1, 64),
          "timeout": (0.05, 30.0), "max_retries": (0, 10), "backoff": (0.0, 60.0)}
SURGE_FACTORS = (1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0)
IDENTIFIER = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def reply(document, status: int = 200) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(document), status_code=status,
                             mimetype="application/json",
                             headers={"X-Content-Type-Options": "nosniff"})


def parse_params(body: dict) -> ServiceParams:
    values = {}
    for name, (low, high) in FIELDS.items():
        if name not in body:
            raise ValueError(f"missing field: {name}")
        value = body[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number")
        if not low <= value <= high:
            raise ValueError(f"{name} must be between {low} and {high}")
        values[name] = int(value) if name in ("workers", "max_retries") else float(value)
    return ServiceParams(**values)


@lru_cache(maxsize=256)
def analysis(params: ServiceParams) -> dict:
    eq = equilibria(params)
    result = {"parameters": params.to_dict(), "utilization": params.utilization,
              "regime": eq.regime, "healthy": eq.healthy, "saddle": eq.saddle,
              "safeguards": safeguards(params),
              "tolerance": [{"factor": f, "seconds": surge_tolerance(params, f, 120.0)}
                            for f in SURGE_FACTORS]}
    if eq.regime == VULNERABLE:
        curve = separatrix(params)
        step = max(1, len(curve) // 200)
        result["separatrix"] = curve[::step].round(3).tolist()
    return result


@lru_cache(maxsize=8)
def cached_risk(params: ServiceParams):
    return risk_surface(params)


def container(name: str):
    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import ContainerClient

    return ContainerClient(f"https://{os.environ['DATA_ACCOUNT']}.blob.core.windows.net", name,
                           credential=DefaultAzureCredential(
                               managed_identity_client_id=os.environ.get("AZURE_CLIENT_ID")))


# An empty route is not served at the site root; an optional zero-length segment is.
@app.route(route="{root:maxlength(0)?}", methods=["GET"])
def home(req: func.HttpRequest) -> func.HttpResponse:
    page = (Path(__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
    return func.HttpResponse(page, mimetype="text/html")


@app.route(route="api/health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    return reply({"status": "ok"})


@app.route(route="api/analyze", methods=["POST"])
def analyze(req: func.HttpRequest) -> func.HttpResponse:
    try:
        return reply(analysis(parse_params(req.get_json())))
    except (ValueError, TypeError) as error:
        return reply({"error": str(error)}, 400)


@app.route(route="api/risk", methods=["POST"])
def risk(req: func.HttpRequest) -> func.HttpResponse:
    try:
        body = req.get_json()
        params = parse_params(body)
        backlog, orbit = float(body["backlog"]), float(body["orbit"])
        surface = cached_risk(params)
    except KeyError as error:
        return reply({"error": f"missing field: {error.args[0]}"}, 400)
    except (ValueError, TypeError) as error:
        return reply({"error": str(error)}, 400)
    return reply({"collapse_probability": surface.at(backlog, orbit),
                  "mean_time_to_collapse_seconds": surface.mean_time_to_collapse})


@app.route(route="api/experiments", methods=["GET"])
def experiments(req: func.HttpRequest) -> func.HttpResponse:
    client = container("results")
    rows = [json.loads(client.download_blob(blob.name).readall())
            for blob in client.list_blobs()]
    return reply(sorted(rows, key=lambda row: row["id"]))


@app.route(route="api/experiments/{id}", methods=["GET"])
def experiment(req: func.HttpRequest) -> func.HttpResponse:
    from azure.core.exceptions import ResourceNotFoundError

    identifier = req.route_params["id"]
    if not IDENTIFIER.match(identifier):
        return reply({"error": "invalid id"}, 400)
    try:
        raw = container("experiments").download_blob(f"{identifier}.json").readall()
    except ResourceNotFoundError:
        return reply({"error": "not found"}, 404)
    return reply(json.loads(raw))


@app.queue_trigger(arg_name="message", queue_name="assessments",
                   connection="AzureWebJobsStorage")
def assess_experiment(message: func.QueueMessage) -> None:
    identifier = json.loads(message.get_body())["id"]
    if not IDENTIFIER.match(identifier):
        raise ValueError("invalid experiment id")
    document = json.loads(
        container("experiments").download_blob(f"{identifier}.json").readall())
    result = assess(document)
    container("results").upload_blob(f"{identifier}.json", json.dumps(result), overwrite=True)
    logging.info("assessment %s", json.dumps({k: result[k] for k in (
        "id", "surge_duration", "predicted_tolerance", "predicted_collapse",
        "observed_collapse", "agrees")}))
