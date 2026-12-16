"""Read-only connection to Planning Analytics as a Service.

TLS verification is always on and cannot be disabled through this module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from TM1py import TM1Service

from .config import Settings
from .errors import classify

CO_PREFIX = "CO_"


@contextmanager
def open_service(settings: Settings) -> Iterator[TM1Service]:
    """Open a TM1Service with verified TLS and async requests; always log out on exit.

    Any failure is re-raised as a classified, secret-free :class:`CoPaError`.
    """
    try:
        service = TM1Service(
            base_url=settings.base_url,
            user=settings.user,
            password=settings.api_key.reveal(),
            ssl=True,
            verify=True,
            async_requests_mode=True,
            timeout=settings.timeout,
            session_context=settings.session_context,
        )
    except Exception as exc:
        raise classify(exc) from None
    try:
        yield service
    except Exception as exc:
        raise classify(exc) from None
    finally:
        try:
            service.logout()
        except Exception:  # noqa: BLE001, S110 - logout failure must not mask the real result
            pass


@dataclass(frozen=True)
class ConnectivityReport:
    server_version: str
    cubes: list[str]
    dimensions: list[str]
    include_control: bool

    @property
    def co_cubes(self) -> list[str]:
        return [n for n in self.cubes if n.upper().startswith(CO_PREFIX)]

    @property
    def co_dimensions(self) -> list[str]:
        return [n for n in self.dimensions if n.upper().startswith(CO_PREFIX)]


@dataclass
class CapabilityReport:
    """Result of the read-only capability probe."""

    user_name: str | None = None
    groups: list[str] = field(default_factory=list)
    checks: dict[str, str] = field(default_factory=dict)
    is_admin: bool | None = None
    is_data_admin: bool | None = None
    existing_co_processes: list[str] = field(default_factory=list)
    creation_assessment: str = "unknown"


def check_connectivity(service: TM1Service, include_control: bool = False) -> ConnectivityReport:
    """Read-only: product version, cube names and dimension names."""
    return ConnectivityReport(
        server_version=service.server.get_product_version(),
        cubes=sorted(service.cubes.get_all_names(skip_control_cubes=not include_control)),
        dimensions=sorted(service.dimensions.get_all_names(skip_control_dims=not include_control)),
        include_control=include_control,
    )


def _try(report: CapabilityReport, name: str, func: Callable[[], Any]) -> Any:
    """Run one read-only check; record the outcome without raising."""
    try:
        result = func()
    except Exception as exc:  # noqa: BLE001 - probe must continue after any single failure
        report.checks[name] = classify(exc).label
        return None
    report.checks[name] = "ok"
    return result


def probe_capabilities(service: TM1Service) -> CapabilityReport:
    """Read-only probe of what the key can see. Performs GET requests only."""
    report = CapabilityReport()

    user = _try(report, "read current user", service.security.get_current_user)
    if user is not None:
        report.user_name = user.name
        report.groups = sorted(user.groups)
    _try(report, "read cube names", lambda: service.cubes.get_all_names(skip_control_cubes=True))
    _try(
        report,
        "read dimension names",
        lambda: service.dimensions.get_all_names(skip_control_dims=True),
    )
    processes = _try(
        report,
        "read process names",
        lambda: service.processes.get_all_names(skip_control_processes=True),
    )
    if processes is not None:
        report.existing_co_processes = sorted(
            p for p in processes if p.upper().startswith(CO_PREFIX)
        )

    if report.checks.get("read current user") == "ok":
        groups_upper = {g.upper() for g in report.groups}
        report.is_admin = "ADMIN" in groups_upper
        report.is_data_admin = bool(groups_upper & {"ADMIN", "DATAADMIN"})

    if report.is_data_admin:
        report.creation_assessment = (
            "likely: the session is in the Admin or DataAdmin group, which the server normally "
            "requires to create dimensions and cubes. Not tested; nothing was created."
        )
    elif report.is_data_admin is False:
        report.creation_assessment = (
            "unlikely: the session is not in the Admin or DataAdmin group. Object-level rights "
            "cannot be read without writing, so this is not conclusive."
        )
    else:
        report.creation_assessment = "unknown: group membership could not be read."
    return report
