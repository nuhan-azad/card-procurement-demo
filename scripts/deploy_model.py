#!/usr/bin/env python
"""Deploy the CO_ model to Planning Analytics. DRY RUN BY DEFAULT.

Usage:
    python scripts/deploy_model.py                 # dry run: read-only snapshot + plan
    python scripts/deploy_model.py --offline       # no server: plan against an empty database
    python scripts/deploy_model.py --apply         # write (needs PA_APPROVED_TARGET_DATABASE)

The dry run only makes read calls. `--apply` is refused unless the approved target database
equals the connected database. Nothing is ever deleted, and nothing outside CO_ is touched.
Exit codes as in scripts/connect.py, plus 4 for a blocked deployment.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.deploy import (  # noqa: E402
    BLOCKED,
    ExistingState,
    Plan,
    apply_plan,
    plan_deployment,
    read_existing,
    record_plan,
)
from co_pa.deploy_safety import DEFAULT_MANIFEST_PATH, Manifest  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import load_model, validate_model  # noqa: E402

log = logging.getLogger("co_pa")
REPORT_PATH = DEFAULT_MANIFEST_PATH.with_name("dry_run_report.json")


def _print_plan(plan: Plan, mode: str) -> None:
    print(f"Deployment plan ({mode})")
    for action in plan.actions:
        marker = "BLOCKED" if action.kind == BLOCKED else action.kind
        print(f"  [{marker}] {action.object_type} {action.name}: {action.detail}")
    for object_type, name in plan.unchanged:
        print(f"  [unchanged] {object_type} {name}")
    print(
        f"  {len(plan.writes)} write action(s), {len(plan.blocked)} blocked, "
        f"{len(plan.unchanged)} unchanged"
    )


def _write_report(plan: Plan, target: str, mode: str) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "target_database": target,
        "mode": mode,
        "actions": [a.__dict__ for a in plan.actions],
        "unchanged": [{"object_type": t, "name": n} for t, n in plan.unchanged],
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _load_manifest(target: str) -> Manifest:
    if DEFAULT_MANIFEST_PATH.is_file():
        manifest = Manifest.load()
        if manifest.target_database != target:
            raise CoPaError(
                f"The manifest belongs to database {manifest.target_database!r}, not {target!r}."
            )
        return manifest
    return Manifest(target_database=target)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deploy the CO_ model (dry run by default).")
    parser.add_argument("--apply", action="store_true", help="write to the server (gated)")
    parser.add_argument(
        "--offline", action="store_true", help="plan against an empty database; no connection"
    )
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.apply and args.offline:
        print("ERROR: --apply cannot be combined with --offline.", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        problems = validate_model(model)
        if problems:
            for problem in problems:
                print(f"MODEL ERROR: {problem}", file=sys.stderr)
            return 2

        if args.offline:
            plan = plan_deployment(model, ExistingState(), Manifest(target_database="(offline)"))
            _print_plan(plan, "offline, nothing contacted")
            _write_report(plan, "(offline)", "offline")
            return EXIT_OK

        settings = load_settings()
        secrets = settings.secret_values()
        manifest = _load_manifest(settings.database)
        with open_service(settings) as service:
            existing = read_existing(service, model)
            plan = plan_deployment(model, existing, manifest)
            mode = "APPLY" if args.apply else "dry run, read-only"
            _print_plan(plan, f"{mode}, database {settings.database}")
            if not args.apply:
                _write_report(plan, settings.database, "dry_run")
                print(f"\nDry run only. Report: {REPORT_PATH}")
                print(
                    "Nothing was written. Review the plan, then set PA_APPROVED_TARGET_DATABASE "
                    "and use --apply."
                )
                return EXIT_OK
            record_plan(manifest, plan)

            def on_step(line: str) -> None:
                print(f"  done: {line}")
                manifest.save()

            apply_plan(service, settings, model, plan, manifest, on_step)
            manifest.save()
            print(f"\nDeployed. Manifest: {DEFAULT_MANIFEST_PATH}")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
