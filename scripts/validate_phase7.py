#!/usr/bin/env python
"""Phase 7 read-only validation of the dashboard definitions against the live model.

Checks (reads only, nothing is written):
  1. every dashboard MDX query runs on the server and returns cells, and at least one non-zero
  2. every KPI that has a Phase 6 field equals results/phase6/key_numbers.json
  3. with --check-views: every CO_Dash_ view exists on the server and returns the same cells as
     its MDX
Exit 0 only if every check passes. Report saved to dashboards/validation.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa import dashboard as dash  # noqa: E402
from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.errors import CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402

log = logging.getLogger("co_pa")
OUT = PROJECT_ROOT / "dashboards"
KEY_NUMBERS = PROJECT_ROOT / "results" / "phase6" / "key_numbers.json"
EXIT_VALIDATION_FAILED = 8
TOL = 1e-3
REL_TOL = 1e-9
# These measures are legitimately zero in every cell of the reference plan.
MAY_BE_ALL_ZERO = {"CO_Dash_05_Ending_Backorder_Monthly"}


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(TOL, REL_TOL * max(abs(a), abs(b)))


def as_numbers(values: list) -> list[float]:
    return [0.0 if v in (None, "") else float(v) for v in values]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 7 dashboard validation.")
    parser.add_argument("--check-views", action="store_true", help="also compare the server views")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    failures: list[str] = []
    report: dict = {"checks": []}

    def check(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")
        if not ok:
            failures.append(name)

    try:
        model = load_model()
        pages = dash.build_pages(model)
        views = dash.all_views(pages)
        settings = load_settings()
        secrets = settings.secret_values()
        with open_service(settings) as service:
            # 1. every MDX query runs and returns values
            results: dict[str, list[float]] = {}
            for view in views:
                try:
                    values = as_numbers(service.cells.execute_mdx_values(view.mdx))
                except Exception as exc:  # noqa: BLE001 - reported as a failed check
                    check(f"{view.name} runs", False, redact(str(exc), secrets)[:120])
                    continue
                results[view.name] = values
                nonzero = sum(1 for v in values if v != 0)
                ok = bool(values) and (nonzero > 0 or view.name in MAY_BE_ALL_ZERO)
                check(f"{view.name} returns values", ok, f"{len(values)} cells, {nonzero} non-zero")

            # 2. headline KPIs equal Phase 6
            key = {
                (r["scenario"], r["strategy"], r["card"]): r
                for r in json.loads(KEY_NUMBERS.read_text(encoding="utf-8"))
            }
            for page in pages:
                for kpi in page.kpis:
                    if not kpi.phase6_field:
                        continue
                    dims = model.cubes[kpi.cube].dimensions
                    got = service.cells.get_value(kpi.cube, ",".join(kpi.coords[d] for d in dims))
                    scenario = kpi.coords["CO_Demand_Scenario"]
                    expected = key[
                        (scenario, kpi.coords["CO_Procurement_Strategy"], dash.ALL_CARDS)
                    ]
                    want = float(expected[kpi.phase6_field])
                    got = 0.0 if got in (None, "") else float(got)
                    check(f"KPI '{kpi.name}' equals Phase 6", close(got, want), f"{got:,.6f}")

            # 3. server views match their MDX
            if args.check_views:
                for view in views:
                    if view.name not in results:
                        continue
                    if not service.views.exists(view.cube, view.name, private=False):
                        check(f"{view.name} exists on the server", False)
                        continue
                    from_view = as_numbers(
                        service.cells.execute_view_values(view.cube, view.name, private=False)
                    )
                    same = len(from_view) == len(results[view.name]) and all(
                        close(a, b) for a, b in zip(from_view, results[view.name], strict=True)
                    )
                    check(f"{view.name} on the server equals its MDX", same)

        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "validation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"\n{len(report['checks']) - len(failures)} of {len(report['checks'])} checks passed")
        return EXIT_VALIDATION_FAILED if failures else 0
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
