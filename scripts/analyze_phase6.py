#!/usr/bin/env python
"""Phase 6 financial analysis: savings, cumulative savings, inventory value, working capital,
forecasting versus allocation benefit, and sensitivities.

READ ONLY. Plans the three strategies with the Phase 5 planner (same inputs, same code), prices them
with co_pa.financials (built on the independent reference simulator) and writes local files under
results/phase6/. Nothing is written to Planning Analytics. validate_phase6.py then checks the
deployed cubes against these numbers.

Usage:
  .venv/bin/python scripts/analyze_phase6.py             # Approved Forecast from the server
  .venv/bin/python scripts/analyze_phase6.py --offline   # uses the results/phase4_audit snapshot
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import plan_orders  # noqa: E402
from co_pa import financials as fin  # noqa: E402
from co_pa.config import load_settings  # noqa: E402
from co_pa.connection import open_service  # noqa: E402
from co_pa.errors import EXIT_OK, CoPaError, classify, redact  # noqa: E402
from co_pa.model_defs import PROJECT_ROOT, load_model  # noqa: E402
from co_pa.planner import plan_card  # noqa: E402

log = logging.getLogger("co_pa")
OUT = PROJECT_ROOT / "results" / "phase6"
STRATEGIES = ("Traditional Purchasing", "Lowest Unit Price", "AI-Informed Purchasing")
SCENARIOS = ("Base", "Upside", "Downside")
FIRST_YEAR = 2025
STORAGE_RATES = (0.0, 0.02, 0.04)
CAPITAL_RATES = (0.05, 0.10, 0.15)
PENALTY_FACTORS = (0.5, 1.0, 2.0)
DEMAND_MULTIPLIERS = (0.70, 0.85, 1.00, 1.15, 1.30)
KPI_FIELDS = (
    "purchase",
    "holding",
    "obsolescence",
    "shortage",
    "total",
    "inventory_build",
    "net_cost",
    "opening_value",
    "closing_value",
    "average_value",
    "fulfilled",
)


def kpi_row(k: fin.PeriodKpis) -> dict[str, float]:
    return {f: round(getattr(k, f), 4) for f in KPI_FIELDS}


def plan_everything(inputs, multipliers, buffer, share, cards):
    return {
        c: plan_card(inputs[c], {s: m[c] for s, m in multipliers.items()}, share, buffer)
        for c in cards
    }


def collect(plans, inputs, cards):
    """(strategy, scenario, card) -> (yearly list, all periods)."""
    out = {}
    for card in cards:
        for key, run in plans[card].runs.items():
            out[(*key, card)] = fin.run_kpis(inputs[card], run)
    return out


def total_over_cards(kpis, strategy, scenario, cards):
    years = None
    whole = fin.ZERO
    for card in cards:
        y, w = kpis[(strategy, scenario, card)]
        years = y if years is None else [a + b for a, b in zip(years, y, strict=True)]
        whole = whole + w
    return years, whole


def summary_frame(kpis, cards):
    rows = []
    for scenario in SCENARIOS:
        for strategy in STRATEGIES:
            for card in (*cards, "All Cards"):
                if card == "All Cards":
                    _, whole = total_over_cards(kpis, strategy, scenario, cards)
                    _, base = total_over_cards(kpis, fin.BASELINE, scenario, cards)
                else:
                    whole = kpis[(strategy, scenario, card)][1]
                    base = kpis[(fin.BASELINE, scenario, card)][1]
                s = fin.savings(base, whole)
                rows.append(
                    {
                        "scenario": scenario,
                        "strategy": strategy,
                        "card": card,
                        **kpi_row(whole),
                        "cost_per_card_fulfilled": round(
                            whole.total / whole.fulfilled if whole.fulfilled else 0.0, 6
                        ),
                        "savings_purchase": round(s.purchase, 4),
                        "savings_holding": round(s.holding, 4),
                        "savings_obsolescence": round(s.obsolescence, 4),
                        "savings_shortage": round(s.shortage, 4),
                        "savings_total": round(s.total, 4),
                        "savings_percent": round(s.percent, 6),
                        "net_savings": round(s.net, 4),
                        "working_capital_released": round(s.working_capital_released, 4),
                    }
                )
    return pd.DataFrame(rows)


def yearly_frame(kpis, cards):
    rows = []
    for scenario in SCENARIOS:
        base_years, _ = total_over_cards(kpis, fin.BASELINE, scenario, cards)
        running_base = fin.cumulative([b.total for b in base_years])
        for strategy in STRATEGIES:
            years, _ = total_over_cards(kpis, strategy, scenario, cards)
            saved = [fin.savings(b, y).total for b, y in zip(base_years, years, strict=True)]
            running = fin.cumulative(saved)
            for i, (y, b) in enumerate(zip(years, base_years, strict=True)):
                s = fin.savings(b, y)
                rows.append(
                    {
                        "scenario": scenario,
                        "strategy": strategy,
                        "year": FIRST_YEAR + i,
                        **kpi_row(y),
                        "baseline_total": round(b.total, 4),
                        "savings": round(s.total, 4),
                        "cumulative_savings": round(running[i], 4),
                        "cumulative_baseline_cost": round(running_base[i], 4),
                        "cumulative_savings_percent": round(running[i] / running_base[i], 6),
                        "working_capital_released": round(s.working_capital_released, 4),
                    }
                )
    return pd.DataFrame(rows)


def _decomp_row(scenario, card, d):
    return {
        "scenario": scenario,
        "card": card,
        "traditional_fixed_split": round(d.trad_fixed, 2),
        "traditional_searched_split": round(d.trad_searched, 2),
        "ai_fixed_split": round(d.ai_fixed, 2),
        "ai_searched_split": round(d.ai_searched, 2),
        "total_saving": round(d.total_saving, 2),
        "quantity_policy_effect": round(d.quantity_policy_effect, 2),
        "allocation_effect": round(d.allocation_effect, 2),
    }


def decomposition_frame(plans, inputs, multipliers, buffer, share, cards):
    rows = []
    totals: dict[str, fin.Decomposition] = {}
    for card in cards:
        parts = fin.decompose_card(
            inputs[card], plans[card], {s: m[card] for s, m in multipliers.items()}, share, buffer
        )
        for scenario, d in parts.items():
            totals[scenario] = totals[scenario] + d if scenario in totals else d
            rows.append(_decomp_row(scenario, card, d))
    for scenario, d in totals.items():
        rows.append(_decomp_row(scenario, "All Cards", d))
    return pd.DataFrame(rows)


def with_params(inputs, **changes):
    return {c: replace(i, params=replace(i.params, **changes)) for c, i in inputs.items()}


def scale_penalty(inputs, factor):
    return {
        c: replace(i, params=replace(i.params, shortage_penalty=i.params.shortage_penalty * factor))
        for c, i in inputs.items()
    }


def base_totals(plans, inputs, cards, extra=None):
    """Base-scenario totals per strategy summed over cards, the AI saving and its percentage."""
    totals = {}
    for strategy in STRATEGIES:
        total = 0.0
        for c in cards:
            run = plans[c].runs[(strategy, "Base")]
            total += extra(inputs[c], run) if extra else run.cost["total"]
        totals[strategy] = total
    base = totals[fin.BASELINE]
    ai = totals["AI-Informed Purchasing"]
    return totals, base - ai, 1 - ai / base


def sensitivity_frame(plans, inputs, multipliers, buffer, share, cards):
    rows = []

    def add(group, setting, result, note=""):
        totals, saving, pct = result
        rows.append(
            {
                "group": group,
                "setting": setting,
                **{f"total_{s}": round(totals[s], 2) for s in STRATEGIES},
                "ai_saving": round(saving, 2),
                "ai_saving_percent": round(pct, 6),
                "note": note,
            }
        )

    add(
        "Reference case",
        "Capital 10%, penalty x1, Reference Unit Value",
        base_totals(plans, inputs, cards),
    )

    for rate in CAPITAL_RATES:
        changed = with_params(inputs, capital_rate_annual=rate)
        replanned = plan_everything(changed, multipliers, buffer, share, cards)
        add("Capital cost rate (replanned)", f"{rate:.0%}", base_totals(replanned, changed, cards))

    for factor in PENALTY_FACTORS:
        changed = scale_penalty(inputs, factor)
        replanned = plan_everything(changed, multipliers, buffer, share, cards)
        add("Shortage penalty (replanned)", f"x{factor:g}", base_totals(replanned, changed, cards))

    add(
        "Stock valuation (plan fixed)",
        "Average price paid per unit",
        base_totals(plans, inputs, cards, lambda i, r: fin.revalue_at_paid_price(i, r)["total"]),
        "Holding and obsolescence rescaled by price paid / Reference Unit Value",
    )

    for rate in STORAGE_RATES:
        add(
            "Storage cost what-if (plan fixed)",
            f"{rate:.0%} of stock value per year",
            base_totals(
                plans,
                inputs,
                cards,
                lambda i, r, rate=rate: r.cost["total"] + fin.storage_cost(i, r, rate),
            ),
            "Not in the model (decision 8); shown only to test whether the ranking holds",
        )

    for m in DEMAND_MULTIPLIERS:
        totals = {s: 0.0 for s in STRATEGIES}
        for c in cards:
            for strategy, value in fin.sweep_costs(inputs[c], plans[c], buffer, m).items():
                totals[strategy] += value
        base, ai = totals[fin.BASELINE], totals["AI-Informed Purchasing"]
        add(
            "Demand level (shares fixed, realised demand scaled)",
            f"x{m:.2f}",
            (totals, base - ai, 1 - ai / base),
            "Quantity rules react to realised demand; the AI policy keeps its Approved Forecast",
        )
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 6 financial analysis (read only).")
    parser.add_argument("--offline", action="store_true", help="forecast from the audit snapshot")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    secrets: list[str] = []
    try:
        model = load_model()
        cards = model.dimensions["CO_Card_Type"].leaves[:4]
        months = [m for m in model.dimensions["CO_Time"].leaves if m >= plan_orders.FIRST_MONTH]
        if args.offline:
            forecast = plan_orders.read_forecast_snapshot(cards, months)
        else:
            settings = load_settings()
            secrets = settings.secret_values()
            with open_service(settings) as service:
                forecast = plan_orders.read_forecast_server(service, cards, months)
        inputs, multipliers, buffer, share = plan_orders.build_inputs(cards, months, forecast)
        plans = plan_everything(inputs, multipliers, buffer, share, cards)
        kpis = collect(plans, inputs, cards)

        OUT.mkdir(parents=True, exist_ok=True)
        summary = summary_frame(kpis, cards)
        yearly = yearly_frame(kpis, cards)
        decomposition = decomposition_frame(plans, inputs, multipliers, buffer, share, cards)
        sensitivity = sensitivity_frame(plans, inputs, multipliers, buffer, share, cards)
        summary.to_csv(OUT / "summary.csv", index=False)
        yearly.to_csv(OUT / "yearly_savings.csv", index=False)
        decomposition.to_csv(OUT / "decomposition.csv", index=False)
        sensitivity.to_csv(OUT / "sensitivity.csv", index=False)

        key = summary[(summary["card"] == "All Cards") & (summary["strategy"] != fin.BASELINE)]
        (OUT / "key_numbers.json").write_text(
            json.dumps(key.to_dict(orient="records"), indent=2), encoding="utf-8"
        )
        columns = ["scenario", "strategy", "total", "savings_total", "savings_percent"]
        print(key[[*columns, "net_savings", "working_capital_released"]].to_string(index=False))
        print("\nDecomposition (All Cards):")
        print(decomposition[decomposition["card"] == "All Cards"].round(0).to_string(index=False))
        print(f"\nFiles saved under {OUT.relative_to(PROJECT_ROOT)}/")
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, CoPaError) else classify(exc)
        print(f"ERROR [{err.label}]: {redact(err.message, secrets)}", file=sys.stderr)
        if args.verbose:
            log.debug("detail: %s", redact(repr(exc), secrets))
        return err.exit_code


if __name__ == "__main__":
    sys.exit(main())
