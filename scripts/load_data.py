#!/usr/bin/env python
"""Load the input data into the deployed CO_ cubes. REPORT ONLY BY DEFAULT.

Usage:
    python scripts/load_data.py            # validate and count cells locally; no connection
    python scripts/load_data.py --apply    # write input cells (needs PA_APPROVED_TARGET_DATABASE)

Loading only sets individual input cells. It never clears a cube, a view or a slice, and it
refuses to write into a cube that this project's manifest does not list as deployed.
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
from co_pa.loader import build_loads, validate_loads  # noqa: E402
from co_pa.model_defs import load_model  # noqa: E402

log = logging.getLogger("co_pa")
WRITE_BATCH = 1000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load CO_ input data (report only by default).")
    parser.add_argument("--apply", action="store_true", help="write input cells (gated)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        loads = build_loads(model)
        problems = validate_loads(model, loads)
        if problems:
            for problem in problems[:20]:
                print(f"LOAD ERROR: {problem}", file=sys.stderr)
            print(f"{len(problems)} problem(s); nothing was written.", file=sys.stderr)
            return 2

        print("Load plan (all cells validated against the model)")
        for load in loads:
            print(f"  {load.cube:<26} {load.count:>6} cells")
        print(f"  {'total':<26} {sum(load.count for load in loads):>6} cells")
        if not args.apply:
            print("\nReport only. Nothing was written.")
            return EXIT_OK

        settings = load_settings()
        secrets = settings.secret_values()
        check_write_allowed(settings, dry_run=False)
        manifest = Manifest.load()
        with open_service(settings) as service:
            for load in loads:
                if not manifest.is_deployed("cube", load.cube):
                    raise DeploymentBlockedError(
                        f"{load.cube} is not recorded as deployed by this project; not loading."
                    )
            for load in loads:
                cube = model.cubes[load.cube]
                for start in range(0, load.count, WRITE_BATCH):
                    # numeric 0 is the cell default, and write_values would send it as ""
                    batch = {
                        c: v
                        for c, v in load.cells[start : start + WRITE_BATCH]
                        if isinstance(v, str) or v != 0
                    }
                    if batch:
                        service.cells.write_values(load.cube, batch, dimensions=cube.dimensions)
                print(f"  loaded {load.cube}: {load.count} cells")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - top-level handler maps everything to an exit code
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
