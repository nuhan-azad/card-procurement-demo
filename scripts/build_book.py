#!/usr/bin/env python
"""Build the seven tabs of the Workspace book `CO Card Optimization` from the CO_Dash_ views.

Default (report only): reads the book (GET), generates the new layout, runs the checks and writes
dashboards/book/generated_book.json. Nothing is sent to Workspace.

With --apply (and PA_APPROVED_TARGET_DATABASE equal to the connected database) it backs up the
current book to dashboards/book/backups/ and PUTs the new layout to that one book only. Tabs are
never added, removed or renamed. Re-running replaces the widgets it generated, so it is idempotent.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa import book, book_layout, book_writer  # noqa: E402
from co_pa import dashboard as dash  # noqa: E402
from co_pa.config import load_settings  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402
from co_pa.workspace_api import WorkspaceReader  # noqa: E402

log = logging.getLogger("co_pa")
OUT = PROJECT_ROOT / "dashboards" / "book"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Phase 7 Workspace book.")
    parser.add_argument("--apply", action="store_true", help="write the book (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        settings = load_settings()
        secrets = settings.secret_values()
        pages = dash.build_pages(load_model())
        views = {v.name: v.mdx for v in dash.all_views(pages)}
        reader = WorkspaceReader(settings)
        asset_id = reader.find_asset_id(book_writer.BOOK_PATH)
        current = reader.get_content(asset_id)
        if book_writer.tab_titles(current) != book_writer.EXPECTED_TABS:
            print("ERROR: the book's tabs are not the seven expected ones.", file=sys.stderr)
            return 1
        new = book.apply_tabs(current, book_layout.build_tab_items(pages, views))
        book_writer.assert_same_tabs(current, new)

        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "generated_book.json").write_text(json.dumps(new, indent=1), encoding="utf-8")
        expected = sorted(v.name for p in pages for v in p.views)
        placed = sorted(p[-1] for p in book_writer.view_paths(new))
        if placed != expected:
            print("ERROR: widgets placed do not match the 24 views.", file=sys.stderr)
            return 1
        for title, tab in zip(book_writer.tab_titles(new), new["layout"]["items"], strict=True):
            widgets = tab["items"][0]["items"][1:]
            n_views = sum(1 for w in widgets if "PAProperties" in w.get("features", {}))
            print(f"  {title}: {n_views} views, {len(widgets) - n_views} text blocks")
        print(
            f"{len(placed)} of {len(expected)} views placed. "
            "Wrote dashboards/book/generated_book.json"
        )
        if not args.apply:
            print("Report only. Nothing was written to Workspace.")
            return EXIT_OK

        backup, _ = book_writer.write_book(reader, settings, new, OUT / "backups")
        print(f"Book written and read back identical. Previous content saved to {backup.name}.")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
