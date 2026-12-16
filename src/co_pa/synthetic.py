"""Seeded generator for the SYNTHETIC non-demand inputs (Phase 2).

Generates only supplier, inventory, receipt, strategy and scenario assumptions. It never
generates demand, actuals or driver values for any month after the supplied history.
Every output row carries ``Data Origin = synthetic``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .overlay import validate_overlay_config

ORIGIN = "synthetic"

# Fixed sub-seed ids keep each dataset independent of generation order.
_STREAM = {"supplier": 1, "inventory": 2, "receipts": 3}


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    validate_config(cfg)
    validate_overlay_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    cards, suppliers = cfg["cards"], cfg["suppliers"]
    if len(set(cards)) != len(cards):
        raise ValueError("Duplicate card in config")
    for s, spec in suppliers.items():
        if not 0 <= spec["min_share"] <= spec["max_share"] <= 1:
            raise ValueError(f"{s}: shares must satisfy 0 <= min <= max <= 1")
        missing = [c for c in cards if c not in cfg["lead_time_months"].get(s, {})]
        if missing:
            raise ValueError(f"{s}: lead time missing for {missing}")
    for c in cards:
        if c not in cfg["inventory"]["obsolescence_monthly_rate"]:
            raise ValueError(f"Obsolescence rate missing for {c}")
    if sum(spec["min_share"] for spec in suppliers.values()) > 1:
        raise ValueError("Supplier minimum shares sum above 100%")
    if sum(spec["max_share"] for spec in suppliers.values()) < 1:
        raise ValueError("Supplier maximum shares cannot cover 100% of demand")


def _rng(cfg: dict, stream: str) -> np.random.Generator:
    return np.random.default_rng([int(cfg["seed"]), _STREAM[stream]])


def reference_levels(history: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Reference-year mean and peak monthly volume per card (derived from supplied history)."""
    year = int(cfg["reference_year"])
    sub = history.loc[history["month"].dt.year == year]
    grp = sub.groupby("card")["volume"]
    out = pd.DataFrame({"mean_monthly": grp.mean(), "peak_monthly": grp.max()})
    return out.reindex(cfg["cards"])


def reference_unit_values(tiers: pd.DataFrame, cards: list[str]) -> pd.Series:
    """Median-tier price across suppliers, used to value stock and scale penalties."""
    vals = {}
    for card in cards:
        prices = []
        for _, grp in tiers.loc[tiers["card"] == card].groupby("supplier"):
            prices.append(float(grp.sort_values("threshold")["unit_cost"].median()))
        vals[card] = round(float(np.mean(prices)), 4)
    return pd.Series(vals, name="reference_unit_value")


def _round_to(x: float, step: int) -> int:
    return max(int(round(x / step)) * step, step)


def supplier_parameters(cfg: dict, levels: pd.DataFrame) -> pd.DataFrame:
    rng = _rng(cfg, "supplier")
    jitter = float(cfg["jitter_fraction"])
    rows = []
    for supplier, spec in cfg["suppliers"].items():
        for card in cfg["cards"]:
            mean_m, peak_m = levels.loc[card, "mean_monthly"], levels.loc[card, "peak_monthly"]
            cap = peak_m * spec["capacity_multiple_of_peak"] * (1 + rng.uniform(-jitter, jitter))
            rows.append(
                {
                    "Supplier": supplier,
                    "Card Type": card,
                    "Lead Time Months": int(cfg["lead_time_months"][supplier][card]),
                    "Monthly Capacity": _round_to(cap, 50),
                    "MOQ": _round_to(mean_m * spec["moq_months_of_demand"], 50),
                    "Min Share": spec["min_share"],
                    "Max Share": spec["max_share"],
                    "Data Origin": ORIGIN,
                }
            )
    return pd.DataFrame(rows)


