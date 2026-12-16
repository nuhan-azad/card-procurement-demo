#!/usr/bin/env python
"""Populate the CO_Driver_Combined version in CO_Demand_Drivers.

Combines:
  - 2019-01 through 2024-12: Historical Actual (864 cells: 12 series x 72 months)
  - 2025-01 through 2032-12: Univariate Forecast (1,152 cells: 12 series x 96 months)

Total: 2,016 cells. No forecasts are generated in Python; data is copied strictly
from the existing native TM1 cells on the server.

Usage:
  .venv/bin/python scripts/populate_driver_combined.py          # Dry-run validation
  .venv/bin/python scripts/populate_driver_combined.py --apply  # Write to server and verify
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.deploy_safety import Manifest, check_write_allowed  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, DeploymentBlockedError, classify, redact  # noqa: E402
from co_pa.model_defs import load_model  # noqa: E402

log = logging.getLogger("co_pa")
CUBE_NAME = "CO_Demand_Drivers"
TARGET_VERSION = "CO_Driver_Combined"
SRC_HISTORY = "Historical Actual"
SRC_FORECAST = "Univariate Forecast"
HISTORY_END = "2024-12"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Populate CO_Driver_Combined in CO_Demand_Drivers."
    )
    parser.add_argument("--apply", action="store_true", help="write to server (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        settings = load_settings()
        secrets = settings.secret_values()

        cards = model.dimensions["CO_Card_Type"].leaves[:4]
        drivers = model.dimensions["CO_Demand_Driver"].leaves
        all_months = model.dimensions["CO_Time"].leaves
        history_months = [m for m in all_months if m <= HISTORY_END]
        horizon_months = [m for m in all_months if m > HISTORY_END]
        dims = model.cubes[CUBE_NAME].dimensions

        print(f"Cube: {CUBE_NAME}")
        print(f"Target version: {TARGET_VERSION}")
        print(
            f"Historical months ({SRC_HISTORY}): {len(history_months)} "
            f"({history_months[0]}..{history_months[-1]})"
        )
        print(
            f"Horizon months ({SRC_FORECAST}): {len(horizon_months)} "
            f"({horizon_months[0]}..{horizon_months[-1]})"
        )
        print(
            f"Series count: {len(cards)} cards x {len(drivers)} drivers = "
            f"{len(cards) * len(drivers)} series"
        )

        with open_service(settings) as service:
            # 1. Read Historical Actual source cells
            hist_coords: list[tuple[str, str, str, str]] = [
                (SRC_HISTORY, c, d, m) for c in cards for d in drivers for m in history_months
            ]
            hist_str = [",".join(c) for c in hist_coords]
            hist_vals = service.cells.get_values(CUBE_NAME, hist_str, dimensions=dims)

            # Check completeness of history
            missing_hist = [hist_coords[i] for i, v in enumerate(hist_vals) if v in (None, "")]
            if missing_hist:
                raise CoPaError(f"Found {len(missing_hist)} missing cells in {SRC_HISTORY}.")

            # 2. Read Univariate Forecast source cells
            fcst_coords: list[tuple[str, str, str, str]] = [
                (SRC_FORECAST, c, d, m) for c in cards for d in drivers for m in horizon_months
            ]
            fcst_str = [",".join(c) for c in fcst_coords]
            fcst_vals = service.cells.get_values(CUBE_NAME, fcst_str, dimensions=dims)

            # Check completeness of forecast
            missing_fcst = [fcst_coords[i] for i, v in enumerate(fcst_vals) if v in (None, "")]
            if missing_fcst:
                raise CoPaError(f"Found {len(missing_fcst)} missing cells in {SRC_FORECAST}.")

            # Prepare target writes
            writes: dict[tuple[str, str, str, str], float] = {}
            for i, (_, c, d, m) in enumerate(hist_coords):
                writes[(TARGET_VERSION, c, d, m)] = float(hist_vals[i])
            for i, (_, c, d, m) in enumerate(fcst_coords):
                writes[(TARGET_VERSION, c, d, m)] = float(fcst_vals[i])

            print(f"\nPrepared {len(writes)} cells for {TARGET_VERSION}:")
            print(f"  - {len(hist_coords)} cells from {SRC_HISTORY}")
            print(f"  - {len(fcst_coords)} cells from {SRC_FORECAST}")

            if not args.apply:
                print("\n[DRY RUN ONLY] No cells written to server.")
                print("Run with --apply after element is deployed on the server.")
                return EXIT_OK

            # Write gated check
            check_write_allowed(settings, dry_run=False)
            manifest = Manifest.load()
            if not manifest.is_deployed("cube", CUBE_NAME):
                raise DeploymentBlockedError(f"{CUBE_NAME} is not recorded as deployed.")

            print(f"\nWriting {len(writes)} cells to {CUBE_NAME} under {TARGET_VERSION}...")
            # Batch write
            items = list(writes.items())
            batch_size = 1000
            for start in range(0, len(items), batch_size):
                chunk = dict(items[start : start + batch_size])
                service.cells.write_values(CUBE_NAME, chunk, dimensions=dims)
            print(f"Successfully wrote {len(writes)} cells.")

            # Verification: Read back and assert 100% match
            print("Verifying written cells against source versions...")
            written_coords = list(writes.keys())
            written_str = [",".join(c) for c in written_coords]
            readback_vals = service.cells.get_values(CUBE_NAME, written_str, dimensions=dims)

            mismatches = 0
            for i, coord in enumerate(written_coords):
                expected = writes[coord]
                actual = float(readback_vals[i]) if readback_vals[i] is not None else None
                if actual is None or abs(actual - expected) > 1e-4:
                    mismatches += 1
                    print(f"MISMATCH at {coord}: expected={expected}, got={actual}")

            if mismatches > 0:
                raise CoPaError(f"Verification failed: {mismatches} mismatches found.")
            print(f"All {len(writes)} cells verified with 100% fidelity.")

        return EXIT_OK
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
