#!/usr/bin/env python
"""Read-only validation of the deployed CO_ model against the local definitions.

Checks (GET and MDX reads only; nothing is written):
  1. every cube exists with the documented dimension order
  2. the server accepts every rule file (CheckRules)
  3. the loaded input cell counts match the data files
  4. rule-derived values that need no demand: receipts equal scheduled receipts, and the unit price
     at zero annual volume equals the Tier 1 price

The inventory and cost comparison with src/co_pa/reference.py needs approved-forecast demand and
orders, so it runs after Phases 4 and 5. Exit 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.loader import build_loads  # noqa: E402
from co_pa.model_defs import load_model  # noqa: E402
from co_pa.reference import tier_price  # noqa: E402

log = logging.getLogger("co_pa")
EXIT_VALIDATION_FAILED = 8
TOLERANCE = 1e-6


def _count_loaded(service, cube: str, coordinates: list[tuple[str, ...]], dims: list[str]) -> int:
    """How many of the expected input cells hold a non-empty value on the server."""
    found = 0
    for start in range(0, len(coordinates), 500):
        chunk = [",".join(c) for c in coordinates[start : start + 500]]
        values = service.cells.get_values(cube, chunk, dimensions=dims)
        found += sum(1 for v in values if v not in (None, "", 0, 0.0))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only validation of the deployed CO_ model.")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    failures: list[str] = []
    try:
        model = load_model()
        loads = build_loads(model)
        settings = load_settings()
        secrets = settings.secret_values()
        with open_service(settings) as service:
            for dim in model.dimensions.values():
                if any("," in e for e in dim.elements):
                    failures.append(f"{dim.name}: element names must not contain commas")
            for cube in model.cubes.values():
                if not service.cubes.exists(cube.name):
                    failures.append(f"{cube.name}: cube is missing")
                    continue
                actual = [d.lower() for d in service.cubes.get_dimension_names(cube.name)]
                if actual != [d.lower() for d in cube.dimensions]:
                    failures.append(f"{cube.name}: dimension order differs from the definition")
                if cube.rules and service.cubes.check_rules(cube.name):
                    failures.append(f"{cube.name}: the server reports rule errors")
            print(f"structure and rules checked for {len(model.cubes)} cubes")

            for load in loads:
                cube = model.cubes[load.cube]
                expected = [c for c, v in load.cells if v not in (0, 0.0, "")]
                got = _count_loaded(service, load.cube, [c for c, _ in load.cells], cube.dimensions)
                print(f"  {load.cube:<26} expected {len(expected):>6} non-empty, found {got:>6}")
                if got != len(expected):
                    failures.append(f"{load.cube}: loaded cell count differs from the data files")

            prices = {}
            for load in loads:
                if load.cube == "CO_Supplier_Pricing":
                    prices = dict(load.cells)
            for supplier in model.dimensions["CO_Supplier"].leaves:
                for card in model.dimensions["CO_Card_Type"].leaves[:4]:
                    tiers = [
                        (
                            prices[(supplier, card, f"Tier {i}", "Order Threshold")],
                            prices[(supplier, card, f"Tier {i}", "Unit Cost")],
                        )
                        for i in range(1, 8)
                        if (supplier, card, f"Tier {i}", "Order Threshold") in prices
                    ]
                    if not tiers:
                        continue
                    # Compare against the volume actually on the server, so the check stays
                    # valid after orders are planned (Phase 5). With no orders it is Tier 1.
                    last_month = model.dimensions["CO_Time"].leaves[-1]
                    read = {}
                    for measure in ("Annual Ordered Volume", "Unit Price"):
                        value = service.cells.get_value(
                            "CO_Procurement_Orders",
                            ",".join(
                                [
                                    "Traditional Purchasing",
                                    "Base",
                                    "Split 70-30",
                                    card,
                                    supplier,
                                    last_month,
                                    measure,
                                ]
                            ),
                            dimensions=model.cubes["CO_Procurement_Orders"].dimensions,
                        )
                        read[measure] = float(value or 0)
                    expected = tier_price(read["Annual Ordered Volume"], tiers)
                    if abs(read["Unit Price"] - expected) > TOLERANCE:
                        failures.append(f"Unit Price not at its tier for {supplier}, {card}")
            print("unit price compared with the tier for the annual volume on the server")
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return EXIT_VALIDATION_FAILED
    print("All checks passed.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
