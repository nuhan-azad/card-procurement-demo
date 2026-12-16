#!/usr/bin/env python
"""Build the Phase 7 dashboard assets: seven page definitions, MDX views and KPI definitions.

Default (report only): checks every view and KPI against the model and writes the local assets to
dashboards/ (dashboard_spec.json, kpis.csv, mdx/*.mdx). Nothing is sent to the server.

With --apply (and PA_APPROVED_TARGET_DATABASE equal to the connected database) it creates or
replaces the CO_Dash_ MDX views in the project cubes and records them in results/manifest.json.
It never deletes anything and never writes to Planning Analytics Workspace: the books are built by
hand from these views (see docs/dashboard_guide.md).
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa import dashboard as dash  # noqa: E402
from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.deploy_safety import Manifest, check_write_allowed  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, DeploymentBlockedError, classify, redact  # noqa: E402
from co_pa.forecast_io import ensure_views  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402

log = logging.getLogger("co_pa")
OUT = PROJECT_ROOT / "dashboards"
EXIT_SPEC_INVALID = 9


def write_assets(pages: list[dash.Page], out: Path = OUT) -> None:
    (out / "mdx").mkdir(parents=True, exist_ok=True)
    spec = [
        {
            "page": p.number,
            "key": p.key,
            "title": p.title,
            "question": p.question,
            "notes": p.notes,
            "views": [{"cube": v.cube, "name": v.name, "purpose": v.purpose} for v in p.views],
            "kpis": [k.name for k in p.kpis],
        }
        for p in pages
    ]
    (out / "dashboard_spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    for view in dash.all_views(pages):
        (out / "mdx" / f"{view.name}.mdx").write_text(view.mdx + "\n", encoding="utf-8")
    with (out / "kpis.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["page", "kpi", "cube", "coordinates", "definition", "caveat"])
        for p in pages:
            for k in p.kpis:
                coords = "; ".join(f"{d}={m}" for d, m in k.coords.items())
                writer.writerow([p.number, k.name, k.cube, coords, k.definition, k.caveat])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Phase 7 dashboard assets and views.")
    parser.add_argument("--apply", action="store_true", help="create CO_Dash_ views (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        pages = dash.build_pages(model)
        views = dash.all_views(pages)
        problems = [
            *(p for v in views for p in dash.check_view(model, v)),
            *(p for page in pages for k in page.kpis for p in dash.check_kpi(model, k)),
        ]
        for page in pages:
            print(
                f"Page {page.number}: {page.title} ({len(page.views)} views, {len(page.kpis)} KPIs)"
            )
        if problems:
            print("\nProblems:", *problems, sep="\n  ", file=sys.stderr)
            return EXIT_SPEC_INVALID
        write_assets(pages)
        print(f"\n{len(views)} views checked against the model. Assets written to dashboards/.")
        if not args.apply:
            print("Report only. Nothing was written to the server.")
            return EXIT_OK

        settings = load_settings()
        secrets = settings.secret_values()
        check_write_allowed(settings, dry_run=False)
        manifest = Manifest.load()
        for cube in sorted({v.cube for v in views}):
            if not manifest.is_deployed("cube", cube):
                raise DeploymentBlockedError(f"{cube} is not recorded as deployed; not writing.")
        with open_service(settings) as service:
            for action, name in ensure_views(service, views, prefix=dash.VIEW_PREFIX):
                print(f"  {action} view {name}")
        for view in views:
            manifest.mark_deployed("view", view.name)
        manifest.save()
        print(f"Recorded {len(views)} views in the manifest.")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
