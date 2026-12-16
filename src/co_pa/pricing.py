"""All-units annual-volume supplier pricing (decision 2).

"Order Threshold" is the annual volume ordered from a supplier for a card. The tier reached
sets the unit price for EVERY unit ordered that year. Volumes below the lowest threshold use
the lowest-tier price. A volume equal to a threshold reaches that tier (assumption: thresholds
are inclusive lower bounds; confirm with the user). Thresholds are not minimum order quantities.
"""

from __future__ import annotations

from bisect import bisect_right
from pathlib import Path

import pandas as pd


def load_tiers(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path, encoding="utf-8-sig", thousands=",")
    out = pd.DataFrame(
        {
            "supplier": raw["Supplier"].str.strip(),
            "card": raw["Card Type"].str.strip(),
            "threshold": raw["Order Threshold"].astype("int64"),
            "unit_cost": raw["Unit Cost"].astype("float64"),
        }
    )
    return out.sort_values(["supplier", "card", "threshold"]).reset_index(drop=True)


def _tier_table(tiers: pd.DataFrame, supplier: str, card: str) -> pd.DataFrame:
    sub = tiers.loc[(tiers["supplier"] == supplier) & (tiers["card"] == card)]
    if sub.empty:
        raise KeyError(f"No pricing tiers for {supplier} / {card}")
    return sub.sort_values("threshold")


def tier_index(tiers: pd.DataFrame, supplier: str, card: str, annual_volume: float) -> int:
    """Zero-based tier reached. Volumes below the lowest threshold map to tier 0."""
    if annual_volume < 0:
        raise ValueError("annual_volume must not be negative")
    thresholds = _tier_table(tiers, supplier, card)["threshold"].tolist()
    return max(bisect_right(thresholds, annual_volume) - 1, 0)


def unit_price(tiers: pd.DataFrame, supplier: str, card: str, annual_volume: float) -> float:
    """All-units unit price for the annual volume ordered from the supplier."""
    table = _tier_table(tiers, supplier, card)
    idx = tier_index(tiers, supplier, card, annual_volume)
    return float(table["unit_cost"].iloc[idx])


def lowest_tier_price(tiers: pd.DataFrame, supplier: str, card: str) -> float:
    return float(_tier_table(tiers, supplier, card)["unit_cost"].iloc[0])
