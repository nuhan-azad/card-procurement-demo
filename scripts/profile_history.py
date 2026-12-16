"""Profile the supplied history and write results/history_profile.json (read-only on inputs)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from co_pa import history as hist  # noqa: E402
from co_pa import overlay, pricing, profiling, synthetic  # noqa: E402


def main() -> int:
    history = hist.load_history(ROOT / "data/historical" / hist.HISTORY_FILE)
    reasons = hist.load_reasons(ROOT / "data/historical" / hist.REASONS_FILE)
    tiers = pricing.load_tiers(ROOT / "data/reference" / hist.PRICING_FILE)
    cfg = synthetic.load_config(ROOT / "config" / "synthetic.yaml")

    # Profile the supplied data (no overlay) and the effective data (what forecasts will use).
    supplied_dip = {
        c: profiling.pandemic_dip(hist.monthly_series(history, c))
        for c in sorted(history["card"].unique())
    }
    history, reasons = overlay.effective_data(history, reasons, cfg)

    cards = sorted(history["card"].unique())
    per_card = {c: profiling.profile_card(hist.monthly_series(history, c)) for c in cards}
    latest = {
        c: float(hist.monthly_series(history, c).loc["2024-01":"2024-12"].sum()) for c in cards
    }
    report = {
        "pandemic_overlay_enabled": bool((cfg.get("pandemic_overlay") or {}).get("enabled")),
        "supplied_pandemic_dip": supplied_dip,
        "cards": per_card,
        "reasons_reconcile": profiling.reasons_reconcile(history, reasons),
        "tier_coverage_2024_volume": profiling.tier_coverage(tiers, latest),
    }
    out = ROOT / "results" / "history_profile.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
