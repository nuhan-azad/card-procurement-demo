"""Client for the documented baseline-forecast REST endpoints on Planning Analytics as a Service.

Documented endpoints (IBM Docs, "Baseline forecasting API endpoints for Planning Analytics as a
Service"), relative to https://<host>/api/<tenant>/v0/predict/api/v1/:

- GET  BaselineStatus/<id>     read-only status of a baseline forecast
- POST RunBaseline?id=...      run an EXISTING baseline forecast (writes values to the cube)
- POST ResetBaseline/<id>      reset a stuck baseline forecast

There is no documented endpoint that creates a baseline forecast, so creation stays a manual step
in Planning Analytics Workspace. Run and reset are writes and are gated like every other write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from .config import Settings
from .deploy_safety import check_write_allowed
from .errors import (
    AuthenticationError,
    ConfigError,
    CoPaError,
    NotFoundError,
    PermissionDeniedError,
    UnexpectedError,
    classify,
)

PREDICT_PATH = "/api/{tenant}/v0/predict/api/v1"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$")


@dataclass(frozen=True)
class ApiResult:
    http_status: int
    body: object  # parsed JSON, or text if the body was not JSON


def predict_root(settings: Settings) -> str:
    parsed = urlparse(settings.base_url)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2 or parts[0] != "api":
        raise ConfigError("PA_BASE_URL must look like https://<host>/api/<tenant>/v0/tm1/<db>/.")
    return f"{parsed.scheme}://{parsed.netloc}" + PREDICT_PATH.format(tenant=parts[1])


def check_baseline_id(baseline_id: str) -> str:
    if not _ID.match(baseline_id):
        raise ConfigError("A baseline id contains only letters, digits, '-' and '_' (6 to 64).")
    return baseline_id


def _request(
    settings: Settings, method: str, path: str, params: dict[str, str] | None = None
) -> ApiResult:
    try:
        response = requests.request(
            method,
            f"{predict_root(settings)}/{path}",
            params=params,
            auth=(settings.user, settings.api_key.reveal()),
            timeout=settings.timeout,
            verify=True,
        )
    except Exception as exc:
        raise classify(exc) from None
    try:
        body: object = response.json()
    except ValueError:
        body = response.text[:200]
    return ApiResult(response.status_code, body)


def api_error(result: ApiResult) -> CoPaError | None:
    """The forecast service reports its own code inside the JSON error, often with HTTP 400."""
    code = result.http_status
    if isinstance(result.body, dict) and isinstance(result.body.get("error"), dict):
        inner = result.body["error"]
        if isinstance(inner.get("code"), int):
            code = inner["code"]
    if result.http_status < 400 and code < 400:
        return None
    if code == 401:
        return AuthenticationError("The forecast service rejected the credentials.")
    if code == 403:
        return PermissionDeniedError("The forecast service refused the request.")
    if code == 404:
        return NotFoundError("No baseline forecast exists with that id (the service said so).")
    return UnexpectedError(f"The forecast service returned an error (code {code}).")


def baseline_status(settings: Settings, baseline_id: str) -> ApiResult:
    """Read-only."""
    return _request(settings, "GET", f"BaselineStatus/{check_baseline_id(baseline_id)}")


def run_baseline(
    settings: Settings, baseline_id: str, start: str, end: str, dry_run: bool = True
) -> ApiResult | None:
    """Run an existing baseline forecast. Returns None on a dry run (nothing is sent)."""
    check_baseline_id(baseline_id)
    if not start or not end:
        raise ConfigError("Both a start and an end period tuple are required.")
    check_write_allowed(settings, dry_run=dry_run)
    if dry_run:
        return None
    return _request(
        settings,
        "POST",
        "RunBaseline",
        {"id": baseline_id, "startDate": start, "endDate": end},
    )


def reset_baseline(settings: Settings, baseline_id: str, dry_run: bool = True) -> ApiResult | None:
    check_baseline_id(baseline_id)
    check_write_allowed(settings, dry_run=dry_run)
    if dry_run:
        return None
    return _request(settings, "POST", f"ResetBaseline/{baseline_id}")
