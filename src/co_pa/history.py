"""Load and normalise the user-supplied 2019 to 2024 issuance history (read-only inputs)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

MONTH_FORMAT = "%b-%y"
HISTORY_FILE = "Card_Issuance_History_TM1_Ready.csv"
REASONS_FILE = "Issuance_Reasons_Corrected.csv"
PRICING_FILE = "Supplier_Pricing_Final.csv"


def _read(path: Path) -> pd.DataFrame:
    # utf-8-sig strips the BOM; thousands="," handles quoted values such as "509,833".
    return pd.read_csv(path, encoding="utf-8-sig", thousands=",")


def load_history(path: Path) -> pd.DataFrame:
    """Return columns card, month (first of month, Timestamp), volume (int)."""
    raw = _read(path)
    out = pd.DataFrame(
        {
            "card": raw["Card Type"].str.strip(),
            "month": pd.to_datetime(raw["Month"], format=MONTH_FORMAT),
            "volume": raw["Volume"].astype("int64"),
        }
    )
    return out.sort_values(["card", "month"]).reset_index(drop=True)


def load_reasons(path: Path) -> pd.DataFrame:
    """Return columns card, reason, month, volume for the issuance-reason decomposition."""
    raw = _read(path)
    out = pd.DataFrame(
        {
            "card": raw["Card Type"].str.strip(),
            "reason": raw["Issuance Reason"].str.strip(),
            "month": pd.to_datetime(raw["Month"], format=MONTH_FORMAT),
            "volume": raw["Volume"].astype("int64"),
        }
    )
    return out.sort_values(["card", "reason", "month"]).reset_index(drop=True)


def monthly_series(history: pd.DataFrame, card: str) -> pd.Series:
    """Monthly volume for one card, indexed by month start."""
    sub = history.loc[history["card"] == card].set_index("month")["volume"]
    return sub.sort_index()


def to_period_label(ts: pd.Timestamp) -> str:
    """ISO-style month label used in all normalised project files (for example 2019-01)."""
    return ts.strftime("%Y-%m")


def normalise_history(history: pd.DataFrame) -> pd.DataFrame:
    out = history.copy()
    out["month"] = out["month"].map(to_period_label)
    out.columns = ["Card Type", "Month", "Volume"]
    out["Data Origin"] = "user_supplied"
    return out


def build_driver_history(reasons: pd.DataFrame, driver_reasons: list[str]) -> pd.DataFrame:
    """Keep only the reasons that map to demand drivers ("Other" is the residual)."""
    sub = reasons.loc[reasons["reason"].isin(driver_reasons)].copy()
    sub["month"] = sub["month"].map(to_period_label)
    sub = sub.rename(
        columns={
            "card": "Card Type",
            "reason": "Demand Driver",
            "month": "Month",
            "volume": "Volume",
        }
    )
    sub["Data Origin"] = "user_supplied"
    return sub[["Card Type", "Demand Driver", "Month", "Volume", "Data Origin"]].reset_index(
        drop=True
    )
