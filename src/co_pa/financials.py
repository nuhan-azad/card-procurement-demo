"""Phase 6 financial analysis. Pure functions, no server access.

A second implementation of what the CO_Scenario_Summary rules compute, built on the independent
reference simulator (`reference.simulate_card`). The definitions are in docs/architecture.md
section 11:

  - Cost categories: purchase, holding (capital cost), obsolescence, shortage. No storage cost in
    the model (decision 8); `storage_cost` is a what-if only.
  - Stock is valued at the card's Reference Unit Value for every strategy (one common basis).
  - Inventory build = closing value - opening value. Cost net of inventory build = total relevant
    cost - inventory build.
  - Working capital released = baseline average inventory value - the strategy's. It is reported on
    its own and is never added to savings.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from .planner import (
    MONTHS_PER_YEAR,
    CardInputs,
    CardPlan,
    Run,
    expand_year_shares,
    optimise_year_shares,
    run_policy,
    strategy_policies,
    traditional_policy,
)
from .reference import MonthResult, tier_price

BASELINE = "Traditional Purchasing"
Tiers = tuple[list[tuple[float, float]], list[tuple[float, float]]]


@dataclass(frozen=True)
class PeriodKpis:
    """Cost and inventory value of one card (or a sum of cards) over one period."""

    purchase: float
    holding: float
    obsolescence: float
    shortage: float
    opening_value: float
    closing_value: float
    average_value: float
    fulfilled: float

    @property
    def total(self) -> float:
        return self.purchase + self.holding + self.obsolescence + self.shortage

    @property
    def inventory_build(self) -> float:
        return self.closing_value - self.opening_value

    @property
    def net_cost(self) -> float:
        return self.total - self.inventory_build

    def __add__(self, other: PeriodKpis) -> PeriodKpis:
        return PeriodKpis(
            self.purchase + other.purchase,
            self.holding + other.holding,
            self.obsolescence + other.obsolescence,
            self.shortage + other.shortage,
            self.opening_value + other.opening_value,
            self.closing_value + other.closing_value,
            self.average_value + other.average_value,
            self.fulfilled + other.fulfilled,
        )


ZERO = PeriodKpis(0, 0, 0, 0, 0, 0, 0, 0)


def period_kpis(
    orders: tuple[Sequence[float], Sequence[float]],
    months: Sequence[MonthResult],
    tiers: Tiers,
    unit_value: float,
) -> PeriodKpis:
    """KPIs for the months given. Orders and months must cover the same whole contract year(s)."""
    purchase = 0.0
    for series, supplier_tiers in zip(orders, tiers, strict=True):
        for start in range(0, len(series), MONTHS_PER_YEAR):
            volume = sum(series[start : start + MONTHS_PER_YEAR])
            if volume > 0:
                purchase += volume * tier_price(volume, supplier_tiers)
    return PeriodKpis(
        purchase=purchase,
        holding=sum(m.holding_cost for m in months),
        obsolescence=sum(m.obsolescence_cost for m in months),
        shortage=sum(m.shortage_cost for m in months),
        opening_value=months[0].beginning_inventory * unit_value,
        closing_value=months[-1].ending_inventory * unit_value,
        average_value=sum(m.inventory_month_total for m in months) / len(months) * unit_value,
        fulfilled=sum(m.demand_fulfilled for m in months),
    )


def yearly_kpis(
    orders: tuple[Sequence[float], Sequence[float]],
    months: Sequence[MonthResult],
    tiers: Tiers,
    unit_value: float,
) -> list[PeriodKpis]:
    """One entry per calendar contract year of the horizon."""
    out = []
    for start in range(0, len(months), MONTHS_PER_YEAR):
        end = start + MONTHS_PER_YEAR
        year_orders = (orders[0][start:end], orders[1][start:end])
        out.append(period_kpis(year_orders, months[start:end], tiers, unit_value))
    return out


def run_kpis(inputs: CardInputs, run: Run) -> tuple[list[PeriodKpis], PeriodKpis]:
    """(per year, all periods) for a planner run. The whole-horizon purchase cost is the sum of
    the yearly costs because the tier is set per contract year."""
    tiers = (list(inputs.suppliers[0].tiers), list(inputs.suppliers[1].tiers))
    value = inputs.params.unit_value
    years = yearly_kpis(run.orders, run.months, tiers, value)
    whole = replace(
        sum(years, ZERO),
        opening_value=years[0].opening_value,
        closing_value=years[-1].closing_value,
        average_value=sum(m.inventory_month_total for m in run.months) / len(run.months) * value,
    )
    return years, whole


def monthly_totals(inputs: CardInputs, run: Run) -> list[float]:
    """Total relevant cost per month. Purchase cost uses the tier price of the contract year, as
    the CO_Procurement_Orders rules do (all-units price on the annual volume)."""
    out = [m.holding_cost + m.obsolescence_cost + m.shortage_cost for m in run.months]
    for supplier, series in zip(inputs.suppliers, run.orders, strict=True):
        for start in range(0, len(series), MONTHS_PER_YEAR):
            year = series[start : start + MONTHS_PER_YEAR]
            volume = sum(year)
            price = tier_price(volume, list(supplier.tiers)) if volume > 0 else 0.0
            for i, quantity in enumerate(year):
                out[start + i] += quantity * price
    return out


@dataclass(frozen=True)
class Savings:
    """Baseline minus strategy. Positive means the strategy is cheaper or holds less capital."""

    purchase: float
    holding: float
    obsolescence: float
    shortage: float
    total: float
    net: float
    working_capital_released: float
    baseline_total: float
    baseline_net: float

    @property
    def percent(self) -> float:
        return self.total / self.baseline_total if self.baseline_total else 0.0


def savings(baseline: PeriodKpis, other: PeriodKpis) -> Savings:
    return Savings(
        purchase=baseline.purchase - other.purchase,
        holding=baseline.holding - other.holding,
        obsolescence=baseline.obsolescence - other.obsolescence,
        shortage=baseline.shortage - other.shortage,
        total=baseline.total - other.total,
        net=baseline.net_cost - other.net_cost,
        working_capital_released=baseline.average_value - other.average_value,
        baseline_total=baseline.total,
        baseline_net=baseline.net_cost,
    )


def cumulative(values: Sequence[float]) -> list[float]:
    out, running = [], 0.0
    for v in values:
        running += v
        out.append(running)
    return out


# ---- forecasting benefit versus allocation benefit -----------------------------------------------


@dataclass(frozen=True)
class Decomposition:
    """2 x 2 design: quantity policy (traditional or AI) by allocation (fixed split or searched).

    Shapley split: each effect is the average of its two paths, so the two effects add up to the
    whole saving exactly and no interaction term is left over.
    """

    trad_fixed: float
    trad_searched: float
    ai_fixed: float
    ai_searched: float

    @property
    def total_saving(self) -> float:
        return self.trad_fixed - self.ai_searched

    @property
    def quantity_policy_effect(self) -> float:
        return 0.5 * ((self.trad_fixed - self.ai_fixed) + (self.trad_searched - self.ai_searched))

    @property
    def allocation_effect(self) -> float:
        return 0.5 * ((self.trad_fixed - self.trad_searched) + (self.ai_fixed - self.ai_searched))

    def __add__(self, other: Decomposition) -> Decomposition:
        return Decomposition(
            self.trad_fixed + other.trad_fixed,
            self.trad_searched + other.trad_searched,
            self.ai_fixed + other.ai_fixed,
            self.ai_searched + other.ai_searched,
        )


def decompose_card(
    inputs: CardInputs,
    plan: CardPlan,
    multipliers: dict[str, float],
    traditional_share: float,
    buffer_months: float,
) -> dict[str, Decomposition]:
    """Total relevant cost of the four cells for one card, per demand scenario.

    "Quantity policy" is everything that differs between the two order rules: the demand basis
    (trailing average or Approved Forecast) and the safety stock (fixed buffer or sized from the
    forecast error). The AI policy never sees the scenario multiplier. The searched shares are the
    ones found on Base and are reused unchanged in every scenario.
    """
    years = len(inputs.forecast) // MONTHS_PER_YEAR
    trad = traditional_policy(buffer_months)
    ai = strategy_policies(inputs, buffer_months)["AI-Informed Purchasing"]
    fixed = expand_year_shares([traditional_share] * years)
    trad_year_shares, _ = optimise_year_shares(inputs, trad, plan.year_shares["Lowest Unit Price"])
    searched_trad = expand_year_shares(trad_year_shares)
    searched_ai = expand_year_shares(plan.year_shares["AI-Informed Purchasing"])
    out = {}
    for scenario, m in multipliers.items():
        out[scenario] = Decomposition(
            trad_fixed=run_policy(inputs, trad, fixed, m).cost["total"],
            trad_searched=run_policy(inputs, trad, searched_trad, m).cost["total"],
            ai_fixed=run_policy(inputs, ai, fixed, m).cost["total"],
            ai_searched=run_policy(inputs, ai, searched_ai, m).cost["total"],
        )
    return out


# ---- what-if helpers -----------------------------------------------------------------------------


def revalue_at_paid_price(inputs: CardInputs, run: Run) -> dict[str, float]:
    """Cost with stock valued at the average price actually paid instead of Reference Unit Value.

    The plan is held fixed. Holding and obsolescence scale with the value of a unit of stock;
    purchase and shortage cost do not.
    """
    ordered = sum(run.orders[0]) + sum(run.orders[1])
    factor = run.cost["purchase"] / ordered / inputs.params.unit_value if ordered else 1.0
    holding = run.cost["holding"] * factor
    obsolescence = run.cost["obsolescence"] * factor
    return {
        "purchase": run.cost["purchase"],
        "holding": holding,
        "obsolescence": obsolescence,
        "shortage": run.cost["shortage"],
        "total": run.cost["purchase"] + holding + obsolescence + run.cost["shortage"],
        "value_factor": factor,
    }


def storage_cost(inputs: CardInputs, run: Run, annual_rate: float) -> float:
    """What-if only: physical storage as a share of stock value per year, on average stock."""
    return (
        sum(m.inventory_month_total for m in run.months)
        * inputs.params.unit_value
        * annual_rate
        / MONTHS_PER_YEAR
    )


def sweep_costs(
    inputs: CardInputs, plan: CardPlan, buffer_months: float, multiplier: float
) -> dict[str, float]:
    """Total relevant cost per strategy at one demand multiplier, with the plan's shares fixed."""
    out = {}
    for name, policy in strategy_policies(inputs, buffer_months).items():
        shares = expand_year_shares(plan.year_shares[name])
        out[name] = run_policy(inputs, policy, shares, multiplier).cost["total"]
    return out
