"""Generate Phase 2 datasets: normalised history (with the labelled pandemic overlay) and
synthetic parameters.

Writes only under data/. Originals in "Final CSV Files/" and the raw copies in data/historical/
are never modified. Exit code 0 on success, 1 if any data-quality check fails.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from co_pa import history as hist  # noqa: E402
from co_pa import overlay, pricing, quality, synthetic  # noqa: E402


def main() -> int:
    cfg = synthetic.load_config(ROOT / "config" / "synthetic.yaml")
    history = hist.load_history(ROOT / "data/historical" / hist.HISTORY_FILE)
    reasons = hist.load_reasons(ROOT / "data/historical" / hist.REASONS_FILE)
    # Validate the supplied files first, then apply the labelled synthetic overlay.
    problems = quality.check_history(
        history, cfg["cards"], cfg["history_start"], cfg["history_end"]
    )
    problems += quality.check_reasons(history, reasons)
    history, reasons = overlay.effective_data(history, reasons, cfg)
    problems += overlay.check_overlay(reasons, cfg)
    tiers = pricing.load_tiers(ROOT / "data/reference" / hist.PRICING_FILE)

    problems += quality.check_history(
        history, cfg["cards"], cfg["history_start"], cfg["history_end"]
    )
    problems += quality.check_reasons(history, reasons)
    problems += quality.check_pricing(tiers, cfg["cards"])

    sets = synthetic.generate_all(cfg, history, tiers)
    problems += quality.check_synthetic(sets, cfg)
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        return 1

    hist_out = hist.normalise_history(history[["card", "month", "volume"]])
    hist_out["Data Origin"] = overlay.label_history(history).to_numpy()
    hist_out.to_csv(ROOT / "data/historical" / "history_normalised.csv", index=False)
    drivers = hist.build_driver_history(reasons, cfg["driver_reasons"])
    drivers["Data Origin"] = overlay.label_reasons(
        reasons.loc[reasons["reason"].isin(cfg["driver_reasons"])]
    ).to_numpy()
    drivers.to_csv(ROOT / "data/historical" / "driver_history_normalised.csv", index=False)
    overlay.audit_table(reasons).to_csv(
        ROOT / "data/synthetic" / "pandemic_overlay_audit.csv", index=False
    )
    out_dir = ROOT / "data" / "synthetic"
    for name, df in sets.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)
    print(f"OK: {len(sets)} synthetic datasets and 2 normalised history files written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
