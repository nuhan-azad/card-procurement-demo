#!/usr/bin/env python
"""Prepare the server for native forecasting in PAW (report only by default).

With --apply (and PA_APPROVED_TARGET_DATABASE equal to the connected database) it
  1. creates or replaces the CO_Fcst_ MDX views, and
  2. writes the seasonal-naive benchmark into the Seasonal Naive Benchmark version, labelled with
     Provenance Code 6 (external Python benchmark, never a native forecast).
It never deletes anything and never writes to Historical Actual. The new version member
`Univariate Outlier Adjusted` is added by scripts/deploy_model.py, not here.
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
from co_pa.forecast_io import ensure_views, write_cells  # noqa: E402
from co_pa.forecast_views import CARD_DEMAND, build_views  # noqa: E402
from co_pa.forecasting import (  # noqa: E402
    BENCHMARK_VERSION,
    benchmark_cells,
    build_origins,
    load_forecast_config,
    load_history_series,
)
from co_pa.model_defs import load_model  # noqa: E402

log = logging.getLogger("co_pa")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare forecast views and the benchmark.")
    parser.add_argument("--apply", action="store_true", help="write views and benchmark (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        cfg = load_forecast_config()
        series = load_history_series()
        months = list(next(iter(series.values())).index)
        origins = build_origins(months, cfg)
        time_dim = model.dimensions["CO_Time"]
        horizon = [m for m in time_dim.leaves if m not in months]
        views = build_views(months, horizon, origins)
        cells = benchmark_cells(BENCHMARK_VERSION, series, origins, cfg.seasonal_period)

        print("Backtest layout (all inside 2019-2024 history)")
        for o in origins:
            print(
                f"  train to {o.train_end} ({o.train_months} months), "
                f"score {o.holdout[0]}..{o.holdout[-1]}"
            )
        print(f"\nViews to create or replace in {CARD_DEMAND} / CO_Demand_Drivers")
        for view in views:
            print(f"  {view.cube}/{view.name}")
        print(f"\nBenchmark cells to write to '{BENCHMARK_VERSION}': {len(cells)}")
        if not args.apply:
            print("\nReport only. Nothing was written.")
            return EXIT_OK

        settings = load_settings()
        secrets = settings.secret_values()
        check_write_allowed(settings, dry_run=False)
        manifest = Manifest.load()
        if not manifest.is_deployed("cube", CARD_DEMAND):
            raise DeploymentBlockedError(f"{CARD_DEMAND} is not recorded as deployed; not writing.")
        with open_service(settings) as service:
            if BENCHMARK_VERSION not in service.dimensions.hierarchies.elements.get_element_names(
                "CO_Version", "CO_Version"
            ):
                raise DeploymentBlockedError("The version member is missing; run deploy_model.py.")
            for action, name in ensure_views(service, views):
                print(f"  {action} view {name}")
            written = write_cells(service, CARD_DEMAND, cells)
            print(f"  wrote {written} benchmark cells")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
