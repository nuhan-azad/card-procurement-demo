"""Data-quality checks for Phase 2 inputs. Each check returns a list of problem strings."""

from __future__ import annotations

import pandas as pd


def check_history(history: pd.DataFrame, cards: list[str], start: str, end: str) -> list[str]:
    problems: list[str] = []
    expected = pd.period_range(start, end, freq="M")
    for card in cards:
        sub = history.loc[history["card"] == card]
        if sub.empty:
            problems.append(f"history: no rows for {card}")
            continue
        got = pd.PeriodIndex(sub["month"].dt.to_period("M"))
        if got.has_duplicates:
            problems.append(f"history: duplicate months for {card}")
        missing = expected.difference(got)
        if len(missing):
            problems.append(f"history: {card} missing {len(missing)} months")
        if (sub["volume"] <= 0).any():
            problems.append(f"history: {card} has non-positive volume")
    extra = set(history["card"]) - set(cards)
    if extra:
        problems.append(f"history: unexpected cards {sorted(extra)}")
    if history["month"].max() > pd.Timestamp(end + "-01"):
        problems.append("history: contains months after the history end (no later demand allowed)")
    return problems


def check_reasons(history: pd.DataFrame, reasons: pd.DataFrame) -> list[str]:
    total = reasons.groupby(["card", "month"])["volume"].sum()
    base = history.set_index(["card", "month"])["volume"]
    diff = total.reindex(base.index) - base
    problems = []
    if diff.isna().any():
        problems.append("reasons: missing card-months")
    if (diff.dropna() != 0).any():
        problems.append("reasons: reasons do not sum to card volume")
    if reasons["month"].max() > history["month"].max():
        problems.append("reasons: contains months after the history end")
    return problems


def check_pricing(tiers: pd.DataFrame, cards: list[str]) -> list[str]:
    problems = []
    for (supplier, card), grp in tiers.groupby(["supplier", "card"]):
        g = grp.sort_values("threshold")
        if g["threshold"].duplicated().any():
            problems.append(f"pricing: duplicate threshold for {supplier}/{card}")
        if not g["unit_cost"].is_monotonic_decreasing:
            problems.append(f"pricing: price does not fall with volume for {supplier}/{card}")
        if (g["unit_cost"] <= 0).any():
            problems.append(f"pricing: non-positive price for {supplier}/{card}")
    for card in cards:
        for supplier in tiers["supplier"].unique():
            if tiers.loc[(tiers["supplier"] == supplier) & (tiers["card"] == card)].empty:
                problems.append(f"pricing: no tiers for {supplier}/{card}")
    return problems


def check_synthetic(sets: dict[str, pd.DataFrame], cfg: dict) -> list[str]:
    problems: list[str] = []
    cards, suppliers = cfg["cards"], list(cfg["suppliers"])
    for name, df in sets.items():
        if df.isna().any().any():
            problems.append(f"{name}: contains missing values")
        if (df["Data Origin"] != "synthetic").any():
            problems.append(f"{name}: row not labelled synthetic")
    sp = sets["supplier_parameters"]
    if len(sp) != len(cards) * len(suppliers):
        problems.append("supplier_parameters: expected one row per supplier and card")
    if (sp[["Lead Time Months", "Monthly Capacity", "MOQ"]] <= 0).any().any():
        problems.append("supplier_parameters: non-positive lead time, capacity or MOQ")
    if (sp["MOQ"] > sp["Monthly Capacity"]).any():
        problems.append("supplier_parameters: MOQ above capacity")
    if (sp["Min Share"] > sp["Max Share"]).any():
        problems.append("supplier_parameters: min share above max share")
    inv = sets["inventory_parameters"]
    if sorted(inv["Card Type"]) != sorted(cards):
        problems.append("inventory_parameters: card set mismatch")
    if (inv["Initial Inventory"] <= 0).any():
        problems.append("inventory_parameters: non-positive initial inventory")
    rec = sets["scheduled_receipts"]
    if len(rec):
        start = pd.Period(cfg["horizon_start"], freq="M")
        end = start + int(cfg["horizon_months"]) - 1
        months = pd.PeriodIndex(rec["Month"], freq="M")
        if ((months < start) | (months > end)).any():
            problems.append("scheduled_receipts: month outside the horizon")
        if (rec["Quantity"] <= 0).any():
            problems.append("scheduled_receipts: non-positive quantity")
    return problems
