#!/usr/bin/env python
"""Read-only probe of the Planning Analytics Workspace content API (GET requests only).

Lists the assets under a Workspace folder (default /shared) and reports whether any asset already
uses the project prefix. It never creates, changes or deletes anything and never prints secrets.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import CO_PREFIX  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.workspace_api import DEFAULT_ROOT, WorkspaceReader  # noqa: E402

log = logging.getLogger("co_pa")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List Workspace assets (read-only).")
    parser.add_argument("--path", default=DEFAULT_ROOT, help="Workspace folder, e.g. shared")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        settings = load_settings()
        secrets = settings.secret_values()
        assets = WorkspaceReader(settings).list_assets(args.path)
        print(f"{len(assets)} asset(s) under /{args.path.strip('/')}")
        for a in assets:
            print(f"  {a.type:<10} {a.path}")
        owned = [a for a in assets if a.name.startswith(CO_PREFIX)]
        print(f"\nAssets named {CO_PREFIX}*: {len(owned)}")
        print("Read only. Nothing was created, changed or deleted.")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
