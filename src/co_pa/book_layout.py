"""Phase 7: what goes on each tab of the book `CO Card Optimization`.

Geometry is percent of the 1280 x 720 page. Views come from `dashboard.build_pages`; text blocks
are built from that module's question and notes (so the wording rules live in one place) and, on
the last tab, from the Phase 6 result files. No figure is typed in by hand.
"""

from __future__ import annotations

import csv
from pathlib import Path

from . import book
from .dashboard import Page

# tab title in the book -> page number in dashboard.build_pages
TAB_FOR_PAGE = {
    1: "Executive Summary",
    2: "Demand Forecast",
    3: "Forecast Accuracy",
    4: "Supplier Allocation & Purchasing",
    5: "Inventory",
    6: "Cost & Savings",
    7: "Scenarios & Risk",
}

# view short name (after CO_Dash_) -> (x, y, w, h)
GEOMETRY: dict[int, dict[str, tuple[float, float, float, float]]] = {
    1: {"01_Headline_Saving": (1, 10, 60, 30), "01_Working_Capital": (62, 10, 37, 30)},
    2: {
        "02_Annual_By_Version": (1, 9, 98, 24),
        "02_History_And_Approved_By_Card": (1, 34, 98, 34),
        "02_Provenance_Check": (1, 69, 40, 24),
    },
    3: {"03_Backtest_Metrics": (1, 9, 98, 46), "03_MASE_By_Version": (1, 56, 48, 37)},
    4: {
        "04_Share_By_Month": (1, 9, 98, 22),
        "04_Purchase_Cost_By_Year": (1, 32, 49, 23),
        "04_Order_Quantity_By_Year": (50, 32, 49, 23),
        "04_Unit_Price_December": (1, 56, 60, 37),
    },
    5: {
        "05_Ending_Inventory_Monthly": (1, 9, 98, 18),
        "05_Ending_Backorder_Monthly": (1, 28, 98, 18),
        "05_Inventory_KPIs": (1, 47, 60, 20),
        "05_Inventory_By_Year": (1, 68, 60, 26),
    },
    6: {
        "06_Cost_Breakdown": (1, 9, 49, 17),
        "06_Savings_By_Category": (50, 9, 49, 17),
        "06_Savings_By_Year": (1, 27, 49, 23),
        "06_Savings_By_Card": (50, 27, 49, 23),
        "06_Cumulative_Savings_Monthly": (1, 51, 98, 14),
        "06_Cash_View": (1, 66, 49, 17),
    },
    7: {
        "07_Saving_Percent_Matrix": (1, 9, 33, 17),
        "07_Saving_Matrix": (34, 9, 33, 17),
        "07_Total_Cost_Matrix": (67, 9, 32, 17),
    },
}

# where the notes text box sits when a page has free space for it
NOTES_BOX: dict[int, tuple[float, float, float, float]] = {
    1: (1, 42, 98, 50),
    2: (43, 69, 56, 24),
    3: (51, 56, 48, 37),
    4: (62, 56, 37, 37),
    5: (62, 47, 37, 47),
    6: (50, 66, 49, 28),
    7: (1, 66, 98, 28),
}

RESULTS = Path(__file__).resolve().parents[2] / "results" / "phase6"


def _m(value: float) -> str:
    return f"{value / 1e6:,.1f}M"


def _read(name: str) -> list[dict[str, str]]:
    with (RESULTS / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def decomposition_html() -> str:
    rows = [r for r in _read("decomposition.csv") if r["card"] == "All Cards"]
    body = [
        [
            r["scenario"],
            _m(float(r["total_saving"])),
            _m(float(r["allocation_effect"])),
            _m(float(r["quantity_policy_effect"])),
        ]
        for r in rows
    ]
    return book.table_html(
        "Where the saving comes from (All Cards)",
        ["Scenario", "Total saving", "Supplier split", "Forecast and safety stock"],
        body,
    )


def sensitivity_html() -> str:
    rows = [r for r in _read("sensitivity.csv") if r["group"].startswith("Demand level")]
    body = [
        [r["setting"], _m(float(r["ai_saving"])), f"{float(r['ai_saving_percent']) * 100:.2f}%"]
        for r in rows
    ]
    return book.table_html(
        "Saving as realised demand is scaled",
        ["Demand level", "AI-Informed saving", "Percent"],
        body,
    )


def tab_slots(page: Page) -> list[book.Slot]:
    """Slots for one tab: heading, the page's views, and its notes (plus page-7 tables)."""
    n = page.number
    slots = [
        book.Slot(
            1, 1, 98, 7, text_html=book.heading_html(f"{page.title}: {page.question}"), font_px=20
        )
    ]
    geometry = GEOMETRY[n]
    for view in page.views:
        short = view.name.removeprefix("CO_Dash_")
        if short not in geometry:
            raise KeyError(f"No geometry for {view.name}")
        x, y, w, h = geometry[short]
        slots.append(book.Slot(x, y, w, h, view=view.name))
    if n == 7:
        slots.append(book.Slot(1, 27, 49, 37, text_html=decomposition_html()))
        slots.append(book.Slot(50, 27, 49, 37, text_html=sensitivity_html()))
    x, y, w, h = NOTES_BOX[n]
    slots.append(book.Slot(x, y, w, h, text_html=book.bullets_html("Read this first", page.notes)))
    return slots


def build_tab_items(pages: list[Page], views: dict[str, str]) -> dict[str, list[dict]]:
    return {TAB_FOR_PAGE[p.number]: book.build_tab_items(tab_slots(p), views) for p in pages}
