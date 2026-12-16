#!/usr/bin/env python
"""Check, run or reset a native baseline forecast through the documented REST endpoints.

`status` is read-only. `run` and `reset` are writes: report only unless --apply is given, and
--apply also needs PA_APPROVED_TARGET_DATABASE to equal the connected database. Baseline forecasts
cannot be created through the API; create them in PAW and put their ids in config/forecasting.yaml
(or pass --id).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.forecast_api import api_error, baseline_status, reset_baseline, run_baseline  # noqa: E402
from co_pa.forecasting import load_forecast_config  # noqa: E402

log = logging.getLogger("co_pa")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baseline forecast REST helper.")
    parser.add_argument("action", choices=["status", "run", "reset"])
    parser.add_argument("--id", help="baseline forecast id")
    parser.add_argument("--name", help="a name from config/forecasting.yaml baselines")
    parser.add_argument("--start", help="start period tuple, for run")
    parser.add_argument("--end", help="end period tuple, for run")
    parser.add_argument("--apply", action="store_true", help="perform run or reset (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        baseline_id = args.id
        if not baseline_id and args.name:
            baseline_id = load_forecast_config().baselines.get(args.name)
        if not baseline_id:
            print(
                "Give --id, or --name of a baseline listed in config/forecasting.yaml.",
                file=sys.stderr,
            )
            return 2
        settings = load_settings()
        secrets = settings.secret_values()
        if args.action == "status":
            result = baseline_status(settings, baseline_id)
        elif args.action == "run":
            result = run_baseline(
                settings, baseline_id, args.start or "", args.end or "", dry_run=not args.apply
            )
        else:
            result = reset_baseline(settings, baseline_id, dry_run=not args.apply)
        if result is None:
            print(f"Report only. Would {args.action} baseline {baseline_id}. Nothing was sent.")
            return EXIT_OK
        print(f"HTTP {result.http_status}")
        print(redact(json.dumps(result.body, indent=2, default=str), secrets))
        error = api_error(result)
        if error:
            print(f"service reported: {error.label}", file=sys.stderr)
            return error.exit_code
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
