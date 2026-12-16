#!/usr/bin/env python
"""Read-only connectivity test for Planning Analytics as a Service.

Usage:
    python scripts/connect.py [--include-control] [--probe] [--verbose]

Only GET requests are made. No secret value is ever printed.
Exit codes: 0 ok, 1 unexpected, 2 config, 3 auth (401), 4 permission (403),
5 not found (404), 6 network, 7 TLS.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import Settings, load_settings  # noqa: E402
from co_pa.connection import (  # noqa: E402
    CapabilityReport,
    ConnectivityReport,
    check_connectivity,
    open_service,
    probe_capabilities,
)
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402

log = logging.getLogger("co_pa")


def _print_connectivity(report: ConnectivityReport, settings: Settings) -> None:
    scope = "including control objects" if report.include_control else "control objects hidden"
    print("Connection OK (read-only)")
    print(f"  Database       : {settings.database}")
    print(f"  Product version: {report.server_version}")
    print(f"  Cubes ({len(report.cubes)}, {scope}):")
    for name in report.cubes:
        print(f"    - {name}")
    print(f"  Dimensions ({len(report.dimensions)}, {scope}):")
    for name in report.dimensions:
        print(f"    - {name}")
    print(
        f"  Existing CO_ objects: {len(report.co_cubes)} cube(s), "
        f"{len(report.co_dimensions)} dimension(s)"
    )


def _print_capabilities(report: CapabilityReport) -> None:
    print("Capability probe (read-only; nothing was created, changed or deleted)")
    print(f"  User   : {report.user_name or 'unknown'}")
    print(f"  Groups : {', '.join(report.groups) or 'none or unknown'}")
    for name, outcome in report.checks.items():
        print(f"  {name:<22}: {outcome}")
    print(f"  Existing CO_ processes: {len(report.existing_co_processes)}")
    print(f"  Project-object creation: {report.creation_assessment}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only PA as a Service connectivity test.")
    parser.add_argument("--include-control", action="store_true", help="include } control objects")
    parser.add_argument("--probe", action="store_true", help="also run the capability probe")
    parser.add_argument("--verbose", action="store_true", help="log detail (secrets are redacted)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        settings = load_settings()
        secrets = settings.secret_values()
        with open_service(settings) as service:
            _print_connectivity(check_connectivity(service, args.include_control), settings)
            if args.probe:
                print()
                _print_capabilities(probe_capabilities(service))
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
