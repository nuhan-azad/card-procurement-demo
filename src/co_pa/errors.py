"""Error classes, exit codes and classification of connection failures.

Messages produced here never include secret values or raw server responses.
Raw detail is only available through :func:`redact` and the verbose log.
"""

from __future__ import annotations

import ssl

import requests
from TM1py.Exceptions.Exceptions import (
    TM1pyNetworkException,
    TM1pyPermissionException,
    TM1pyRestException,
    TM1pyTimeout,
)

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_CONFIG = 2
EXIT_AUTH = 3
EXIT_PERMISSION = 4
EXIT_NOT_FOUND = 5
EXIT_NETWORK = 6
EXIT_TLS = 7

MASK = "***"


class CoPaError(Exception):
    """Base class. `message` is always safe to print."""

    exit_code = EXIT_UNEXPECTED
    label = "unexpected error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ConfigError(CoPaError):
    exit_code = EXIT_CONFIG
    label = "configuration error"


class AuthenticationError(CoPaError):
    exit_code = EXIT_AUTH
    label = "authentication failure (401)"


class PermissionDeniedError(CoPaError):
    exit_code = EXIT_PERMISSION
    label = "permission failure (403)"


class NotFoundError(CoPaError):
    exit_code = EXIT_NOT_FOUND
    label = "not found (404)"


class NetworkError(CoPaError):
    exit_code = EXIT_NETWORK
    label = "network failure"


class TlsError(CoPaError):
    exit_code = EXIT_TLS
    label = "TLS failure"


class UnexpectedError(CoPaError):
    exit_code = EXIT_UNEXPECTED
    label = "unexpected error"


class DeploymentBlockedError(CoPaError):
    exit_code = EXIT_PERMISSION
    label = "deployment blocked"


def redact(text: str, secrets: list[str]) -> str:
    """Replace every non-empty secret value in `text` with a mask."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, MASK)
    return text


def classify(exc: BaseException) -> CoPaError:
    """Map any exception raised while talking to PA to a safe, classified error."""
    if isinstance(exc, CoPaError):
        return exc
    if isinstance(exc, TM1pyRestException):
        status = exc.status_code
        if status == 401:
            return AuthenticationError(
                "The server rejected the credentials. Check PA_API_KEY, that PA_USER is "
                "'apikey', and that the key has not been revoked or expired."
            )
        if status == 403:
            return PermissionDeniedError(
                "The server refused the request. The key's user or role lacks permission "
                "for this read."
            )
        if status == 404:
            return NotFoundError(
                "The resource was not found. Check the region host, tenant ID and database "
                "name (PA_HOST, PA_TENANT_ID, PA_DATABASE)."
            )
        return UnexpectedError(f"The server returned HTTP status {status}.")
    if isinstance(exc, TM1pyPermissionException):
        return PermissionDeniedError("The session lacks the admin rights this call requires.")
    if isinstance(exc, requests.exceptions.SSLError | ssl.SSLError):
        return TlsError(
            "TLS certificate verification failed. Verification is never disabled; check the "
            "host name, system clock and any corporate proxy certificate."
        )
    if isinstance(exc, TM1pyTimeout | requests.exceptions.Timeout):
        return NetworkError("The request timed out. Check connectivity or raise PA_TIMEOUT.")
    if isinstance(exc, TM1pyNetworkException | requests.exceptions.ConnectionError):
        return NetworkError("Could not reach the server. Check the host name, VPN and proxy.")
    if isinstance(exc, ValueError):
        return ConfigError("TM1py rejected the connection settings. Check the URL parts.")
    return UnexpectedError("An unexpected error occurred. Re-run with --verbose for detail.")
