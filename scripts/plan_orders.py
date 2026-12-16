#!/usr/bin/env python
"""Phase 5 order planner: plan, check against the independent reference, and (gated) write
decisions.

Writes DECISIONS only, never forecasts:
  - CO_Procurement_Orders / Order Quantity for every strategy x demand scenario, in the strategy's
    own
    allocation scenario (Traditional -> Split 70-30, Lowest Unit Price -> Lowest Price Rule,
    AI-Informed -> Custom). Slices are zeroed first with the project's own TI process
    CO_Clear_Order_Slice (it only ever zeroes Order Quantity of one slice).
  - CO_Supplier_Allocation / Allocation Share for the two non-preset allocation scenarios.
Inputs are read from data/ and the Approved Forecast already on the server (read only). The default
run
is a dry run that writes only local CSV/JSON under results/phase5/.

Usage:
  .venv/bin/python scripts/plan_orders.py                 # dry run, reads the server
  .venv/bin/python scripts/plan_orders.py --offline       # dry run from the last audit snapshot
  .venv/bin/python scripts/plan_orders.py --apply         # gated write, then read-back
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.deploy_safety import Manifest, check_write_allowed  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, DeploymentBlockedError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402
from co_pa.planner import CardInputs, CardPlan, SupplierCard, plan_card  # noqa: E402
from co_pa.pricing import load_tiers  # noqa: E402
from co_pa.reference import CardParams  # noqa: E402

log = logging.getLogger("co_pa")
DATA = PROJECT_ROOT / "data"
OUT = PROJECT_ROOT / "results" / "phase5"
SNAPSHOT = PROJECT_ROOT / "results" / "phase4_audit" / "CO_Card_Demand_snapshot.csv"
BACKTEST = PROJECT_ROOT / "results" / "phase4_audit" / "comparative_backtest.csv"
ORDERS = "CO_Procurement_Orders"
ALLOCATION = "CO_Supplier_Allocation"
CLEAR = "CO_Clear_Order_Slice"
FIRST_MONTH = "2025-01"
SUPPLIERS = ("Supplier A", "Supplier B")
STRATEGY_ALLOCATION = {
    "Traditional Purchasing": "Split 70-30",
    "Lowest Unit Price": "Lowest Price Rule",
    "AI-Informed Purchasing": "Custom",
}
CHUNK = 500


def read_forecast_server(service, cards: list[str], months: list[str]) -> dict[str, list[float]]:
    dims = service.cubes.get_dimension_names("CO_Card_Demand")
    out: dict[str, list[float]] = {}
    for card in cards:
        coords = [",".join(("Approved Forecast", card, m, "Demand Volume")) for m in months]
        values = service.cells.get_values("CO_Card_Demand", coords, dimensions=dims)
        if any(v in (None, "") for v in values):
            raise CoPaError(
                f"Approved Forecast is incomplete for {card}; run populate_approved_forecast."
            )
        out[card] = [float(v) for v in values]
    return out


def read_forecast_snapshot(cards: list[str], months: list[str]) -> dict[str, list[float]]:
    frame = pd.read_csv(SNAPSHOT)
    sub = frame[
        (frame["CO_Version"] == "Approved Forecast")
        & (frame["CO_Demand_Measure"] == "Demand Volume")
    ]
    out = {}
    for card in cards:
        series = sub[sub["CO_Card_Type"] == card].set_index("CO_Time")["Value"].astype(float)
        out[card] = [float(series[m]) for m in months]
    return out


def backtest_sigma(cards: list[str]) -> dict[str, float]:
    """Pooled backtest RMSE of the native univariate forecast, per card (leakage free, 12-month
    figure)."""
    frame = pd.read_csv(BACKTEST)
    pooled = frame[(frame["origin"] == "Pooled") & frame["method"].str.startswith("Univariate")]
    return {c: float(pooled[pooled["card"] == c]["RMSE"].iloc[0]) for c in cards}


def build_inputs(cards: list[str], months: list[str], forecast: dict[str, list[float]]):
    tiers = load_tiers(DATA / "reference" / "Supplier_Pricing_Final.csv")
    supply = pd.read_csv(DATA / "synthetic" / "supplier_parameters.csv").set_index(
        ["Supplier", "Card Type"]
    )
    inv = pd.read_csv(DATA / "synthetic" / "inventory_parameters.csv").set_index("Card Type")
    sched = pd.read_csv(DATA / "synthetic" / "scheduled_receipts.csv")
    hist = pd.read_csv(DATA / "historical" / "history_normalised.csv")
    mult = pd.read_csv(DATA / "synthetic" / "scenario_assumptions.csv")
    strat = pd.read_csv(DATA / "synthetic" / "strategy_parameters.csv")
    sigma = backtest_sigma(cards)

    def strat_value(strategy: str, parameter: str) -> float:
        row = strat[(strat["Strategy"] == strategy) & (strat["Parameter"] == parameter)]
        return float(row["Value"].iloc[0])

    inputs: dict[str, CardInputs] = {}
    for card in cards:
        suppliers = []
        for s in SUPPLIERS:
            r = supply.loc[(s, card)]
            tier_rows = tiers[(tiers["supplier"] == s) & (tiers["card"] == card)]
            suppliers.append(
                SupplierCard(
                    s,
                    int(r["Lead Time Months"]),
                    float(r["Monthly Capacity"]),
                    float(r["MOQ"]),
                    float(r["Min Share"]),
                    float(r["Max Share"]),
                    tuple(
                        (float(t), float(c))
                        for t, c in zip(tier_rows["threshold"], tier_rows["unit_cost"], strict=True)
                    ),
                )
            )
        scheduled = []
        for s in SUPPLIERS:
            series = [0.0] * len(months)
            rows = sched[(sched["Supplier"] == s) & (sched["Card Type"] == card)]
            for row in rows.itertuples(index=False):
                series[months.index(row[2])] += float(row[3])
            scheduled.append(tuple(series))
        h = hist[hist["Card Type"] == card].sort_values("Month")["Volume"].astype(float).tolist()
        i = inv.loc[card]
        inputs[card] = CardInputs(
            card=card,
            forecast=tuple(forecast[card]),
            history_tail=tuple(h[-12:]),
            params=CardParams(
                initial_inventory=float(i["Initial Inventory"]),
                unit_value=float(i["Reference Unit Value"]),
                capital_rate_annual=float(i["Capital Cost Annual Rate"]),
                obsolescence_rate=float(i["Obsolescence Monthly Rate"]),
                shortage_penalty=float(i["Shortage Penalty Per Card Month"]),
            ),
            service_target=float(i["Service Level Target"]),
            sigma_monthly=sigma[card],
            suppliers=(suppliers[0], suppliers[1]),
            scheduled=(scheduled[0], scheduled[1]),
        )
    multipliers = {
        sc: {
            c: float(
                mult[(mult["Demand Scenario"] == sc) & (mult["Card Type"] == c)][
                    "Demand Multiplier"
                ].iloc[0]
            )
            for c in cards
        }
        for sc in mult["Demand Scenario"].unique()
    }
    buffer = strat_value("Traditional Purchasing", "safety_buffer_months")
    share = strat_value("Traditional Purchasing", "allocation_share_supplier_a")
    return inputs, multipliers, buffer, share


def summarise(plans: dict[str, CardPlan]) -> pd.DataFrame:
    rows = []
    for card, plan in plans.items():
        for (strategy, scenario), run in plan.runs.items():
            demand = sum(run.realized)
            fulfilled = sum(m.demand_fulfilled for m in run.months)
            rows.append(
                {
                    "card": card,
                    "strategy": strategy,
                    "scenario": scenario,
                    **{k: round(v, 2) for k, v in run.cost.items()},
                    "demand": round(demand),
                    "fill_rate": round(fulfilled / demand, 4),
                    "peak_backorder": round(max(m.ending_backorder for m in run.months)),
                    "ending_inventory": round(run.months[-1].ending_inventory),
                }
            )
    return pd.DataFrame(rows)


def build_cells(plans, months):
    order_cells: dict[tuple[str, ...], float] = {}
    share_cells: dict[tuple[str, ...], float] = {}
    for card, plan in plans.items():
        for (strategy, scenario), run in plan.runs.items():
            allocation = STRATEGY_ALLOCATION[strategy]
            for si, supplier in enumerate(SUPPLIERS):
                for t, month in enumerate(months):
                    q = run.orders[si][t]
                    if q > 0:
                        key = (
                            strategy,
                            scenario,
                            allocation,
                            card,
                            supplier,
                            month,
                            "Order Quantity",
                        )
                        order_cells[key] = q
        for strategy in ("Lowest Unit Price", "AI-Informed Purchasing"):
            run = plan.runs[(strategy, "Base")]
            allocation = STRATEGY_ALLOCATION[strategy]
            for t, month in enumerate(months):
                a = run.share_a[t]
                share_cells[
                    (strategy, allocation, card, "Supplier A", month, "Allocation Share")
                ] = a
                share_cells[
                    (strategy, allocation, card, "Supplier B", month, "Allocation Share")
                ] = 1.0 - a
    return order_cells, share_cells


def _write(service, cube, cells):
    dims = service.cubes.get_dimension_names(cube)
    items = list(cells.items())
    for start in range(0, len(items), CHUNK):
        service.cells.write_values(cube, dict(items[start : start + CHUNK]), dimensions=dims)


def _read(service, cube, coords):
    dims = service.cubes.get_dimension_names(cube)
    out = []
    for start in range(0, len(coords), CHUNK):
        chunk = coords[start : start + CHUNK]
        out.extend(service.cells.get_values(cube, [",".join(c) for c in chunk], dimensions=dims))
    return [0.0 if v in (None, "") else float(v) for v in out]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan orders for all strategies; optional gated write."
    )
    parser.add_argument(
        "--apply", action="store_true", help="write decisions to the server (gated)"
    )
    parser.add_argument(
        "--offline", action="store_true", help="read the forecast from the audit snapshot"
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        settings = load_settings()
        secrets = settings.secret_values()
        cards = model.dimensions["CO_Card_Type"].leaves[:4]
        months = [m for m in model.dimensions["CO_Time"].leaves if m >= FIRST_MONTH]
        if len(months) != 96:
            raise CoPaError(f"Expected 96 horizon months, found {len(months)}")

        def plan_all(forecast):
            inputs, multipliers, buffer, share = build_inputs(cards, months, forecast)
            return {
                c: plan_card(inputs[c], {s: m[c] for s, m in multipliers.items()}, share, buffer)
                for c in cards
            }

        def finish(plans, service) -> int:
            OUT.mkdir(parents=True, exist_ok=True)
            summary = summarise(plans)
            summary.to_csv(OUT / "plan_summary.csv", index=False)
            order_cells, share_cells = build_cells(plans, months)
            shares = {c: p.year_shares for c, p in plans.items()}
            (OUT / "year_shares.json").write_text(json.dumps(shares, indent=2), encoding="utf-8")
            pd.DataFrame(
                [(*k, v) for k, v in order_cells.items()],
                columns=[
                    "strategy",
                    "demand_scenario",
                    "allocation",
                    "card",
                    "supplier",
                    "month",
                    "measure",
                    "value",
                ],
            ).to_csv(OUT / "planned_orders.csv", index=False)
            base = summary[summary["scenario"] == "Base"].pivot_table(
                index="card", columns="strategy", values="total"
            )
            print("Base total relevant cost by card and strategy:")
            print(base.round(0).to_string())
            print(
                f"\norders to write: {len(order_cells)} non-zero cells; "
                f"shares to write: {len(share_cells)} cells"
            )
            if not args.apply:
                print("\n[DRY RUN ONLY] Nothing was written. Files saved under results/phase5/.")
                return EXIT_OK

            check_write_allowed(settings, dry_run=False)
            manifest = Manifest.load()
            for kind, name in (("cube", ORDERS), ("cube", ALLOCATION), ("process", CLEAR)):
                if not manifest.is_deployed(kind, name):
                    raise DeploymentBlockedError(f"{name} is not recorded as deployed.")
            for strategy, allocation in STRATEGY_ALLOCATION.items():
                for scenario in ("Base", "Upside", "Downside"):
                    ok, status, log_file = service.processes.execute_with_return(
                        CLEAR,
                        pStrategy=strategy,
                        pDemandScenario=scenario,
                        pAllocationScenario=allocation,
                    )
                    if not ok:
                        raise CoPaError(
                            f"{CLEAR} did not finish ({status}); see server log {log_file}"
                        )
            _write(service, ORDERS, order_cells)
            _write(service, ALLOCATION, share_cells)
            for cube, cells in ((ORDERS, order_cells), (ALLOCATION, share_cells)):
                coords = list(cells)
                got = _read(service, cube, coords)
                bad = [
                    (c, cells[c], g)
                    for c, g in zip(coords, got, strict=True)
                    if abs(g - cells[c]) > 1e-4
                ]
                if bad:
                    raise CoPaError(
                        f"Read-back failed for {len(bad)} {cube} cells, first: {bad[:3]}"
                    )
                print(f"wrote and verified {len(coords)} cells in {cube}")
            return EXIT_OK

        if args.offline and not args.apply:
            return finish(plan_all(read_forecast_snapshot(cards, months)), None)
        with open_service(settings) as service:
            return finish(plan_all(read_forecast_server(service, cards, months)), service)
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
