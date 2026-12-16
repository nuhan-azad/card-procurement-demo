#!/usr/bin/env python
"""Phase 6 read-only validation: do the deployed CO_Scenario_Summary rules agree with Python?

Checks (GET reads only, nothing is written):
  1. every Phase 6 measure, per strategy x scenario x card (and All Cards), for All Periods and
     for each contract year, equals co_pa.financials computed from the same plan
  2. cumulative savings and cumulative baseline cost, month by month for All Cards
  3. identities inside the cube: category savings add up to Savings vs Baseline; Net Savings equals
     Savings vs Baseline minus the change in inventory build; the Traditional baseline saves 0
  4. the cube's Total Relevant Cost equals the Phase 5 plan (results/phase5/plan_summary.csv)
Exit 0 only if every check passes. Report saved to results/phase6/validation.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze_phase6 as ap  # noqa: E402
import plan_orders  # noqa: E402
from co_pa import financials as fin  # noqa: E402
from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.errors import CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402

log = logging.getLogger("co_pa")
CUBE = "CO_Scenario_Summary"
OUT = PROJECT_ROOT / "results" / "phase6"
EXIT_VALIDATION_FAILED = 8
CHUNK = 500
TOL = 1e-3
REL_TOL = 1e-9


def read(service, coords):
    dims = service.cubes.get_dimension_names(CUBE)
    out = []
    for i in range(0, len(coords), CHUNK):
        chunk = coords[i : i + CHUNK]
        out.extend(service.cells.get_values(CUBE, [",".join(c) for c in chunk], dimensions=dims))
    return [0.0 if v in (None, "") else float(v) for v in out]


def expected_measures(k: fin.PeriodKpis, base: fin.PeriodKpis) -> dict[str, float]:
    s = fin.savings(base, k)
    return {
        "Purchase Cost": k.purchase,
        "Holding Cost": k.holding,
        "Obsolescence Cost": k.obsolescence,
        "Shortage Cost": k.shortage,
        "Total Relevant Cost": k.total,
        "Demand Fulfilled": k.fulfilled,
        "Opening Inventory Value": k.opening_value,
        "Ending Inventory Value": k.closing_value,
        "Average Inventory Value": k.average_value,
        "Inventory Build Value": k.inventory_build,
        "Total Cost Net of Inventory Build": k.net_cost,
        "Baseline Total Relevant Cost": base.total,
        "Savings vs Baseline": s.total,
        "Savings Percent vs Baseline": s.percent,
        "Purchase Savings": s.purchase,
        "Holding Savings": s.holding,
        "Obsolescence Savings": s.obsolescence,
        "Shortage Savings": s.shortage,
        "Net Savings vs Baseline": s.net,
        "Working Capital Released": s.working_capital_released,
        "Closing Working Capital Released": base.closing_value - k.closing_value,
        "Cost per Card Fulfilled": k.total / k.fulfilled if k.fulfilled else 0.0,
    }


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(TOL, REL_TOL * max(abs(a), abs(b)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 6 validation against Python.")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    failures: list[str] = []
    report: dict = {"checks": []}

    def check(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")
        if not ok:
            failures.append(name)

    try:
        model = load_model()
        settings = load_settings()
        secrets = settings.secret_values()
        cards = model.dimensions["CO_Card_Type"].leaves[:4]
        months = [m for m in model.dimensions["CO_Time"].leaves if m >= plan_orders.FIRST_MONTH]
        with open_service(settings) as service:
            forecast = plan_orders.read_forecast_server(service, cards, months)
            inputs, multipliers, buffer, share = plan_orders.build_inputs(cards, months, forecast)
            plans = ap.plan_everything(inputs, multipliers, buffer, share, cards)
            kpis = ap.collect(plans, inputs, cards)
            periods = ["All Periods", *[f"Y{ap.FIRST_YEAR + i}" for i in range(len(months) // 12)]]

            # 1. every measure, every period
            worst = 0.0
            bad = 0
            cells = 0
            by_key: dict[tuple[str, str, str, str], dict[str, float]] = {}
            for scenario in ap.SCENARIOS:
                for strategy in ap.STRATEGIES:
                    for card in (*cards, "All Cards"):
                        if card == "All Cards":
                            yrs, whole = ap.total_over_cards(kpis, strategy, scenario, cards)
                            byrs, bwhole = ap.total_over_cards(kpis, fin.BASELINE, scenario, cards)
                        else:
                            yrs, whole = kpis[(strategy, scenario, card)]
                            byrs, bwhole = kpis[(fin.BASELINE, scenario, card)]
                        exp_by_period = {"All Periods": expected_measures(whole, bwhole)}
                        for i, (y, b) in enumerate(zip(yrs, byrs, strict=True)):
                            exp_by_period[f"Y{ap.FIRST_YEAR + i}"] = expected_measures(y, b)
                        for period in periods:
                            expected = exp_by_period[period]
                            names = list(expected)
                            got = read(
                                service, [(strategy, scenario, card, period, n) for n in names]
                            )
                            by_key[(strategy, scenario, card, period)] = dict(
                                zip(names, got, strict=True)
                            )
                            for n, g in zip(names, got, strict=True):
                                cells += 1
                                diff = abs(g - expected[n])
                                worst = max(
                                    worst, diff if n != "Savings Percent vs Baseline" else 0
                                )
                                if not close(g, expected[n]):
                                    bad += 1
                                    if bad <= 10:
                                        print(
                                            f"    mismatch {strategy}/{scenario}/{card}/"
                                            f"{period}/{n}: cube {g:.6f} "
                                            f"python {expected[n]:.6f}"
                                        )
            check(
                f"All Phase 6 measures equal Python ({cells} cells)",
                bad == 0,
                f"{bad} mismatches, max abs diff {worst:.6f}",
            )

            # 2. cumulative savings, month by month, All Cards
            bad = 0
            worst = 0.0
            for scenario in ap.SCENARIOS:
                base_monthly = [0.0] * len(months)
                for c in cards:
                    for t, v in enumerate(
                        fin.monthly_totals(inputs[c], plans[c].runs[(fin.BASELINE, scenario)])
                    ):
                        base_monthly[t] += v
                cum_base = fin.cumulative(base_monthly)
                for strategy in ap.STRATEGIES:
                    monthly = [0.0] * len(months)
                    for c in cards:
                        for t, v in enumerate(
                            fin.monthly_totals(inputs[c], plans[c].runs[(strategy, scenario)])
                        ):
                            monthly[t] += v
                    cum_savings = fin.cumulative(
                        [b - m for b, m in zip(base_monthly, monthly, strict=True)]
                    )
                    got_s = read(
                        service,
                        [
                            (strategy, scenario, "All Cards", m, "Cumulative Savings vs Baseline")
                            for m in months
                        ],
                    )
                    got_b = read(
                        service,
                        [
                            (strategy, scenario, "All Cards", m, "Cumulative Baseline Cost")
                            for m in months
                        ],
                    )
                    for g, e in [
                        *zip(got_s, cum_savings, strict=True),
                        *zip(got_b, cum_base, strict=True),
                    ]:
                        worst = max(worst, abs(g - e))
                        bad += not close(g, e)
                    # period rows show the running total at their last month
                    for period, idx in (("All Periods", len(months) - 1), ("Y2027", 35)):
                        g = read(
                            service,
                            [
                                (
                                    strategy,
                                    scenario,
                                    "All Cards",
                                    period,
                                    "Cumulative Savings vs Baseline",
                                )
                            ],
                        )[0]
                        worst = max(worst, abs(g - cum_savings[idx]))
                        bad += not close(g, cum_savings[idx])
            check(
                "Cumulative savings and baseline cost equal Python (96 months, All Cards)",
                bad == 0,
                f"{bad} mismatches, max abs diff {worst:.6f}",
            )

            # 3. identities inside the cube
            gap = net_gap = baseline_nonzero = 0.0
            for (strategy, scenario, card, period), v in by_key.items():
                parts = (
                    v["Purchase Savings"]
                    + v["Holding Savings"]
                    + v["Obsolescence Savings"]
                    + v["Shortage Savings"]
                )
                gap = max(gap, abs(parts - v["Savings vs Baseline"]))
                baseline_build = by_key[(fin.BASELINE, scenario, card, period)][
                    "Inventory Build Value"
                ]
                expected_net = v["Savings vs Baseline"] - (
                    baseline_build - v["Inventory Build Value"]
                )
                net_gap = max(net_gap, abs(v["Net Savings vs Baseline"] - expected_net))
                if strategy == fin.BASELINE:
                    baseline_nonzero = max(
                        baseline_nonzero,
                        abs(v["Savings vs Baseline"]),
                        abs(v["Working Capital Released"]),
                        abs(v["Net Savings vs Baseline"]),
                    )
            check(
                "Category savings add up to Savings vs Baseline",
                gap <= 0.1,
                f"max abs gap {gap:.6f}",
            )
            check(
                "Net Savings = Savings - (baseline build - strategy build)",
                net_gap <= 0.1,
                f"max abs gap {net_gap:.6f}",
            )
            check(
                "Traditional Purchasing saves 0 against itself",
                baseline_nonzero <= TOL,
                f"max abs value {baseline_nonzero:.6f}",
            )

            # 4. total cost equals Phase 5
            plan = pd.read_csv(PROJECT_ROOT / "results" / "phase5" / "plan_summary.csv")
            worst = 0.0
            for r in plan.itertuples(index=False):
                got = by_key[(r.strategy, r.scenario, r.card, "All Periods")]["Total Relevant Cost"]
                worst = max(worst, abs(got - r.total))
            check(
                "Total Relevant Cost (All Periods) equals the Phase 5 plan",
                worst <= 0.01,
                f"max abs diff {worst:.4f} (plan_summary.csv is rounded to 2 decimals)",
            )

        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n{len(report['checks']) - len(failures)} of {len(report['checks'])} checks passed")
        return EXIT_VALIDATION_FAILED if failures else 0
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
