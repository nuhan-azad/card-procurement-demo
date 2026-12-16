"""Phase 6 financial analysis: definitions, identities and the model changes behind them."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from co_pa import financials as fin
from co_pa.planner import (
    MONTHS_PER_YEAR,
    CardInputs,
    SupplierCard,
    expand_year_shares,
    plan_card,
    run_policy,
    traditional_policy,
)
from co_pa.reference import CardParams, tier_price

ROOT = Path(__file__).resolve().parents[2]
MONTHS = 24
TIERS_A = ((1000.0, 1.20), (20000.0, 1.00), (60000.0, 0.90))
TIERS_B = ((500.0, 1.30), (15000.0, 1.10), (50000.0, 0.95))


@pytest.fixture(scope="module")
def inputs() -> CardInputs:
    zero = tuple([0.0] * MONTHS)
    return CardInputs(
        card="Test",
        forecast=tuple(3000.0 + 200.0 * (i % 12) for i in range(MONTHS)),
        history_tail=tuple([3000.0] * 12),
        params=CardParams(5000.0, 2.0, 0.1, 0.002, 0.5),
        service_target=0.95,
        sigma_monthly=400.0,
        suppliers=(
            SupplierCard("Supplier A", 2, 9000.0, 600.0, 0.1, 0.9, TIERS_A),
            SupplierCard("Supplier B", 1, 8000.0, 400.0, 0.1, 0.9, TIERS_B),
        ),
        scheduled=(zero, zero),
    )


@pytest.fixture(scope="module")
def plan(inputs):
    return plan_card(inputs, {"Base": 1.0, "Upside": 1.15, "Downside": 0.85}, 0.7, 1.0)


def test_all_periods_total_matches_planner_cost(inputs, plan):
    for run in plan.runs.values():
        _, whole = fin.run_kpis(inputs, run)
        for category in ("purchase", "holding", "obsolescence", "shortage", "total"):
            assert math.isclose(getattr(whole, category), run.cost[category], rel_tol=1e-9)


def test_years_add_up_to_all_periods(inputs, plan):
    run = plan.runs[("AI-Informed Purchasing", "Base")]
    years, whole = fin.run_kpis(inputs, run)
    assert len(years) == MONTHS // MONTHS_PER_YEAR
    assert math.isclose(sum(y.total for y in years), whole.total, rel_tol=1e-9)
    assert math.isclose(sum(y.fulfilled for y in years), whole.fulfilled, rel_tol=1e-9)


def test_balances_do_not_add_across_years(inputs, plan):
    run = plan.runs[("Traditional Purchasing", "Base")]
    years, whole = fin.run_kpis(inputs, run)
    assert whole.opening_value == years[0].opening_value
    assert whole.closing_value == years[-1].closing_value
    assert math.isclose(years[0].closing_value, years[1].opening_value, rel_tol=1e-9)


def test_stock_is_valued_at_reference_unit_value(inputs, plan):
    run = plan.runs[("Traditional Purchasing", "Base")]
    _, whole = fin.run_kpis(inputs, run)
    assert math.isclose(
        whole.closing_value, run.months[-1].ending_inventory * inputs.params.unit_value
    )
    assert math.isclose(whole.opening_value, inputs.params.initial_inventory * 2.0)


def test_net_cost_subtracts_inventory_build(inputs, plan):
    _, whole = fin.run_kpis(inputs, plan.runs[("AI-Informed Purchasing", "Base")])
    assert math.isclose(whole.net_cost, whole.total - (whole.closing_value - whole.opening_value))


def test_savings_categories_add_up_and_baseline_saves_nothing(inputs, plan):
    _, base = fin.run_kpis(inputs, plan.runs[("Traditional Purchasing", "Base")])
    _, ai = fin.run_kpis(inputs, plan.runs[("AI-Informed Purchasing", "Base")])
    s = fin.savings(base, ai)
    assert math.isclose(s.purchase + s.holding + s.obsolescence + s.shortage, s.total, abs_tol=1e-6)
    zero = fin.savings(base, base)
    assert zero.total == 0 and zero.net == 0 and zero.working_capital_released == 0


def test_working_capital_is_not_part_of_savings(inputs, plan):
    _, base = fin.run_kpis(inputs, plan.runs[("Traditional Purchasing", "Base")])
    _, ai = fin.run_kpis(inputs, plan.runs[("AI-Informed Purchasing", "Base")])
    s = fin.savings(base, ai)
    assert math.isclose(s.working_capital_released, base.average_value - ai.average_value)
    assert math.isclose(s.total, base.total - ai.total)


def test_cumulative_savings_is_a_running_sum():
    assert fin.cumulative([1.0, -2.0, 4.0]) == [1.0, -1.0, 3.0]
    assert fin.cumulative([]) == []


def test_monthly_totals_add_up_to_total_cost(inputs, plan):
    run = plan.runs[("Lowest Unit Price", "Upside")]
    assert math.isclose(sum(fin.monthly_totals(inputs, run)), run.cost["total"], rel_tol=1e-9)


def test_decomposition_effects_add_up_exactly(inputs, plan):
    parts = fin.decompose_card(inputs, plan, {"Base": 1.0, "Downside": 0.85}, 0.7, 1.0)
    for d in parts.values():
        assert math.isclose(
            d.quantity_policy_effect + d.allocation_effect, d.total_saving, abs_tol=1e-6
        )


def test_decomposition_corners_match_the_plan(inputs, plan):
    parts = fin.decompose_card(inputs, plan, {"Base": 1.0}, 0.7, 1.0)["Base"]
    assert math.isclose(
        parts.trad_fixed, plan.runs[("Traditional Purchasing", "Base")].cost["total"], rel_tol=1e-9
    )
    assert math.isclose(
        parts.ai_searched, plan.runs[("AI-Informed Purchasing", "Base")].cost["total"], rel_tol=1e-9
    )
    assert parts.trad_searched <= parts.trad_fixed + 1e-6


def test_revalue_at_paid_price_keeps_purchase_and_shortage(inputs, plan):
    run = plan.runs[("Traditional Purchasing", "Base")]
    out = fin.revalue_at_paid_price(inputs, run)
    assert out["purchase"] == run.cost["purchase"] and out["shortage"] == run.cost["shortage"]
    ordered = sum(run.orders[0]) + sum(run.orders[1])
    factor = run.cost["purchase"] / ordered / inputs.params.unit_value
    assert math.isclose(out["holding"], run.cost["holding"] * factor)


def test_storage_what_if_scales_with_rate_and_zero_is_free(inputs, plan):
    run = plan.runs[("Traditional Purchasing", "Base")]
    assert fin.storage_cost(inputs, run, 0.0) == 0.0
    assert math.isclose(
        fin.storage_cost(inputs, run, 0.04), 2 * fin.storage_cost(inputs, run, 0.02)
    )


def test_sweep_at_multiplier_one_equals_the_plan(inputs, plan):
    costs = fin.sweep_costs(inputs, plan, 1.0, 1.0)
    for strategy, value in costs.items():
        assert math.isclose(value, plan.runs[(strategy, "Base")].cost["total"], rel_tol=1e-9)


def test_yearly_purchase_uses_each_years_tier(inputs):
    shares = expand_year_shares([0.7, 0.7])
    run = run_policy(inputs, traditional_policy(1.0), shares)
    tiers = (list(TIERS_A), list(TIERS_B))
    years = fin.yearly_kpis(run.orders, run.months, tiers, inputs.params.unit_value)
    expected = sum(
        sum(series[:12]) * tier_price(sum(series[:12]), t)
        for series, t in zip(run.orders, tiers, strict=True)
    )
    assert math.isclose(years[0].purchase, expected, rel_tol=1e-9)


# ---- model definition ----------------------------------------------------------------------------


def test_phase6_measures_exist_in_the_summary_dimension_and_rules():
    from co_pa.model_defs import load_model

    model = load_model()
    summary = model.dimensions["CO_Summary_Measure"].leaves
    rules = model.cubes["CO_Scenario_Summary"].rules
    for measure in (
        "Purchase Savings",
        "Cumulative Savings vs Baseline",
        "Cumulative Savings Percent",
        "Opening Inventory Value",
        "Ending Inventory Value",
        "Average Inventory Value",
        "Total Cost Net of Inventory Build",
        "Net Savings vs Baseline",
        "Working Capital Released",
        "Cost per Card Fulfilled",
    ):
        assert measure in summary
        assert f"['{measure}']" in rules


def test_no_storage_cost_measure_in_the_model():
    from co_pa.model_defs import load_model

    model = load_model()
    for dim in model.dimensions.values():
        assert not [e for e in dim.elements if "storage" in e.lower()], dim.name


def test_architecture_documents_phase6_definitions():
    doc = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "## 11." in doc
    for phrase in ("Working capital released", "terminal", "forecasting benefit"):
        assert phrase.lower() in doc.lower(), phrase
