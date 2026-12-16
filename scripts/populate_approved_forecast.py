#!/usr/bin/env python
"""Populate the Approved Forecast version of CO_Card_Demand by copying native PA forecasts.

Phase 5 step 5.1 (docs/phase4_final_validation_report.md section 7). Nothing is forecast here:
every value is copied from a native forecast version that already exists on the server.

Writes (only with --apply, only to the approved target database):
  - Approved Forecast, Demand Volume, 96 months x 4 cards = 384 cells, copied from the source
    version chosen per card in SOURCE_BY_CARD.
  - Approved Forecast, Provenance Code = 3 (native PA forecast), 384 cells.
  - Multivariate Forecast, Provenance Code = 3, 384 cells (decision D1: closes the audit gap; the
    values are native PA output, only the code was never saved).
No bound measures are written (none exist for any version). Nothing is ever cleared.

Usage:
  .venv/bin/python scripts/populate_approved_forecast.py          # dry run (reads only)
  .venv/bin/python scripts/populate_approved_forecast.py --apply  # gated write and read-back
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
CUBE = "CO_Card_Demand"
TARGET = "Approved Forecast"
MULTIVARIATE = "Multivariate Forecast"
DEMAND = "Demand Volume"
PROVENANCE = "Provenance Code"
NATIVE_PA_CODE = 3.0
HORIZON_FIRST = "2025-01"
HORIZON_LAST = "2032-12"
CHUNK = 500

# Decision D2 (recommendation in report section 5). PVC uses the outlier-adjusted run because its
# seasonal shape matches history (24.6% against 24.4%); the dedicated PVC backtest could not be run
# outside PAW, so this choice is provisional. Changing a source and re-running overwrites the cells.
SOURCE_BY_CARD = {
    "PVC Plastic": "Univariate Outlier Adjusted",
    "13g Metal": "Univariate Forecast",
    "18g Metal": "Univariate Forecast",
    "18g Titanium": "Univariate Forecast",
}


def _read(service, dims, coords: list[tuple[str, ...]]) -> list[float | None]:
    out: list[float | None] = []
    for start in range(0, len(coords), CHUNK):
        chunk = coords[start : start + CHUNK]
        values = service.cells.get_values(CUBE, [",".join(c) for c in chunk], dimensions=dims)
        out.extend(None if v in (None, "") else float(v) for v in values)
    return out


def _write(service, dims, cells: dict[tuple[str, ...], float]) -> None:
    items = list(cells.items())
    for start in range(0, len(items), CHUNK):
        service.cells.write_values(CUBE, dict(items[start : start + CHUNK]), dimensions=dims)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Populate Approved Forecast from native forecasts."
    )
    parser.add_argument("--apply", action="store_true", help="write to the server (gated)")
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
        if set(cards) != set(SOURCE_BY_CARD):
            raise CoPaError(f"Source map does not match the card dimension: {cards}")
        months = [
            m for m in model.dimensions["CO_Time"].leaves if HORIZON_FIRST <= m <= HORIZON_LAST
        ]
        if len(months) != 96:
            raise CoPaError(f"Expected 96 horizon months, found {len(months)}")

        with open_service(settings) as service:
            dims = service.cubes.get_dimension_names(CUBE)

            # Pre-flight (read only)
            target_demand = [(TARGET, c, m, DEMAND) for c in cards for m in months]
            target_prov = [(TARGET, c, m, PROVENANCE) for c in cards for m in months]
            multi_prov = [(MULTIVARIATE, c, m, PROVENANCE) for c in cards for m in months]
            existing_target = _read(service, dims, target_demand + target_prov)
            non_empty_target = sum(1 for v in existing_target if v not in (None, 0.0))
            existing_multi = _read(service, dims, multi_prov)
            non_empty_multi = sum(1 for v in existing_multi if v not in (None, 0.0))
            print(f"Approved Forecast non-empty cells before: {non_empty_target} (of 768)")
            print(f"Multivariate Forecast provenance cells before: {non_empty_multi} (of 384)")

            source_coords = [(SOURCE_BY_CARD[c], c, m, DEMAND) for c in cards for m in months]
            source_values = _read(service, dims, source_coords)
            problems: list[str] = []
            for coord, value in zip(source_coords, source_values, strict=True):
                if value is None or value <= 0:
                    problems.append(f"{coord}: missing, zero or negative ({value})")
            if problems:
                raise CoPaError(
                    f"Source versions incomplete: {len(problems)} bad cells; {problems[:3]}"
                )
            print("Source completeness: 96 of 96 months per card, all positive")

            writes: dict[tuple[str, ...], float] = {}
            for (_, c, m, _), value in zip(source_coords, source_values, strict=True):
                writes[(TARGET, c, m, DEMAND)] = value
                writes[(TARGET, c, m, PROVENANCE)] = NATIVE_PA_CODE
            multi_writes = {coord: NATIVE_PA_CODE for coord in multi_prov}

            print("\nPlan:")
            for c in cards:
                total = sum(writes[(TARGET, c, m, DEMAND)] for m in months)
                print(f"  {c:<14} <- {SOURCE_BY_CARD[c]:<28} 96-month total {total:,.0f}")
            print(f"  Approved Forecast cells to write: {len(writes)} (demand and provenance)")
            print(f"  Multivariate Forecast provenance cells to write: {len(multi_writes)}")

            if not args.apply:
                print("\n[DRY RUN ONLY] Nothing was written.")
                return EXIT_OK

            check_write_allowed(settings, dry_run=False)
            if not Manifest.load().is_deployed("cube", CUBE):
                raise DeploymentBlockedError(f"{CUBE} is not recorded as deployed.")

            _write(service, dims, writes)
            _write(service, dims, multi_writes)

            all_expected = {**writes, **multi_writes}
            coords = list(all_expected)
            got = _read(service, dims, coords)
            bad = [
                (c, all_expected[c], g)
                for c, g in zip(coords, got, strict=True)
                if g is None or abs(g - all_expected[c]) > 1e-4
            ]
            if bad:
                raise CoPaError(f"Read-back failed for {len(bad)} cells, first: {bad[:3]}")
            print(f"\nWrote and verified {len(coords)} cells (read-back equal to source).")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
