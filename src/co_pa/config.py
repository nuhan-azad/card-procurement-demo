"""Configuration loading and validation.

Precedence (lowest to highest): `config/environment.yaml`, `.env`, process environment.
Secrets are only ever held in :class:`Secret`, which masks itself everywhere.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml
from dotenv import dotenv_values

from .errors import MASK, ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_YAML_FILE = PROJECT_ROOT / "config" / "environment.yaml"

SAAS_DOMAIN = "planninganalytics.saas.ibm.com"
REQUIRED_USER = "apikey"
DEFAULT_TIMEOUT = 120.0
DEFAULT_SESSION_CONTEXT = "CO_card_optimization"

_PLACEHOLDER = re.compile(r"[<>]|changeme|your[-_ ]|example\.com", re.IGNORECASE)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")


class Secret:
    """Holds a secret string. Never reveals the value through repr, str or formatting."""

    __slots__ = ("_value",)

    def __init__(self, value: str):
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return f"Secret({MASK})"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return MASK

    def __bool__(self) -> bool:
        return bool(self._value)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and self._value == other._value

    def __hash__(self) -> int:
        return hash(self._value)


@dataclass(frozen=True)
class Settings:
    base_url: str
    database: str
    user: str
    api_key: Secret = field(repr=False)
    timeout: float = DEFAULT_TIMEOUT
    session_context: str = DEFAULT_SESSION_CONTEXT
    approved_target_database: str | None = None

    def secret_values(self) -> list[str]:
        return [self.api_key.reveal()]


def _read_yaml(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} is not valid YAML.") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain a mapping at the top level.")
    mapping = {
        "host": "PA_HOST",
        "tenant_id": "PA_TENANT_ID",
        "database": "PA_DATABASE",
        "timeout_seconds": "PA_TIMEOUT",
        "session_context": "PA_SESSION_CONTEXT",
        "approved_target_database": "PA_APPROVED_TARGET_DATABASE",
    }
    return {env: str(data[key]) for key, env in mapping.items() if data.get(key) is not None}


def _collect(env_file: Path, yaml_file: Path, environ: Mapping[str, str]) -> dict[str, str]:
    merged: dict[str, str] = _read_yaml(yaml_file)
    if env_file.is_file():
        merged.update({k: v for k, v in dotenv_values(env_file).items() if v not in (None, "")})
    merged.update({k: v for k, v in environ.items() if k.startswith("PA_") and v != ""})
    return merged


def _check_value(name: str, value: str | None) -> str:
    if value is None or not value.strip():
        raise ConfigError(f"{name} is not set. See .env.example.")
    value = value.strip()
    if _PLACEHOLDER.search(value):
        raise ConfigError(f"{name} still holds a placeholder value. Replace it with a real value.")
    return value


def _check_name(name: str, value: str) -> str:
    if not _SAFE_NAME.match(value):
        raise ConfigError(f"{name} may only contain letters, digits, '_', '-' and '.'.")
    return value


def _required_name(values: Mapping[str, str], key: str) -> str:
    return _check_name(key, _check_value(key, values.get(key)))


def _validate_base_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ConfigError("The base URL must use HTTPS.")
    host = parsed.hostname or ""
    if not (host == SAAS_DOMAIN or host.endswith("." + SAAS_DOMAIN)):
        raise ConfigError(f"The host must be a {SAAS_DOMAIN} host (PA as a Service).")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ConfigError("The base URL must not contain credentials, a query or a fragment.")
    return url if url.endswith("/") else url + "/"


def _database_from_url(url: str) -> str:
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) < 5 or parts[0] != "api" or parts[2:4] != ["v0", "tm1"]:
        raise ConfigError("PA_BASE_URL must look like https://<host>/api/<tenant>/v0/tm1/<db>/.")
    return parts[4]


def load_settings(
    env_file: Path | None = None,
    yaml_file: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Load and validate settings. Raises :class:`ConfigError` with a safe message."""
    values = _collect(
        env_file or DEFAULT_ENV_FILE,
        yaml_file or DEFAULT_YAML_FILE,
        os.environ if environ is None else environ,
    )

    api_key = _check_value("PA_API_KEY", values.get("PA_API_KEY"))
    if re.match(r"(basic|bearer)\s", api_key, re.IGNORECASE):
        raise ConfigError(
            "PA_API_KEY looks like an HTTP Authorization header ('Basic ...' or 'Bearer ...'). "
            "Use only the raw API key generated under Profile > Manage API Keys."
        )
    if re.search(r"\s", api_key):
        raise ConfigError("PA_API_KEY must not contain whitespace. Paste only the raw key.")
    user = _check_value("PA_USER", values.get("PA_USER"))
    if user != REQUIRED_USER:
        raise ConfigError(f"PA_USER must be exactly '{REQUIRED_USER}' for API-key authentication.")

    if values.get("PA_BASE_URL"):
        base_url = _validate_base_url(_check_value("PA_BASE_URL", values["PA_BASE_URL"]))
        database = _database_from_url(base_url)
    else:
        host = _check_value("PA_HOST", values.get("PA_HOST"))
        tenant = _required_name(values, "PA_TENANT_ID")
        database = _required_name(values, "PA_DATABASE")
        if "/" in host or ":" in host:
            raise ConfigError("PA_HOST must be a bare host name without scheme, port or path.")
        base_url = _validate_base_url(f"https://{host}/api/{tenant}/v0/tm1/{database}/")

    try:
        timeout = float(values.get("PA_TIMEOUT", DEFAULT_TIMEOUT))
    except ValueError as exc:
        raise ConfigError("PA_TIMEOUT must be a number of seconds.") from exc
    if not 0 < timeout <= 3600:
        raise ConfigError("PA_TIMEOUT must be greater than 0 and at most 3600 seconds.")

    approved = values.get("PA_APPROVED_TARGET_DATABASE") or None
    if approved is not None:
        approved = _check_name("PA_APPROVED_TARGET_DATABASE", approved)

    return Settings(
        base_url=base_url,
        database=database,
        user=user,
        api_key=Secret(api_key),
        timeout=timeout,
        session_context=_check_name(
            "PA_SESSION_CONTEXT", values.get("PA_SESSION_CONTEXT", DEFAULT_SESSION_CONTEXT)
        ),
        approved_target_database=approved,
    )
