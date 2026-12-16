"""Profile the user-supplied history for clipping, repetition, seasonality and anomalies.

Read-only analysis. Findings are reported, never auto-corrected (originals stay untouched; any
overlay needs user approval and goes into new labelled files).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def clipping_flags(series: pd.Series) -> dict:
    """Flag a possible ceiling or floor: the extreme value repeated, or a round-number extreme."""
    vmax, vmin = int(series.max()), int(series.min())
    n_max, n_min = int((series == vmax).sum()), int((series == vmin).sum())
    return {
        "max": vmax,
        "max_repeats": n_max,
        "months_at_max": [d.strftime("%Y-%m") for d in series.index[series == vmax]],
        "min": vmin,
        "min_repeats": n_min,
        "months_at_min": [d.strftime("%Y-%m") for d in series.index[series == vmin]],
        "max_is_round": vmax % 100 == 0,
        "min_is_round": vmin % 100 == 0,
        "possible_ceiling": n_max >= 2,
        "possible_floor": n_min >= 2,
    }


def repetition_share(series: pd.Series) -> float:
    """Share of months whose value also appears elsewhere in the series."""
    counts = series.value_counts()
    return float(series.isin(counts[counts > 1].index).mean())


def seasonal_index(series: pd.Series) -> pd.Series:
    """Median of value / that year's median, per calendar month (median resists outliers)."""
    yearly_mean = series.groupby(series.index.year).transform("median")
    ratio = series / yearly_mean
    return ratio.groupby(ratio.index.month).median()


def seasonality_strength(series: pd.Series) -> float:
    """Peak-to-trough range of the seasonal index; 0 means flat."""
    idx = seasonal_index(series)
    return float(idx.max() - idx.min())


def robust_outliers(series: pd.Series, threshold: float = 3.5) -> list[dict]:
    """Outliers in the year-normalised, deseasonalised series via a modified z-score."""
    yearly_mean = series.groupby(series.index.year).transform("median")
    seasonal = seasonal_index(series)
    adj = (series / yearly_mean) / series.index.month.map(seasonal).to_numpy()
    med = float(np.median(adj))
    # Floor the MAD at 3% of the level so a near-perfectly regular series does not turn
    # rounding-size deviations into outliers.
    mad = max(float(np.median(np.abs(adj - med))), 0.03 * abs(med))
    z = 0.6745 * (adj - med) / mad
    flagged = z[np.abs(z) > threshold]
    return [
        {"month": d.strftime("%Y-%m"), "value": int(series[d]), "z": round(float(v), 2)}
        for d, v in flagged.items()
    ]


def pandemic_dip(series: pd.Series, window: tuple[str, str] = ("2020-03", "2020-06")) -> dict:
    """Compare the window with the same months one year earlier and one year later."""
    months = pd.period_range(window[0], window[1], freq="M")
    cur = float(np.mean([series[m.to_timestamp()] for m in months]))
    refs = [series[(m + 12 * k).to_timestamp()] for m in months for k in (-1, 1)]
    ref = float(np.mean(refs))
    return {
        "window": f"{window[0]} to {window[1]}",
        "window_mean": round(cur),
        "reference_mean": round(ref),
        "change_pct": round(100 * (cur / ref - 1), 1),
    }


def year_over_year(series: pd.Series) -> dict[int, float]:
    annual = series.groupby(series.index.year).sum()
    return {int(y): round(float(v), 4) for y, v in annual.pct_change().dropna().items()}


def month_over_month_jumps(series: pd.Series, threshold: float = 0.15) -> list[dict]:
    chg = series.pct_change().dropna()
    flagged = chg[chg.abs() > threshold]
    return [
        {"month": d.strftime("%Y-%m"), "change_pct": round(100 * float(v), 1)}
        for d, v in flagged.items()
    ]


def profile_card(series: pd.Series) -> dict:
    return {
        "months": int(series.size),
        "mean": round(float(series.mean())),
        "annual": {int(y): int(v) for y, v in series.groupby(series.index.year).sum().items()},
        "yoy": year_over_year(series),
        "clipping": clipping_flags(series),
        "repetition_share": round(repetition_share(series), 3),
        "seasonality_strength": round(seasonality_strength(series), 3),
        "seasonal_index": {int(m): round(float(v), 3) for m, v in seasonal_index(series).items()},
        "outliers": robust_outliers(series),
        "pandemic_dip": pandemic_dip(series),
        "mom_jumps_over_15pct": month_over_month_jumps(series),
    }


def reasons_reconcile(history: pd.DataFrame, reasons: pd.DataFrame) -> dict:
    """Check that the issuance reasons sum exactly to card volume (target-leakage check)."""
    total = reasons.groupby(["card", "month"])["volume"].sum()
    base = history.set_index(["card", "month"])["volume"]
    diff = (total - base).dropna()
    return {
        "rows_checked": int(diff.size),
        "rows_mismatched": int((diff != 0).sum()),
        "max_abs_diff": int(diff.abs().max()),
    }


def tier_coverage(tiers: pd.DataFrame, annual_volume_by_card: dict[str, float]) -> list[dict]:
    """Where does the reference annual volume sit against each supplier's tier table?"""
    rows = []
    for (supplier, card), grp in tiers.groupby(["supplier", "card"]):
        vol = annual_volume_by_card.get(card)
        top = int(grp["threshold"].max())
        rows.append(
            {
                "supplier": supplier,
                "card": card,
                "tiers": int(len(grp)),
                "lowest_threshold": int(grp["threshold"].min()),
                "top_threshold": top,
                "reference_annual_volume": None if vol is None else int(vol),
                "volume_vs_top_threshold": None if vol is None else round(vol / top, 3),
                "full_volume_reaches_top_tier": None if vol is None else bool(vol >= top),
            }
        )
    return rows
