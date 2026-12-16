"""Independent Python reference for the inventory and cost equations in docs/architecture.md.

Written from the documented formulas, not from the rule text, so agreement with the cubes is a real
check. Pure functions, no TM1py. The same code will back the Phase 5 simulator checks.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CardParams:
    initial_inventory: float
    unit_value: float
    capital_rate_annual: float
    obsolescence_rate: float
    shortage_penalty: float


@dataclass(frozen=True)
class MonthResult:
    realized_demand: float
    receipts: float
    beginning_inventory: float
    demand_fulfilled: float
    obsolescence_quantity: float
    ending_inventory: float
    beginning_backorder: float
    ending_backorder: float
    inventory_month_total: float
    holding_cost: float
    obsolescence_cost: float
    shortage_cost: float


def tier_price(volume: float, tiers: list[tuple[float, float]]) -> float:
    """All-units price. `tiers` are (threshold, unit cost); a threshold of 0 means no such tier.

    The highest tier whose threshold is <= the annual volume sets the price of every unit. Below the
    lowest threshold the first tier price applies. A volume equal to a threshold reaches that tier.
    """
    present = sorted((t, c) for t, c in tiers if t > 0)
    if not present:
        raise ValueError("No pricing tiers")
    price = present[0][1]
    for threshold, cost in present:
        if volume >= threshold:
            price = cost
    return price


def receipts_by_month(
    orders: list[float], lead_time: int, scheduled: list[float], months: int
) -> list[float]:
    """Order placed in month t - lead arrives in month t; scheduled receipts are added as given."""
    out = []
    for t in range(months):
        arrived = orders[t - lead_time] if t - lead_time >= 0 else 0.0
        out.append(arrived + (scheduled[t] if t < len(scheduled) else 0.0))
    return out


def simulate_card(demand: list[float], receipts: list[float], p: CardParams) -> list[MonthResult]:
    results: list[MonthResult] = []
    stock, backorder = p.initial_inventory, 0.0
    for t, d in enumerate(demand):
        r = receipts[t]
        available = stock + r
        requirement = d + backorder
        fulfilled = min(available, requirement)
        obsolete = p.obsolescence_rate * (available - fulfilled)
        ending = available - fulfilled - obsolete
        ending_bo = requirement - fulfilled
        month_total = (stock + ending) / 2
        results.append(
            MonthResult(
                realized_demand=d,
                receipts=r,
                beginning_inventory=stock,
                demand_fulfilled=fulfilled,
                obsolescence_quantity=obsolete,
                ending_inventory=ending,
                beginning_backorder=backorder,
                ending_backorder=ending_bo,
                inventory_month_total=month_total,
                holding_cost=month_total * p.unit_value * p.capital_rate_annual / 12,
                obsolescence_cost=obsolete * p.unit_value,
                shortage_cost=ending_bo * p.shortage_penalty,
            )
        )
        stock, backorder = ending, ending_bo
    return results


def balance_gap(month: MonthResult) -> float:
    """Beginning + receipts - fulfilled - obsolescence - ending. Must be 0 up to rounding."""
    return (
        month.beginning_inventory
        + month.receipts
        - month.demand_fulfilled
        - month.obsolescence_quantity
        - month.ending_inventory
    )


def purchase_cost(
    orders: list[float], annual_volume: float, tiers: list[tuple[float, float]]
) -> float:
    return sum(orders) * tier_price(annual_volume, tiers)
