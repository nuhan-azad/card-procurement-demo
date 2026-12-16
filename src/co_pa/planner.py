"""Phase 5 procurement planner. Pure functions, no server access.

The planner writes DECISIONS (order quantities and supplier shares), never forecasts. Demand comes
from the Approved Forecast (native Planning Analytics output) and the cubes compute every cost and
balance. This module only chooses what to order and how to split it between the two suppliers.

Policy (all strategies): periodic-review order-up-to with inventory-position feedback.
  At the start of month t, inventory position IP = beginning inventory - backorder + receipts
  already due (pipeline and scheduled). Order Q = max(0, S - IP), where S is the demand expected
  from month t to the month the order can arrive, plus a strategy-specific cover. Backorders are
  part of IP, so a strategy catches up after a demand surprise: Upside and Downside are realised by
  the same policy rather than a frozen Base schedule (decision D4).

  Traditional Purchasing   demand = trailing 12-month average of realised demand, cover = buffer
                           months of it, fixed 70/30 split.
  Lowest Unit Price        same quantity rule; each contract year picks the share that gives the
                           lowest weighted unit price among shares that respect bounds and MOQ.
  AI-Informed Purchasing   demand = Approved Forecast (it does not know the scenario), cover =
                           z x sigma x sqrt(periods) with sigma from the backtest error, shares
                           chosen per contract year by enumerating the grid and keeping the lowest
                           total relevant cost.

Constraints applied identically to every strategy (decision D5):
  - supplier MOQ: a month with an order raises the total just enough that both legs reach their MOQ
  - supplier capacity: the total is capped so no leg exceeds capacity
  - share bounds: every share used lies in [Min Share, Max Share] for both suppliers
  - lead time: an order arrives lead months later; no order is placed that could not arrive in the
    horizon
  - terminal inventory: the last order targets the same ending cover (one month of the final
    Approved Forecast month) for every strategy, so none looks cheaper by running stock down
  - annual all-units tier price per supplier and card (reference.tier_price)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import NormalDist, median

from .reference import CardParams, MonthResult, simulate_card, tier_price

SHARE_GRID = tuple(round(0.10 + 0.05 * i, 2) for i in range(17))  # 0.10 .. 0.90
TERMINAL_COVER_MONTHS = 1.0
MONTHS_PER_YEAR = 12


@dataclass(frozen=True)
class SupplierCard:
    name: str
    lead: int
    capacity: float
    moq: float
    min_share: float
    max_share: float
    tiers: tuple[tuple[float, float], ...]  # (threshold, unit cost)


@dataclass(frozen=True)
class CardInputs:
    card: str
    forecast: tuple[float, ...]  # Approved Forecast, Base, one value per horizon month
    history_tail: tuple[float, ...]  # last supplied history months, oldest first (at least 12)
    params: CardParams
    service_target: float
    sigma_monthly: float  # forecast error scale from the pooled backtest RMSE
    suppliers: tuple[SupplierCard, SupplierCard]  # primary (Supplier A) first
    scheduled: tuple[tuple[float, ...], tuple[float, ...]]  # per supplier, per horizon month


@dataclass(frozen=True)
class Policy:
    name: str
    demand_basis: str  # "trailing12" or "forecast"
    buffer_months: float = 0.0
    z: float = 0.0


@dataclass
class Run:
    orders: tuple[list[float], list[float]]
    receipts: list[float]
    months: list[MonthResult]
    realized: list[float]
    share_a: list[float]
    cost: dict[str, float] = field(default_factory=dict)


def horizon_length(inputs: CardInputs) -> int:
    n = len(inputs.forecast)
    if n % MONTHS_PER_YEAR:
        raise ValueError("The horizon must be whole calendar years starting in January.")
    return n


def critical_ratio_z(params: CardParams) -> float:
    """z for the cost-balanced service level: shortage penalty against monthly holding and
    obsolescence."""
    holding = params.unit_value * (params.capital_rate_annual / 12 + params.obsolescence_rate)
    ratio = params.shortage_penalty / (params.shortage_penalty + holding)
    return NormalDist().inv_cdf(min(ratio, 0.999))


def ai_policy(inputs: CardInputs) -> Policy:
    z_target = NormalDist().inv_cdf(inputs.service_target)
    return Policy(
        "AI-Informed Purchasing", "forecast", z=max(z_target, critical_ratio_z(inputs.params))
    )


def traditional_policy(buffer_months: float, name: str = "Traditional Purchasing") -> Policy:
    return Policy(name, "trailing12", buffer_months=buffer_months)


def last_order_index(inputs: CardInputs) -> int:
    """Zero-based last month in which an order can still arrive inside the horizon."""
    return horizon_length(inputs) - 1 - max(s.lead for s in inputs.suppliers)


def _legs(inputs: CardInputs, share_a: float, total: float) -> tuple[float, float]:
    """Split a total order, lifting it for MOQ and capping it for capacity. Shares are preserved."""
    a, b = inputs.suppliers
    shares = (share_a, 1.0 - share_a)
    if total > 0:
        total = max(total, a.moq / shares[0], b.moq / shares[1])
    total = min(total, a.capacity / shares[0], b.capacity / shares[1])
    return shares[0] * total, shares[1] * total


def share_feasible(inputs: CardInputs, share_a: float) -> bool:
    """A share is usable when bounds hold and some order size meets both MOQs without breaching
    capacity."""
    a, b = inputs.suppliers
    shares = (share_a, 1.0 - share_a)
    if not (a.min_share - 1e-9 <= shares[0] <= a.max_share + 1e-9):
        return False
    if not (b.min_share - 1e-9 <= shares[1] <= b.max_share + 1e-9):
        return False
    lowest = max(a.moq / shares[0], b.moq / shares[1])
    highest = min(a.capacity / shares[0], b.capacity / shares[1])
    return lowest <= highest


def feasible_grid(inputs: CardInputs) -> list[float]:
    return [s for s in SHARE_GRID if share_feasible(inputs, s)]


def run_policy(
    inputs: CardInputs, policy: Policy, share_a: Sequence[float], multiplier: float = 1.0
) -> Run:
    """Simulate the horizon month by month, deciding each order from the position at that time."""
    horizon = horizon_length(inputs)
    if len(share_a) != horizon:
        raise ValueError("share_a needs one value per horizon month")
    sup_a, sup_b = inputs.suppliers
    realized = [d * multiplier for d in inputs.forecast]
    arrivals = [inputs.scheduled[0][t] + inputs.scheduled[1][t] for t in range(horizon)]
    orders: tuple[list[float], list[float]] = ([0.0] * horizon, [0.0] * horizon)
    last_order = last_order_index(inputs)
    terminal_target = TERMINAL_COVER_MONTHS * inputs.forecast[-1]
    params = inputs.params
    stock, backorder = params.initial_inventory, 0.0
    seen = list(inputs.history_tail)  # realised demand known so far, oldest first

    for t in range(horizon):
        if t <= last_order:
            a = share_a[t]
            lead_cover = math.ceil(a * sup_a.lead + (1 - a) * sup_b.lead - 1e-9)
            end = horizon - 1 if t == last_order else t + lead_cover
            if policy.demand_basis == "trailing12":
                level = sum(seen[-12:]) / 12
                expected = level * (end - t + 1)
                cover = policy.buffer_months * level
            else:
                expected = sum(inputs.forecast[t : end + 1])
                cover = policy.z * inputs.sigma_monthly * math.sqrt(end - t + 1)
            if t == last_order:
                cover = terminal_target
            position = stock - backorder + sum(arrivals[t:])
            need = expected + cover - position
            if need > 0:
                qa, qb = _legs(inputs, a, need)
                orders[0][t], orders[1][t] = qa, qb
                arrivals[t + sup_a.lead] += qa
                arrivals[t + sup_b.lead] += qb
        # month t, same equations as reference.simulate_card
        available = stock + arrivals[t]
        requirement = realized[t] + backorder
        fulfilled = min(available, requirement)
        obsolete = params.obsolescence_rate * (available - fulfilled)
        stock = available - fulfilled - obsolete
        backorder = requirement - fulfilled
        seen.append(realized[t])

    receipts = arrivals[:horizon]
    months = simulate_card(realized, receipts, params)
    run = Run(orders, receipts, months, realized, list(share_a))
    run.cost = cost_breakdown(inputs, run)
    return run


def annual_volumes(orders: Sequence[float]) -> list[float]:
    return [sum(orders[i : i + MONTHS_PER_YEAR]) for i in range(0, len(orders), MONTHS_PER_YEAR)]


def cost_breakdown(inputs: CardInputs, run: Run) -> dict[str, float]:
    purchase = 0.0
    for supplier, series in zip(inputs.suppliers, run.orders, strict=True):
        for volume in annual_volumes(series):
            if volume > 0:
                purchase += volume * tier_price(volume, list(supplier.tiers))
    holding = sum(m.holding_cost for m in run.months)
    obsolescence = sum(m.obsolescence_cost for m in run.months)
    shortage = sum(m.shortage_cost for m in run.months)
    return {
        "purchase": purchase,
        "holding": holding,
        "obsolescence": obsolescence,
        "shortage": shortage,
        "total": purchase + holding + obsolescence + shortage,
    }


def expand_year_shares(year_shares: Sequence[float]) -> list[float]:
    return [s for s in year_shares for _ in range(MONTHS_PER_YEAR)]


def lowest_price_year_shares(
    inputs: CardInputs, volumes: Sequence[float], typical_order: Sequence[float], default: float
) -> list[float]:
    """Per contract year, the primary-supplier share with the lowest weighted unit price.

    A share is allowed when both shares are inside their bounds and both legs of a typical monthly
    order
    reach MOQ. Ties and years without an order keep the default share.
    """
    a, b = inputs.suppliers
    chosen: list[float] = []
    for volume, typical in zip(volumes, typical_order, strict=True):
        best_share, best_cost = default, math.inf
        for share in SHARE_GRID:
            if not share_feasible(inputs, share):
                continue
            if typical > 0 and (share * typical < a.moq or (1 - share) * typical < b.moq):
                continue
            va, vb = share * volume, (1 - share) * volume
            cost = va * tier_price(va, list(a.tiers)) + vb * tier_price(vb, list(b.tiers))
            tie = math.isclose(cost, best_cost, rel_tol=1e-12) and abs(share - default) < abs(
                best_share - default
            )
            if cost < best_cost - 1e-9 or tie:
                best_share, best_cost = share, cost
        chosen.append(best_share)
    return chosen


def optimise_year_shares(
    inputs: CardInputs, policy: Policy, start: Sequence[float], sweeps: int = 2
) -> tuple[list[float], Run]:
    """Coordinate descent over contract years: enumerate the share grid, keep the lowest total cost
    (Base)."""
    best = list(start)
    best_run = run_policy(inputs, policy, expand_year_shares(best))
    allowed = feasible_grid(inputs)
    for _ in range(sweeps):
        improved = False
        for year in range(len(best)):
            for share in allowed:
                if share == best[year]:
                    continue
                trial = best[:]
                trial[year] = share
                run = run_policy(inputs, policy, expand_year_shares(trial))
                if run.cost["total"] < best_run.cost["total"] - 1e-6:
                    best, best_run, improved = trial, run, True
        if not improved:
            break
    return best, best_run


def typical_monthly_order(run: Run) -> list[float]:
    """Median positive monthly total order per contract year (0 when the year has no order)."""
    totals = [x + y for x, y in zip(run.orders[0], run.orders[1], strict=True)]
    out = []
    for i in range(0, len(totals), MONTHS_PER_YEAR):
        positive = [q for q in totals[i : i + MONTHS_PER_YEAR] if q > 0]
        out.append(median(positive) if positive else 0.0)
    return out


def strategy_policies(inputs: CardInputs, buffer_months: float) -> dict[str, Policy]:
    return {
        "Traditional Purchasing": traditional_policy(buffer_months),
        "Lowest Unit Price": traditional_policy(buffer_months, "Lowest Unit Price"),
        "AI-Informed Purchasing": ai_policy(inputs),
    }


@dataclass
class CardPlan:
    card: str
    year_shares: dict[str, list[float]]  # strategy -> primary share per contract year
    runs: dict[tuple[str, str], Run]  # (strategy, demand scenario) -> run


def plan_card(
    inputs: CardInputs,
    multipliers: dict[str, float],
    traditional_share: float,
    buffer_months: float,
) -> CardPlan:
    """Plan one card for the three strategies and every demand scenario."""
    years = horizon_length(inputs) // MONTHS_PER_YEAR
    policies = strategy_policies(inputs, buffer_months)
    lowest, ai = policies["Lowest Unit Price"], policies["AI-Informed Purchasing"]

    year_shares: dict[str, list[float]] = {"Traditional Purchasing": [traditional_share] * years}

    # Lowest unit price: the volumes come from a first pass at the Traditional split, then one
    # refinement.
    shares = [traditional_share] * years
    for _ in range(2):
        base = run_policy(inputs, lowest, expand_year_shares(shares))
        totals = [x + y for x, y in zip(base.orders[0], base.orders[1], strict=True)]
        shares = lowest_price_year_shares(
            inputs, annual_volumes(totals), typical_monthly_order(base), traditional_share
        )
    year_shares["Lowest Unit Price"] = shares

    ai_shares, _ = optimise_year_shares(inputs, ai, year_shares["Lowest Unit Price"])
    year_shares["AI-Informed Purchasing"] = ai_shares

    runs: dict[tuple[str, str], Run] = {}
    for strategy, policy in policies.items():
        for scenario, multiplier in multipliers.items():
            runs[(strategy, scenario)] = run_policy(
                inputs, policy, expand_year_shares(year_shares[strategy]), multiplier
            )
    return CardPlan(inputs.card, year_shares, runs)
