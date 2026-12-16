"""Synthetic pandemic overlay on the supplied issuance history.

The overlay is applied to the issuance-reason volumes and the card volume is rebuilt as their
sum, so reasons always reconcile to volume. Supplied files are never edited. Rows the overlay
changes are labelled ``synthetic_overlay``; all other rows stay ``user_supplied``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SUPPLIED = "user_supplied"
OVERLAY = "synthetic_overlay"


def validate_overlay_config(cfg: dict) -> None:
    ov = cfg.get("pandemic_overlay") or {}
    if not ov.get("enabled"):
        return
    start = pd.Period(cfg["history_start"], freq="M")
    end = pd.Period(cfg["history_end"], freq="M")
    if not ov.get("curve"):
        raise ValueError("pandemic_overlay.curve must list at least one month")
    for month, level in ov["curve"].items():
        if not start <= pd.Period(month, freq="M") <= end:
            raise ValueError(f"pandemic_overlay month {month} is outside the supplied history")
        if not 0 < float(level) <= 1:
            raise ValueError("pandemic_overlay curve levels must be in (0, 1]")
    for card in cfg["cards"]:
        if card not in ov.get("card_sensitivity", {}):
            raise ValueError(f"pandemic_overlay.card_sensitivity missing for {card}")
    for reason in cfg["driver_reasons"] + ["Other"]:
        if reason not in ov.get("reason_sensitivity", {}):
            raise ValueError(f"pandemic_overlay.reason_sensitivity missing for {reason}")
    for value in (*ov["card_sensitivity"].values(), *ov["reason_sensitivity"].values()):
        if float(value) < 0:
            raise ValueError("pandemic_overlay sensitivities must not be negative")


def apply_pandemic_overlay(reasons: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Return reasons with columns supplied_volume, multiplier and the overlaid volume."""
    out = reasons.copy()
    out["supplied_volume"] = out["volume"]
    out["multiplier"] = 1.0
    ov = cfg.get("pandemic_overlay") or {}
    if not ov.get("enabled"):
        return out
    curve = {pd.Period(k, freq="M"): float(v) for k, v in ov["curve"].items()}
    level = out["month"].dt.to_period("M").map(curve).fillna(1.0).to_numpy(dtype=float)
    sens_card = out["card"].map(ov["card_sensitivity"]).to_numpy(dtype=float)
    sens_reason = out["reason"].map(ov["reason_sensitivity"]).to_numpy(dtype=float)
    mult = np.clip(1.0 - sens_card * sens_reason * (1.0 - level), 0.0, None)
    out["multiplier"] = np.round(mult, 6)
    out["volume"] = np.rint(out["supplied_volume"].to_numpy() * out["multiplier"]).astype("int64")
    return out


def history_from_reasons(reasons: pd.DataFrame) -> pd.DataFrame:
    """Card volume = sum of the (overlaid) reasons. Keeps the supplied volume for audit."""
    grp = reasons.groupby(["card", "month"], as_index=False)[["volume", "supplied_volume"]].sum()
    return grp.sort_values(["card", "month"]).reset_index(drop=True)


def label_reasons(reasons: pd.DataFrame) -> pd.Series:
    return pd.Series(
        np.where(reasons["volume"] != reasons["supplied_volume"], OVERLAY, SUPPLIED),
        index=reasons.index,
    )


def label_history(history: pd.DataFrame) -> pd.Series:
    return pd.Series(
        np.where(history["volume"] != history["supplied_volume"], OVERLAY, SUPPLIED),
        index=history.index,
    )


def audit_table(reasons: pd.DataFrame) -> pd.DataFrame:
    """One row per reason-month the overlay changed."""
    changed = reasons.loc[reasons["volume"] != reasons["supplied_volume"]].copy()
    changed["month"] = changed["month"].dt.strftime("%Y-%m")
    changed["Delta"] = changed["volume"] - changed["supplied_volume"]
    changed["Data Origin"] = OVERLAY
    changed = changed.rename(
        columns={
            "card": "Card Type",
            "reason": "Issuance Reason",
            "month": "Month",
            "supplied_volume": "Supplied Volume",
            "multiplier": "Multiplier",
            "volume": "Overlaid Volume",
        }
    )
    cols = [
        "Card Type",
        "Issuance Reason",
        "Month",
        "Supplied Volume",
        "Multiplier",
        "Overlaid Volume",
        "Delta",
        "Data Origin",
    ]
    return changed[cols].reset_index(drop=True)


def check_overlay(reasons: pd.DataFrame, cfg: dict) -> list[str]:
    """Overlay must only touch configured months, never raise volume, and keep volume >= 0."""
    problems: list[str] = []
    ov = cfg.get("pandemic_overlay") or {}
    allowed = {pd.Period(k, freq="M") for k in ov.get("curve", {})} if ov.get("enabled") else set()
    changed = reasons.loc[reasons["volume"] != reasons["supplied_volume"]]
    stray = set(changed["month"].dt.to_period("M")) - allowed
    if stray:
        problems.append(f"overlay: changed months outside the configured curve: {sorted(stray)}")
    if (reasons["volume"] > reasons["supplied_volume"]).any():
        problems.append("overlay: a dip must never raise a volume")
    if (reasons["volume"] < 0).any():
        problems.append("overlay: negative volume")
    return problems


def effective_data(
    history: pd.DataFrame, reasons: pd.DataFrame, cfg: dict
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Apply the overlay once. Returns (history, reasons), both with ``supplied_volume`` kept.

    Card volume is rebuilt from the overlaid reasons, so the two always reconcile. With the
    overlay disabled the supplied volumes are returned unchanged.
    """
    eff_reasons = apply_pandemic_overlay(reasons, cfg)
    eff_history = history_from_reasons(eff_reasons)
    return eff_history, eff_reasons
