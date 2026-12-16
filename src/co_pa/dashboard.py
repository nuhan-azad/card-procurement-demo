"""Phase 7 dashboard definitions: seven PAW book pages, their MDX views and KPI definitions.

Pure data, no I/O. Every view is read-only MDX over a cube this project owns and is named
`CO_Dash_<page>_<name>`. Wording rules from the Phase 6 report are kept in `Page.notes`:
cost saving is the headline, working capital released sits beside it and never inside it, Base is
shown next to Downside, and the benchmark is a yardstick, not a native forecast.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .forecast_views import ViewDef
from .model_defs import ModelDef

VIEW_PREFIX = "CO_Dash_"
FIRST_PLAN_YEAR = 2025

SUMMARY = "CO_Scenario_Summary"
DEMAND = "CO_Card_Demand"
VALIDATION = "CO_Forecast_Validation"
ORDERS = "CO_Procurement_Orders"
ALLOCATION = "CO_Supplier_Allocation"
INVENTORY = "CO_Inventory_Planning"

AI = "AI-Informed Purchasing"
TRADITIONAL = "Traditional Purchasing"
ALL_CARDS = "All Cards"
ALL_PERIODS = "All Periods"
SCENARIOS = ["Base", "Upside", "Downside"]
FORECAST_VERSIONS = [
    "Approved Forecast",
    "Univariate Forecast",
    "Multivariate Forecast",
    "Univariate Outlier Adjusted",
]
BENCHMARK = "Seasonal Naive Benchmark"
BACKTESTS = [BENCHMARK, "Backtest Univariate", "Backtest Multivariate"]

_MEMBER = re.compile(r"\[(CO_\w+)\]\.\[\1\]\.\[([^\]]+)\]")


@dataclass(frozen=True)
class Kpi:
    name: str
    page: int
    cube: str
    coords: dict[str, str]  # dimension -> member, one per cube dimension
    definition: str
    caveat: str = ""
    phase6_field: str | None = None  # field in results/phase6/key_numbers.json, if cross-checked


@dataclass(frozen=True)
class Page:
    number: int
    key: str
    title: str
    question: str
    views: list[ViewDef]
    kpis: list[Kpi] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _ref(dim: str, member: str) -> str:
    return f"[{dim}].[{dim}].[{member}]"


def _set(dim: str, members: list[str]) -> str:
    return "{" + ", ".join(_ref(dim, m) for m in members) + "}"


def _pairs(dims: tuple[str, str], pairs: list[tuple[str, str]]) -> str:
    inner = ", ".join(f"({_ref(dims[0], a)}, {_ref(dims[1], b)})" for a, b in pairs)
    return "{" + inner + "}"


def _view(cube: str, page: int, name: str, cols: str, rows: str, where: list[str], why: str):
    mdx = f"SELECT {cols} ON 0, {rows} ON 1 FROM [{cube}]"  # noqa: S608 - MDX, not SQL
    if where:
        mdx += f" WHERE ({', '.join(where)})"

    return ViewDef(cube, f"{VIEW_PREFIX}{page:02d}_{name}", mdx, why)


def strategy_allocations(model: ModelDef) -> list[tuple[str, str]]:
    """(strategy, allocation scenario) pairs; each strategy owns one allocation scenario."""
    dim = model.dimensions["CO_Procurement_Strategy"]
    return [(s, str(dim.attribute_values[s]["Allocation Scenario"])) for s in dim.leaves]


def _cards(model: ModelDef) -> list[str]:
    return list(model.dimensions["CO_Card_Type"].leaves)


def _years(model: ModelDef, first: int, last: int) -> list[str]:
    have = set(model.dimensions["CO_Time"].consolidations)
    return [y for y in (f"Y{n}" for n in range(first, last + 1)) if y in have]


def _horizon(model: ModelDef) -> list[str]:
    return [m for m in model.dimensions["CO_Time"].leaves if m >= f"{FIRST_PLAN_YEAR}-01"]


def _summary_where(strategy: str | None, scenario: str | None, card: str | None, time: str | None):
    parts = {
        "CO_Procurement_Strategy": strategy,
        "CO_Demand_Scenario": scenario,
        "CO_Card_Type": card,
        "CO_Time": time,
    }
    return [_ref(d, m) for d, m in parts.items() if m]


def _sm(measures: list[str]) -> str:
    return _set("CO_Summary_Measure", measures)


def _kpi_coords(strategy: str, scenario: str, card: str, time: str, measure: str):
    return {
        "CO_Procurement_Strategy": strategy,
        "CO_Demand_Scenario": scenario,
        "CO_Card_Type": card,
        "CO_Time": time,
        "CO_Summary_Measure": measure,
    }


def _page1(model: ModelDef) -> Page:
    p = 1
    strategy = _ref("CO_Procurement_Strategy", AI)
    where = _summary_where(None, None, ALL_CARDS, ALL_PERIODS) + [strategy]
    scenarios = _set("CO_Demand_Scenario", SCENARIOS)
    views = [
        _view(
            SUMMARY,
            p,
            "Headline_Saving",
            _sm(
                [
                    "Baseline Total Relevant Cost",
                    "Total Relevant Cost",
                    "Savings vs Baseline",
                    "Savings Percent vs Baseline",
                ]
            ),
            scenarios,
            where,
            "Cost saving of AI-Informed against Traditional for all three scenarios side by side.",
        ),
        _view(
            SUMMARY,
            p,
            "Working_Capital",
            _sm(["Working Capital Released", "Closing Working Capital Released"]),
            scenarios,
            where,
            "Working capital released, shown beside the saving and never added into it.",
        ),
    ]
    kpis: list[Kpi] = []
    for sc in SCENARIOS:
        c = _kpi_coords(AI, sc, ALL_CARDS, ALL_PERIODS, "Savings vs Baseline")
        kpis.append(
            Kpi(
                f"Cost saving, {sc}",
                p,
                SUMMARY,
                c,
                "Traditional total relevant cost minus AI-Informed total relevant cost, 2025-2032.",
                "Headline figure. Base is a best case; always show it beside Downside.",
                "savings_total",
            )
        )
        c = _kpi_coords(AI, sc, ALL_CARDS, ALL_PERIODS, "Savings Percent vs Baseline")
        kpis.append(
            Kpi(
                f"Cost saving percent, {sc}",
                p,
                SUMMARY,
                c,
                "Cost saving divided by the Traditional total relevant cost.",
                "Downside is negative: the strategy costs more than Traditional there.",
                "savings_percent",
            )
        )
        c = _kpi_coords(AI, sc, ALL_CARDS, ALL_PERIODS, "Working Capital Released")
        kpis.append(
            Kpi(
                f"Working capital released, {sc}",
                p,
                SUMMARY,
                c,
                "Reduction in closing inventory value against Traditional.",
                "Shown next to the saving, never inside it. Negative means more cash tied up.",
                "working_capital_released",
            )
        )
    notes = [
        "Headline is the cost saving. Working capital released is a separate tile beside it.",
        "Show Base and Downside together; Base is a best case, Downside is a loss.",
        "Say that most of the Base saving (87%) comes from the supplier split, not the forecast.",
    ]
    return Page(
        p,
        "executive_summary",
        "Executive summary",
        "How much does AI-Informed purchasing save, and how sure are we?",
        views,
        kpis,
        notes,
    )


def _page2(model: ModelDef) -> Page:
    p = 2
    cards = _cards(model)
    years = _years(model, 2019, 2032)
    months = [m for m in _horizon(model) if m in ("2025-01", "2028-06", "2032-12")]
    measure = _ref("CO_Demand_Measure", "Demand Volume")
    all_versions = ["Historical Actual", *FORECAST_VERSIONS]
    views = [
        _view(
            DEMAND,
            p,
            "Annual_By_Version",
            _set("CO_Time", years),
            _set("CO_Version", all_versions),
            [_ref("CO_Card_Type", ALL_CARDS), measure],
            "Annual card demand: history and every native forecast version.",
        ),
        _view(
            DEMAND,
            p,
            "History_And_Approved_By_Card",
            _set("CO_Time", years),
            _set("CO_Card_Type", cards)
            + " * "
            + _set("CO_Version", ["Historical Actual", "Approved Forecast"]),
            [measure],
            "History and the approved native forecast per card, one continuous line each.",
        ),
        _view(
            DEMAND,
            p,
            "Provenance_Check",
            _set("CO_Time", months),
            _set("CO_Card_Type", cards[:4]),
            [_ref("CO_Version", "Approved Forecast"), _ref("CO_Demand_Measure", "Provenance Code")],
            "Provenance Code of the approved forecast (3 = native PA forecast) at leaf months.",
        ),
    ]
    kpis = [
        Kpi(
            "Approved forecast demand, 2025",
            p,
            DEMAND,
            {
                "CO_Version": "Approved Forecast",
                "CO_Card_Type": ALL_CARDS,
                "CO_Time": "Y2025",
                "CO_Demand_Measure": "Demand Volume",
            },
            "Cards demanded in 2025 in the approved native forecast.",
            "Native Planning Analytics forecast. Lower and upper bounds are not filled, so the "
            "uncertainty is unknown, not zero.",
        ),
        Kpi(
            "Historical demand, 2024",
            p,
            DEMAND,
            {
                "CO_Version": "Historical Actual",
                "CO_Card_Type": ALL_CARDS,
                "CO_Time": "Y2024",
                "CO_Demand_Measure": "Demand Volume",
            },
            "Cards demanded in 2024 (last historical year).",
        ),
    ]
    notes = [
        "Demand after 2024 comes only from native Planning Analytics forecasts.",
        "Do not show forecast bands: the bound measures are empty, so uncertainty is unknown.",
        "Multivariate runs well above history for 18g Metal and 18g Titanium; flag this.",
    ]
    return Page(
        p,
        "demand_forecast",
        "Demand forecast",
        "What demand do we plan for, and where does it come from?",
        views,
        kpis,
        notes,
    )


def _page3(model: ModelDef) -> Page:
    p = 3
    cards = _cards(model)[:4]
    metrics = ["MAE", "RMSE", "sMAPE", "MASE", "Bias", "Training Months", "Holdout Months"]
    views = [
        _view(
            VALIDATION,
            p,
            "Backtest_Metrics",
            _set("CO_Validation_Measure", metrics),
            _set("CO_Card_Type", cards) + " * " + _set("CO_Version", BACKTESTS),
            [],
            "Backtest accuracy per card for the benchmark and both native methods.",
        ),
        _view(
            VALIDATION,
            p,
            "MASE_By_Version",
            _set("CO_Version", BACKTESTS),
            _set("CO_Card_Type", cards),
            [_ref("CO_Validation_Measure", "MASE")],
            "MASE per card and method. Below 1 beats a naive last-season forecast.",
        ),
    ]
    notes = [
        f"'{BENCHMARK}' is a yardstick from Python, never a native forecast.",
        "No native method beats the benchmark over 36 holdout months, except Univariate on "
        "18g Titanium, which is modestly better.",
        "Only backtest versions and the benchmark hold metrics; do not add empty forecast rows.",
    ]
    return Page(
        p,
        "forecast_accuracy",
        "Forecast accuracy",
        "How good are the native forecasts against a simple yardstick?",
        views,
        [],
        notes,
    )


def _page4(model: ModelDef) -> Page:
    p = 4
    pairs = strategy_allocations(model)
    suppliers = list(model.dimensions["CO_Supplier"].leaves)
    cards = _cards(model)[:4]
    months = _horizon(model)
    decembers = [m for m in months if m.endswith("-12")]
    years = _years(model, FIRST_PLAN_YEAR, 2032)
    ai_alloc = dict(pairs)[AI]
    strategy_rows = (
        _pairs(("CO_Procurement_Strategy", "CO_Allocation_Scenario"), pairs)
        + " * "
        + _set("CO_Supplier", suppliers)
    )
    order_where = [_ref("CO_Demand_Scenario", "Base"), _ref("CO_Card_Type", ALL_CARDS)]
    views = [
        _view(
            ALLOCATION,
            p,
            "Share_By_Month",
            _set("CO_Time", months),
            strategy_rows,
            [_ref("CO_Card_Type", "18g Metal"), _ref("CO_Allocation_Measure", "Allocation Share")],
            "Share of orders to each supplier by month and strategy for 18g Metal.",
        ),
        _view(
            ORDERS,
            p,
            "Purchase_Cost_By_Year",
            _set("CO_Time", years),
            strategy_rows,
            [*order_where, _ref("CO_Order_Measure", "Purchase Cost")],
            "Purchase cost per supplier and year, Base demand, all cards.",
        ),
        _view(
            ORDERS,
            p,
            "Order_Quantity_By_Year",
            _set("CO_Time", years),
            strategy_rows,
            [*order_where, _ref("CO_Order_Measure", "Order Quantity")],
            "Cards ordered per supplier and year, Base demand, all cards.",
        ),
        _view(
            ORDERS,
            p,
            "Unit_Price_December",
            _set("CO_Time", decembers),
            _set("CO_Card_Type", cards) + " * " + _set("CO_Supplier", suppliers),
            [
                _ref("CO_Procurement_Strategy", AI),
                _ref("CO_Demand_Scenario", "Base"),
                _ref("CO_Allocation_Scenario", ai_alloc),
                _ref("CO_Order_Measure", "Unit Price"),
            ],
            "Unit price per supplier at each December. A price must not be summed over months.",
        ),
    ]
    notes = [
        "Allocation shares and unit prices are monthly values: never sum them over a year.",
        "The supplier split is where most of the Base saving comes from.",
        "Capacity and MOQ breach flags are empty or zero for the AI-Informed Base plan.",
    ]
    return Page(
        p,
        "supplier_allocation",
        "Supplier allocation and purchasing",
        "How is the volume split between suppliers, and what does it cost?",
        views,
        [],
        notes,
    )


def _page5(model: ModelDef) -> Page:
    p = 5
    pairs = strategy_allocations(model)
    months = _horizon(model)
    years = _years(model, FIRST_PLAN_YEAR, 2032)
    strategies = [s for s, _ in pairs]
    inv_rows = _pairs(("CO_Procurement_Strategy", "CO_Allocation_Scenario"), pairs)
    inv_where = [_ref("CO_Demand_Scenario", "Base"), _ref("CO_Card_Type", ALL_CARDS)]
    kpi_measures = [
        "Service Level",
        "Average Inventory",
        "Ending Inventory",
        "Average Inventory Value",
        "Ending Inventory Value",
    ]
    views = [
        _view(
            INVENTORY,
            p,
            "Ending_Inventory_Monthly",
            _set("CO_Time", months),
            inv_rows,
            [*inv_where, _ref("CO_Inventory_Measure", "Ending Inventory")],
            "Month-end inventory for each strategy, Base demand, all cards.",
        ),
        _view(
            INVENTORY,
            p,
            "Ending_Backorder_Monthly",
            _set("CO_Time", months),
            inv_rows,
            [*inv_where, _ref("CO_Inventory_Measure", "Ending Backorder")],
            "Month-end backorder for each strategy, Base demand, all cards.",
        ),
        _view(
            SUMMARY,
            p,
            "Inventory_KPIs",
            _sm(kpi_measures),
            _set("CO_Procurement_Strategy", strategies),
            _summary_where(None, "Base", ALL_CARDS, ALL_PERIODS),
            "Service level and inventory by strategy, Base demand, whole horizon.",
        ),
        _view(
            SUMMARY,
            p,
            "Inventory_By_Year",
            _sm(["Service Level", "Average Inventory Value", "Ending Inventory Value"]),
            _set("CO_Time", years),
            _summary_where(AI, "Base", ALL_CARDS, None),
            "Service level and inventory value per year for AI-Informed, Base demand.",
        ),
    ]
    kpis = [
        Kpi(
            "Service level, 2025",
            p,
            SUMMARY,
            _kpi_coords(AI, "Base", ALL_CARDS, "Y2025", "Service Level"),
            "Share of demand fulfilled from stock and receipts in the period.",
            "Check Downside and Upside before quoting a single figure.",
        )
    ]
    notes = [
        "Inventory value uses the Reference Unit Value; show it with the working capital tile.",
        "Working capital released is Traditional closing value minus strategy closing value.",
    ]
    return Page(
        p,
        "inventory",
        "Inventory",
        "How much stock do we hold, and do we still serve demand?",
        views,
        kpis,
        notes,
    )


def _page6(model: ModelDef) -> Page:
    p = 6
    strategies = [s for s, _ in strategy_allocations(model)]
    cards = _cards(model)
    years = _years(model, FIRST_PLAN_YEAR, 2032)
    months = _horizon(model)
    base_all = _summary_where(None, "Base", ALL_CARDS, ALL_PERIODS)
    ai_base = _summary_where(AI, "Base", ALL_CARDS, None)
    views = [
        _view(
            SUMMARY,
            p,
            "Cost_Breakdown",
            _sm(
                [
                    "Purchase Cost",
                    "Holding Cost",
                    "Obsolescence Cost",
                    "Shortage Cost",
                    "Total Relevant Cost",
                    "Cost per Card Fulfilled",
                ]
            ),
            _set("CO_Procurement_Strategy", strategies),
            base_all,
            "Cost by category for each strategy, Base demand, whole horizon.",
        ),
        _view(
            SUMMARY,
            p,
            "Savings_By_Category",
            _sm(
                [
                    "Purchase Savings",
                    "Holding Savings",
                    "Obsolescence Savings",
                    "Shortage Savings",
                    "Savings vs Baseline",
                    "Savings Percent vs Baseline",
                ]
            ),
            _set("CO_Procurement_Strategy", strategies),
            base_all,
            "Saving against Traditional by category; negative means a category costs more.",
        ),
        _view(
            SUMMARY,
            p,
            "Savings_By_Year",
            _sm(
                [
                    "Savings vs Baseline",
                    "Savings Percent vs Baseline",
                    "Cumulative Savings vs Baseline",
                ]
            ),
            _set("CO_Time", years),
            ai_base,
            "Annual and running saving for AI-Informed, Base demand.",
        ),
        _view(
            SUMMARY,
            p,
            "Savings_By_Card",
            _sm(["Savings vs Baseline", "Savings Percent vs Baseline"]),
            _set("CO_Card_Type", cards),
            _summary_where(AI, "Base", None, ALL_PERIODS),
            "Saving per card for AI-Informed, Base demand.",
        ),
        _view(
            SUMMARY,
            p,
            "Cumulative_Savings_Monthly",
            _set("CO_Time", months),
            _set("CO_Demand_Scenario", SCENARIOS),
            [
                _ref("CO_Procurement_Strategy", AI),
                _ref("CO_Card_Type", ALL_CARDS),
                _ref("CO_Summary_Measure", "Cumulative Savings vs Baseline"),
            ],
            "Running saving by month for all three scenarios.",
        ),
        _view(
            SUMMARY,
            p,
            "Cash_View",
            _sm(["Savings vs Baseline", "Inventory Build Value", "Net Savings vs Baseline"]),
            _set("CO_Demand_Scenario", SCENARIOS),
            _summary_where(AI, None, ALL_CARDS, ALL_PERIODS),
            "Cash view that includes the change in inventory. Not the headline.",
        ),
    ]
    kpis = [
        Kpi(
            "Cost per card fulfilled, AI-Informed Base",
            p,
            SUMMARY,
            _kpi_coords(AI, "Base", ALL_CARDS, ALL_PERIODS, "Cost per Card Fulfilled"),
            "Total relevant cost divided by cards fulfilled.",
        ),
        Kpi(
            "Total relevant cost, Traditional Base",
            p,
            SUMMARY,
            _kpi_coords(TRADITIONAL, "Base", ALL_CARDS, ALL_PERIODS, "Total Relevant Cost"),
            "Purchase, holding, obsolescence and shortage cost, 2025-2032.",
        ),
        Kpi(
            "Total relevant cost, AI-Informed Base",
            p,
            SUMMARY,
            _kpi_coords(AI, "Base", ALL_CARDS, ALL_PERIODS, "Total Relevant Cost"),
            "Purchase, holding, obsolescence and shortage cost, 2025-2032.",
        ),
    ]
    notes = [
        "Cost saving is the headline. Net Savings includes inventory build and is a cash view.",
        "Show the cash view in its own tile, labelled, never in place of the cost saving.",
    ]
    return Page(
        p,
        "cost_and_savings",
        "Cost and savings",
        "Where does the saving come from, and when does it arrive?",
        views,
        kpis,
        notes,
    )


def _page7(model: ModelDef) -> Page:
    p = 7
    strategies = [s for s, _ in strategy_allocations(model)]
    scenarios = _set("CO_Demand_Scenario", SCENARIOS)
    rows = _set("CO_Procurement_Strategy", strategies)
    where = [_ref("CO_Card_Type", ALL_CARDS), _ref("CO_Time", ALL_PERIODS)]
    views = [
        _view(
            SUMMARY,
            p,
            "Saving_Percent_Matrix",
            scenarios,
            rows,
            [*where, _ref("CO_Summary_Measure", "Savings Percent vs Baseline")],
            "Saving percent for every strategy in every scenario.",
        ),
        _view(
            SUMMARY,
            p,
            "Saving_Matrix",
            scenarios,
            rows,
            [*where, _ref("CO_Summary_Measure", "Savings vs Baseline")],
            "Saving in currency for every strategy in every scenario.",
        ),
        _view(
            SUMMARY,
            p,
            "Total_Cost_Matrix",
            scenarios,
            rows,
            [*where, _ref("CO_Summary_Measure", "Total Relevant Cost")],
            "Total relevant cost for every strategy in every scenario.",
        ),
    ]
    kpis = [
        Kpi(
            "Share of Base saving from supplier split",
            p,
            "results/phase6/decomposition.csv",
            {},
            "Allocation effect divided by total saving, All Cards, Base.",
            "Cost accounting, not a causal experiment. Read from the Phase 6 file, not a cube.",
        )
    ]
    notes = [
        "Always show Base beside Downside; Base is a best case and Downside loses money.",
        "87% of the Base saving comes from the supplier split, 13% from forecast and safety stock.",
        "The decomposition and sensitivity tables live in results/phase6/, not in a cube.",
    ]
    return Page(
        p,
        "scenarios_and_risk",
        "Scenarios and risk",
        "How does the answer change if demand turns out differently?",
        views,
        kpis,
        notes,
    )


def build_pages(model: ModelDef) -> list[Page]:
    return [f(model) for f in (_page1, _page2, _page3, _page4, _page5, _page6, _page7)]


def all_views(pages: list[Page]) -> list[ViewDef]:
    return [v for page in pages for v in page.views]


def check_view(model: ModelDef, view: ViewDef) -> list[str]:
    """Problems with a view against the model; empty when it is sound."""
    problems: list[str] = []
    if not view.name.startswith(VIEW_PREFIX):
        problems.append(f"{view.name}: name must start with {VIEW_PREFIX}")
    cube = model.cubes.get(view.cube)
    if cube is None:
        return [*problems, f"{view.name}: unknown cube {view.cube}"]
    if view.mdx.count("[") != view.mdx.count("]") or view.mdx.count("{") != view.mdx.count("}"):
        problems.append(f"{view.name}: unbalanced brackets")
    used: set[str] = set()
    for dim, member in _MEMBER.findall(view.mdx):
        used.add(dim)
        if dim not in model.dimensions or member not in model.dimensions[dim].elements:
            problems.append(f"{view.name}: {dim} has no member {member!r}")
    if used != set(cube.dimensions):
        problems.append(f"{view.name}: dimensions {sorted(used)} differ from {cube.name}")
    return problems


def check_kpi(model: ModelDef, kpi: Kpi) -> list[str]:
    if not kpi.coords:
        return []
    cube = model.cubes.get(kpi.cube)
    if cube is None or set(kpi.coords) != set(cube.dimensions):
        return [f"{kpi.name}: coordinates do not match {kpi.cube}"]
    return [
        f"{kpi.name}: {d} has no member {m!r}"
        for d, m in kpi.coords.items()
        if m not in model.dimensions[d].elements
    ]