def inventory_parameters(cfg: dict, levels: pd.DataFrame, unit_values: pd.Series) -> pd.DataFrame:
    rng = _rng(cfg, "inventory")
    inv = cfg["inventory"]
    jitter = float(cfg["jitter_fraction"])
    rows = []
    for card in cfg["cards"]:
        cover = inv["initial_months_of_cover"] * (1 + rng.uniform(-jitter, jitter))
        value = float(unit_values[card])
        rows.append(
            {
                "Card Type": card,
                "Initial Inventory": _round_to(levels.loc[card, "mean_monthly"] * cover, 10),
                "Reference Unit Value": value,
                "Capital Cost Annual Rate": inv["capital_cost_annual_rate"],
                "Obsolescence Monthly Rate": inv["obsolescence_monthly_rate"][card],
                "Shortage Penalty Per Card Month": round(
                    value * inv["shortage_penalty_multiple_of_unit_value"], 4
                ),
                "Service Level Target": inv["service_level_target"],
                "Data Origin": ORIGIN,
            }
        )
    return pd.DataFrame(rows)


def scheduled_receipts(
    cfg: dict, levels: pd.DataFrame, supplier_params: pd.DataFrame
) -> pd.DataFrame:
    """Receipts from orders already placed before the horizon.

    Orders placed in the last L-1 months before the horizon arrive in the first L-1 horizon months.
    Sized from the baseline split and reference-year mean demand, with seeded variation.
    """
    rng = _rng(cfg, "receipts")
    jitter = float(cfg["jitter_fraction"])
    base_share = float(cfg["strategies"]["Traditional Purchasing"]["allocation_share_supplier_a"])
    supplier_names = list(cfg["suppliers"])
    if len(supplier_names) != 2:
        raise ValueError("Scheduled receipts assume the two-supplier baseline split")
    shares = {supplier_names[0]: base_share, supplier_names[1]: 1 - base_share}
    start = pd.Period(cfg["horizon_start"], freq="M")
    rows = []
    for _, sp in supplier_params.iterrows():
        lead = int(sp["Lead Time Months"])
        mean_m = levels.loc[sp["Card Type"], "mean_monthly"]
        for k in range(max(lead - 1, 0)):
            qty = mean_m * shares[sp["Supplier"]] * (1 + rng.uniform(-jitter, jitter))
            rows.append(
                {
                    "Supplier": sp["Supplier"],
                    "Card Type": sp["Card Type"],
                    "Month": str(start + k),
                    "Quantity": max(int(round(qty / 10)) * 10, int(sp["MOQ"])),
                    "Data Origin": ORIGIN,
                }
            )
    return pd.DataFrame(rows, columns=["Supplier", "Card Type", "Month", "Quantity", "Data Origin"])


def strategy_parameters(cfg: dict) -> pd.DataFrame:
    rows = []
    for name, spec in cfg["strategies"].items():
        for key, value in spec.items():
            rows.append({"Strategy": name, "Parameter": key, "Value": value, "Data Origin": ORIGIN})
    return pd.DataFrame(rows)


def scenario_assumptions(cfg: dict) -> pd.DataFrame:
    rows = [
        {
            "Demand Scenario": name,
            "Card Type": card,
            "Demand Multiplier": mult,
            "Data Origin": ORIGIN,
        }
        for name, mult in cfg["demand_scenarios"].items()
        for card in cfg["cards"]
    ]
    return pd.DataFrame(rows)


def generate_all(cfg: dict, history: pd.DataFrame, tiers: pd.DataFrame) -> dict[str, pd.DataFrame]:
    levels = reference_levels(history, cfg)
    unit_values = reference_unit_values(tiers, cfg["cards"])
    supplier = supplier_parameters(cfg, levels)
    return {
        "supplier_parameters": supplier,
        "inventory_parameters": inventory_parameters(cfg, levels, unit_values),
        "scheduled_receipts": scheduled_receipts(cfg, levels, supplier),
        "strategy_parameters": strategy_parameters(cfg),
        "scenario_assumptions": scenario_assumptions(cfg),
    }
