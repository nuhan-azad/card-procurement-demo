#!/usr/bin/env python
"""Phase 5 read-only validation: do the deployed cubes agree with the independent Python reference?

Checks (GET reads only, nothing is written):
  1. every strategy x demand scenario x card: monthly Ending Inventory, Ending Backorder, Demand
     Fulfilled and Receipts in CO_Inventory_Planning equal reference.simulate_card run on the orders
     and demand read from the server
  2. monthly balance identity in the cube: Beginning + Receipts - Fulfilled - Obsolescence = Ending
  3. total relevant cost per strategy x scenario x card (Summary cube) equals the Python cost
  4. constraints on the stored orders: capacity, MOQ and share bounds
  5. time roll-up (blocker B1): quarter and year closing balances equal the last month; cards sum
Exit 0 only if every check passes. Report saved to results/phase5/validation.json.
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
from co_pa.errors import CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402
from co_pa.reference import simulate_card, tier_price  # noqa: E402

log = logging.getLogger("co_pa")
OUT = PROJECT_ROOT / "results" / "phase5"
EXIT_VALIDATION_FAILED = 8
STRATEGIES = {
    "Traditional Purchasing": "Split 70-30",
    "Lowest Unit Price": "Lowest Price Rule",
    "AI-Informed Purchasing": "Custom",
}
SCENARIOS = ("Base", "Upside", "Downside")
SUPPLIERS = ("Supplier A", "Supplier B")
CHUNK = 500
TOL = 1e-3


def read(service, cube, coords):
    dims = service.cubes.get_dimension_names(cube)
    out = []
    for i in range(0, len(coords), CHUNK):
        chunk = coords[i : i + CHUNK]
        out.extend(service.cells.get_values(cube, [",".join(c) for c in chunk], dimensions=dims))
    return [0.0 if v in (None, "") else float(v) for v in out]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only Phase 5 validation against the reference."
    )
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
        months = [m for m in model.dimensions["CO_Time"].leaves if m >= "2025-01"]
        with open_service(settings) as service:
            # parameters from the server (not from files) so the cubes are what is tested
            inv_cells = {}
            for c in cards:
                names = (
                    "Initial Inventory",
                    "Reference Unit Value",
                    "Capital Cost Annual Rate",
                    "Obsolescence Monthly Rate",
                    "Shortage Penalty Per Card Month",
                )
                vals = read(service, "CO_Inventory_Parameters", [(c, n) for n in names])
                inv_cells[c] = dict(zip(names, vals, strict=True))
            from co_pa.reference import CardParams

            params = {
                c: CardParams(
                    v["Initial Inventory"],
                    v["Reference Unit Value"],
                    v["Capital Cost Annual Rate"],
                    v["Obsolescence Monthly Rate"],
                    v["Shortage Penalty Per Card Month"],
                )
                for c, v in inv_cells.items()
            }
            mult = {
                (s, c): read(service, "CO_Scenario_Assumptions", [(s, c, "Demand Multiplier")])[0]
                for s in SCENARIOS
                for c in cards
            }
            approved = {
                c: read(
                    service,
                    "CO_Card_Demand",
                    [("Approved Forecast", c, m, "Demand Volume") for m in months],
                )
                for c in cards
            }
            supply = {
                (s, c): dict(
                    zip(
                        ("Lead Time Months", "Monthly Capacity", "MOQ", "Min Share", "Max Share"),
                        read(
                            service,
                            "CO_Supply_Parameters",
                            [
                                (s, c, n)
                                for n in (
                                    "Lead Time Months",
                                    "Monthly Capacity",
                                    "MOQ",
                                    "Min Share",
                                    "Max Share",
                                )
                            ],
                        ),
                        strict=True,
                    )
                )
                for s in SUPPLIERS
                for c in cards
            }
            tiers = {}
            for s in SUPPLIERS:
                for c in cards:
                    cells = []
                    for k in range(1, 8):
                        cells += [
                            (s, c, f"Tier {k}", "Order Threshold"),
                            (s, c, f"Tier {k}", "Unit Cost"),
                        ]
                    vals = read(service, "CO_Supplier_Pricing", cells)
                    tiers[(s, c)] = [(vals[i], vals[i + 1]) for i in range(0, len(vals), 2)]

            worst = {"inv": 0.0, "bo": 0.0, "fulfilled": 0.0, "cost": 0.0, "balance": 0.0}
            cost_rows = []
            bad_constraints = 0
            for strategy, alloc in STRATEGIES.items():
                for scen in SCENARIOS:
                    for c in cards:
                        key = (strategy, scen, alloc, c)
                        orders = {
                            s: read(
                                service,
                                "CO_Procurement_Orders",
                                [(*key, s, m, "Order Quantity") for m in months],
                            )
                            for s in SUPPLIERS
                        }
                        receipts_cube = read(
                            service,
                            "CO_Procurement_Orders",
                            [(*key, "All Suppliers", m, "Receipt Quantity") for m in months],
                        )
                        realized = [d * mult[(scen, c)] for d in approved[c]]
                        sched_total = read(
                            service,
                            "CO_Procurement_Orders",
                            [
                                (*key, "All Suppliers", m, "Scheduled Receipt Quantity")
                                for m in months
                            ],
                        )
                        receipts = []
                        for t in range(len(months)):
                            r = sched_total[t]
                            for s in SUPPLIERS:
                                lead = int(supply[(s, c)]["Lead Time Months"])
                                if t - lead >= 0:
                                    r += orders[s][t - lead]
                            receipts.append(r)
                        ref = simulate_card(realized, receipts, params[c])
                        inv_key = (strategy, scen, alloc, c)
                        names = (
                            "Ending Inventory",
                            "Ending Backorder",
                            "Demand Fulfilled",
                            "Receipts",
                            "Beginning Inventory",
                            "Obsolescence Quantity",
                        )
                        cols = {
                            n: read(
                                service, "CO_Inventory_Planning", [(*inv_key, m, n) for m in months]
                            )
                            for n in names
                        }
                        worst["inv"] = max(
                            worst["inv"],
                            max(
                                abs(a - r.ending_inventory)
                                for a, r in zip(cols["Ending Inventory"], ref, strict=True)
                            ),
                        )
                        worst["bo"] = max(
                            worst["bo"],
                            max(
                                abs(a - r.ending_backorder)
                                for a, r in zip(cols["Ending Backorder"], ref, strict=True)
                            ),
                        )
                        worst["fulfilled"] = max(
                            worst["fulfilled"],
                            max(
                                abs(a - r.demand_fulfilled)
                                for a, r in zip(cols["Demand Fulfilled"], ref, strict=True)
                            ),
                        )
                        worst["fulfilled"] = max(
                            worst["fulfilled"],
                            max(
                                abs(a - b)
                                for a, b in zip(cols["Receipts"], receipts_cube, strict=True)
                            ),
                        )
                        worst["balance"] = max(
                            worst["balance"],
                            max(
                                abs(
                                    cols["Beginning Inventory"][t]
                                    + cols["Receipts"][t]
                                    - cols["Demand Fulfilled"][t]
                                    - cols["Obsolescence Quantity"][t]
                                    - cols["Ending Inventory"][t]
                                )
                                for t in range(len(months))
                            ),
                        )
                        # constraints on stored orders and cost reference
                        total_orders = [
                            orders["Supplier A"][t] + orders["Supplier B"][t]
                            for t in range(len(months))
                        ]
                        for t in range(len(months)):
                            for s in SUPPLIERS:
                                q = orders[s][t]
                                p = supply[(s, c)]
                                if q > p["Monthly Capacity"] + TOL:
                                    bad_constraints += 1
                                if q > 0 and q < p["MOQ"] - TOL:
                                    bad_constraints += 1
                            if total_orders[t] > 0:
                                share = orders["Supplier A"][t] / total_orders[t]
                                pa, pb = supply[("Supplier A", c)], supply[("Supplier B", c)]
                                if not (pa["Min Share"] - 1e-6 <= share <= pa["Max Share"] + 1e-6):
                                    bad_constraints += 1
                                if not (
                                    pb["Min Share"] - 1e-6 <= 1 - share <= pb["Max Share"] + 1e-6
                                ):
                                    bad_constraints += 1
                        purchase = 0.0
                        for s in SUPPLIERS:
                            for y in range(0, len(months), 12):
                                vol = sum(orders[s][y : y + 12])
                                if vol > 0:
                                    purchase += vol * tier_price(vol, tiers[(s, c)])
                        python_total = purchase + sum(
                            r.holding_cost + r.obsolescence_cost + r.shortage_cost for r in ref
                        )
                        year_totals = read(
                            service,
                            "CO_Scenario_Summary",
                            [
                                (strategy, scen, c, f"Y{y}", "Total Relevant Cost")
                                for y in range(2025, 2033)
                            ],
                        )
                        all_periods = read(
                            service,
                            "CO_Scenario_Summary",
                            [(strategy, scen, c, "All Periods", "Total Relevant Cost")],
                        )[0]
                        cost_rows.append(
                            (strategy, scen, c, python_total, all_periods, sum(year_totals))
                        )
                        worst["cost"] = max(
                            worst["cost"],
                            abs(python_total - all_periods) / max(1.0, abs(python_total)),
                        )

            n = len(STRATEGIES) * len(SCENARIOS) * len(cards)
            check(
                f"Ending Inventory equals reference ({n} series x 96 months)",
                worst["inv"] < TOL,
                f"max abs diff {worst['inv']:.6f}",
            )
            check(
                "Ending Backorder equals reference",
                worst["bo"] < TOL,
                f"max abs diff {worst['bo']:.6f}",
            )
            check(
                "Demand Fulfilled and Receipts equal reference",
                worst["fulfilled"] < TOL,
                f"max abs diff {worst['fulfilled']:.6f}",
            )
            check(
                "Monthly balance identity holds in the cube",
                worst["balance"] < TOL,
                f"max abs gap {worst['balance']:.6f}",
            )
            check(
                "Orders respect capacity, MOQ and share bounds",
                bad_constraints == 0,
                f"{bad_constraints} violations",
            )
            check(
                "Total Relevant Cost (All Periods) equals Python cost",
                worst["cost"] < 1e-9 + 1e-7,
                f"max relative diff {worst['cost']:.3e}",
            )
            yearly_gap = max(abs(r[4] - r[5]) / max(1.0, abs(r[4])) for r in cost_rows)
            check(
                "Yearly totals add up to All Periods",
                yearly_gap < 1e-9,
                f"max relative diff {yearly_gap:.3e}",
            )

            # B1 roll-up on one slice of each kind
            S = ("AI-Informed Purchasing", "Base", "Custom")
            roll_ok = True
            detail = []
            for card in cards:
                last = read(
                    service, "CO_Inventory_Planning", [(*S, card, "2032-12", "Ending Inventory")]
                )[0]
                for period in ("2032-Q4", "Y2032", "All Periods"):
                    v = read(
                        service, "CO_Inventory_Planning", [(*S, card, period, "Ending Inventory")]
                    )[0]
                    if abs(v - last) > TOL:
                        roll_ok = False
                        detail.append(f"{card} {period}: {v} vs {last}")
                first = read(
                    service, "CO_Inventory_Planning", [(*S, card, "2025-01", "Beginning Inventory")]
                )[0]
                v = read(
                    service, "CO_Inventory_Planning", [(*S, card, "Y2025", "Beginning Inventory")]
                )[0]
                if abs(v - first) > TOL:
                    roll_ok = False
                    detail.append(f"{card} Y2025 beginning {v} vs {first}")
            total_last = read(
                service, "CO_Inventory_Planning", [(*S, "All Cards", "2032-12", "Ending Inventory")]
            )[0]
            sum_last = sum(
                read(
                    service,
                    "CO_Inventory_Planning",
                    [(*S, c, "2032-12", "Ending Inventory") for c in cards],
                )
            )
            check("Closing balances roll up over time (B1)", roll_ok, "; ".join(detail[:3]))
            check(
                "Closing balances sum over cards",
                abs(total_last - sum_last) < TOL,
                f"{total_last:.2f} vs {sum_last:.2f}",
            )

            report["cost_rows"] = [
                {"strategy": a, "scenario": b, "card": c, "python": d, "cube": e}
                for a, b, c, d, e, _ in cost_rows
            ]
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n{len(report['checks']) - len(failures)} of {len(report['checks'])} checks passed")
        return 0 if not failures else EXIT_VALIDATION_FAILED
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
