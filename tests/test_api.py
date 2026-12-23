import json

import azure.functions as func
import pytest

import function_app

VALID = {"arrival_rate": 56, "service_rate": 10, "workers": 8,
         "timeout": 2, "max_retries": 3, "backoff": 0.5}


def post(handler, body):
    request = func.HttpRequest("POST", "/", body=json.dumps(body).encode())
    response = handler.build().get_user_function()(request)
    return response.status_code, json.loads(response.get_body())


def test_analyze_returns_complete_result():
    status, body = post(function_app.analyze, VALID)
    assert status == 200 and body["regime"] == "vulnerable"
    assert body["saddle"][0] == pytest.approx(156.25, abs=0.1)
    assert len(body["separatrix"]) > 50


def test_analyze_handles_stable_service():
    status, body = post(function_app.analyze, {**VALID, "arrival_rate": 15})
    assert status == 200 and body["regime"] == "stable" and "separatrix" not in body


@pytest.mark.parametrize("change", [
    {"workers": 1000}, {"timeout": "2"}, {"arrival_rate": True}, {"backoff": -1}])
def test_analyze_rejects_bad_input(change):
    assert post(function_app.analyze, {**VALID, **change})[0] == 400


def test_risk_requires_state_and_returns_probability():
    assert post(function_app.risk, VALID)[0] == 400
    status, body = post(function_app.risk, {**VALID, "backlog": 156, "orbit": 60})
    assert status == 200 and 0.3 < body["collapse_probability"] < 0.7
