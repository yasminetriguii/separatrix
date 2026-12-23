"""Minimal Azure Storage client that authenticates with a managed identity.

Uses only the standard library so the workload containers run on an unmodified
Python base image. Set STORAGE_ACCOUNT to enable uploads.
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from email.utils import formatdate

_token: tuple[str, float] = ("", 0.0)


def _bearer() -> str:
    global _token
    if _token[1] - time.time() < 300:
        url = (f"{os.environ['IDENTITY_ENDPOINT']}?api-version=2019-08-01"
               f"&resource=https://storage.azure.com/&client_id={os.environ['AZURE_CLIENT_ID']}")
        request = urllib.request.Request(
            url, headers={"X-IDENTITY-HEADER": os.environ["IDENTITY_HEADER"]})
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.load(response)
        _token = (body["access_token"], float(body["expires_on"]))
    return _token[0]


def _call(method: str, service: str, path: str, data: bytes, headers: dict) -> None:
    url = f"https://{os.environ['STORAGE_ACCOUNT']}.{service}.core.windows.net/{path}"
    for attempt in range(4):
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {_bearer()}",
            "x-ms-version": "2023-11-03",
            "x-ms-date": formatdate(usegmt=True),
            **headers,
        })
        try:
            with urllib.request.urlopen(request, timeout=30):
                return
        except urllib.error.HTTPError as error:
            if error.code < 500 and error.code != 429 or attempt == 3:
                raise
            time.sleep(2 ** attempt)


def upload_json(container: str, name: str, document: dict) -> None:
    _call("PUT", "blob", f"{container}/{name}", json.dumps(document).encode(),
          {"x-ms-blob-type": "BlockBlob", "Content-Type": "application/json"})


def enqueue(queue: str, message: dict) -> None:
    text = base64.b64encode(json.dumps(message).encode()).decode()
    body = f"<QueueMessage><MessageText>{text}</MessageText></QueueMessage>"
    _call("POST", "queue", f"{queue}/messages", body.encode(), {"Content-Type": "application/xml"})
