#!/usr/bin/env python
"""Score the forecasts that exist on the server (read-only by default).

For every card it reports, per version in the backtest set, MAE, RMSE, sMAPE, MASE and bias over
the held-back months. A version whose holdout is not completely filled is reported as "not run",
never scored on part of the data. It also reports horizon completeness, uncertainty width and
provenance of the horizon forecasts.

With --apply (gated) the metrics are written to CO_Forecast_Validation.
Exit 0 means the report was produced; it does not mean forecasts exist.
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
from co_pa.forecast_io import (  # noqa: E402
    VALIDATION_CUBE,
    metric_cells,
    read_bounds,
    read_measure,
    read_provenance,
    write_cells,
)
from co_pa.forecasting import (  # noqa: E402
    BENCHMARK_VERSION,
    PROVENANCE,
    build_origins,
    build_points,
    detect_leakage,
    horizon_report,
    load_forecast_config,
    load_history_series,
    metrics,
)
from co_pa.model_defs import load_model  # noqa: E402

log = logging.getLogger("co_pa")
SCORED = ("Backtest Univariate", "Backtest Multivariate")
HORIZON_VERSIONS = ("Univariate Forecast", "Univariate Outlier Adjusted", "Multivariate Forecast")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score forecasts and report on the horizon.")
    parser.add_argument("--apply", action="store_true", help="write metrics (gated)")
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
        horizon = [m for m in model.dimensions["CO_Time"].leaves if m not in months]
        holdout = [m for o in origins for m in o.holdout]
        cards = list(series)
        settings = load_settings()
        secrets = settings.secret_values()
        writes: list[tuple[tuple[str, ...], float]] = []

        with open_service(settings) as service:
            print("Backtest scores (pooled over all held-back months)")
            print(
                f"  {'version':<26}{'card':<16}{'MAE':>9}{'RMSE':>9}"
                f"{'sMAPE %':>9}{'MASE':>7}{'Bias':>9}"
            )
            for version in (BENCHMARK_VERSION, *SCORED):
                stored = read_measure(service, version, cards, holdout)
                for card in cards:
                    forecasts = stored[card]
                    if version == BENCHMARK_VERSION and not any(forecasts.values()):
                        points = build_points(series[card], origins, cfg.seasonal_period)
                    else:
                        points = build_points(series[card], origins, cfg.seasonal_period, forecasts)
                    if points is None:
                        print(f"  {version:<26}{card:<16}not run (holdout not complete)")
                        continue
                    if detect_leakage(points):
                        print(
                            f"  {version:<26}{card:<16}SUSPECT: equals the actuals, "
                            "check the training window"
                        )
                        continue
                    m = metrics(points)
                    print(
                        f"  {version:<26}{card:<16}{m['MAE']:>9.0f}{m['RMSE']:>9.0f}"
                        f"{m['sMAPE']:>9.2f}{m['MASE']:>7.2f}{m['Bias']:>9.0f}"
                    )
                    writes += metric_cells(version, card, points)

            print("\nHorizon forecasts, Jan 2025 to Dec 2032")
            for version in HORIZON_VERSIONS:
                fc, lo, hi = read_bounds(service, version, cards, horizon)
                prov = read_provenance(service, version, cards, horizon)
                for card in cards:
                    rep = horizon_report(horizon, fc[card], lo[card], hi[card])
                    codes = sorted({int(v) for v in prov[card].values() if v})
                    if not rep["present"]:
                        print(f"  {version:<28}{card:<16}not run")
                        continue
                    width = (
                        f"width y1 {rep.get('width_first_year', float('nan')):.2f} -> "
                        f"y8 {rep.get('width_last_year', float('nan')):.2f}"
                    )
                    print(
                        f"  {version:<28}{card:<16}"
                        f"{int(rep['present'])}/{int(rep['expected'])} months, "
                        f"negative {int(rep['negative'])}, "
                        f"outside bounds {int(rep['bound_violations'])}, "
                        f"{width}, {PROVENANCE} {codes}"
                    )

        if not args.apply:
            print(
                f"\nReport only. {len(writes)} metric cells would be written. Nothing was written."
            )
            return EXIT_OK
        check_write_allowed(settings, dry_run=False)
        if not Manifest.load().is_deployed("cube", VALIDATION_CUBE):
            raise DeploymentBlockedError(f"{VALIDATION_CUBE} is not recorded as deployed.")
        with open_service(settings) as service:
            print(f"  wrote {write_cells(service, VALIDATION_CUBE, writes)} metric cells")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
