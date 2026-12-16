"""Phase 4 helpers: rolling-origin backtest layout, seasonal-naive benchmark and validation metrics.

Nothing here talks to a server and nothing here produces a Planning Analytics forecast. The only
forecast computed in Python is the seasonal-naive benchmark, which is a yardstick and is labelled
as such (version `Seasonal Naive Benchmark`, provenance code 6). Native forecasts are read back
from the cube and scored with the same functions, so every version is judged identically.

Conventions
- Bias = mean(forecast - actual). Positive means the forecast is too high.
- sMAPE = mean(2 |f - a| / (|a| + |f|)) x 100, a percentage.
- MASE = mean(|f - a| / scale), where scale is the mean absolute seasonal difference
  |y_t - y_(t-m)| of the training window of the origin the point belongs to. Below 1 means the
  forecast beats a seasonal-naive forecast on average.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

from .errors import ConfigError
from .model_defs import PROJECT_ROOT

FORECAST_CONFIG = PROJECT_ROOT / "config" / "forecasting.yaml"
HISTORY_FILE = PROJECT_ROOT / "data" / "historical" / "history_normalised.csv"

BENCHMARK_VERSION = "Seasonal Naive Benchmark"
BENCHMARK_PROVENANCE_CODE = 6.0
DEMAND = "Demand Volume"
PROVENANCE = "Provenance Code"
LOWER = "Forecast Lower Bound"
UPPER = "Forecast Upper Bound"
METRIC_NAMES = ("MAE", "RMSE", "sMAPE", "MASE", "Bias", "Training Months", "Holdout Months")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class ForecastConfig:
    seasonal_period: int
    holdout_months: int
    origins: tuple[str, ...]
    baselines: dict[str, str]


@dataclass(frozen=True)
class Origin:
    train_end: str
    train_months: int
    holdout: tuple[str, ...]


@dataclass(frozen=True)
class Point:
    month: str
    actual: float
    forecast: float
    scale: float
    train_months: int


def month_index(label: str) -> int:
    year, month = label.split("-")
    return int(year) * 12 + int(month) - 1


def month_label(index: int) -> str:
    year, month = divmod(index, 12)
    return f"{year:04d}-{month + 1:02d}"


def load_forecast_config(path: Path = FORECAST_CONFIG) -> ForecastConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise ConfigError(f"Cannot read {path.name}.") from exc
    try:
        period = int(raw["seasonal_period"])
        holdout = int(raw["holdout_months"])
        origins = tuple(str(o) for o in raw["origins"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(
            f"{path.name} needs seasonal_period, holdout_months and origins."
        ) from exc
    if period < 2 or holdout < 1 or not origins:
        raise ConfigError("seasonal_period must be at least 2, holdout_months at least 1.")
    bad = [o for o in origins if not _MONTH.match(o)]
    if bad:
        raise ConfigError(f"Origins must look like 2021-12: {bad}")
    baselines = {str(k): str(v) for k, v in (raw.get("baselines") or {}).items()}
    return ForecastConfig(period, holdout, origins, baselines)


def load_history_series(path: Path = HISTORY_FILE) -> dict[str, pd.Series]:
    """Monthly volume per card, indexed by month label, in calendar order with no gaps."""
    frame = pd.read_csv(path, encoding="utf-8-sig")
    out: dict[str, pd.Series] = {}
    for card, group in frame.groupby("Card Type", sort=False):
        series = group.set_index("Month")["Volume"].astype(float).sort_index()
        idx = [month_index(m) for m in series.index]
        if idx != list(range(idx[0], idx[0] + len(idx))):
            raise ConfigError(f"History for {card} has a gap or a duplicate month.")
        out[str(card)] = series
    return out


def build_origins(months: list[str], cfg: ForecastConfig) -> list[Origin]:
    """Training windows and disjoint holdout windows, all inside the supplied history."""
    origins: list[Origin] = []
    seen: set[str] = set()
    for train_end in cfg.origins:
        if train_end not in months:
            raise ConfigError(f"Origin {train_end} is not a history month.")
        end = months.index(train_end)
        holdout = tuple(months[end + 1 : end + 1 + cfg.holdout_months])
        if len(holdout) != cfg.holdout_months:
            raise ConfigError(f"Origin {train_end} leaves fewer than {cfg.holdout_months} months.")
        if end + 1 < 2 * cfg.seasonal_period:
            raise ConfigError(f"Origin {train_end} has under two seasonal cycles of training data.")
        if seen & set(holdout):
            raise ConfigError("Holdout windows overlap, so one backtest version cannot hold them.")
        seen |= set(holdout)
        origins.append(Origin(train_end, end + 1, holdout))
    return origins


def seasonal_naive(train: list[float], horizon: int, period: int) -> list[float]:
    """Each future month repeats the same month of the last full seasonal cycle."""
    if len(train) < period:
        raise ValueError("Training window is shorter than one seasonal cycle.")
    return [train[len(train) - period + (h % period)] for h in range(horizon)]


def seasonal_scale(train: list[float], period: int) -> float:
    diffs = [abs(train[t] - train[t - period]) for t in range(period, len(train))]
    return sum(diffs) / len(diffs)


def build_points(
    series: pd.Series,
    origins: list[Origin],
    period: int,
    forecasts: dict[str, float] | None = None,
) -> list[Point] | None:
    """Pair actuals with forecasts for every holdout month.

    `forecasts=None` uses the seasonal-naive forecast of each origin. Otherwise the values come
    from `forecasts` (month -> value), and None is returned if any holdout month is missing so a
    partial backtest is never scored as if it were complete.
    """
    points: list[Point] = []
    values = [float(v) for v in series.tolist()]
    months = list(series.index)
    for origin in origins:
        train = values[: origin.train_months]
        scale = seasonal_scale(train, period)
        naive = seasonal_naive(train, len(origin.holdout), period) if forecasts is None else []
        for i, month in enumerate(origin.holdout):
            if forecasts is None:
                forecast = naive[i]
            else:
                value = forecasts.get(month)
                if value is None:
                    return None
                forecast = float(value)
            points.append(
                Point(month, values[months.index(month)], forecast, scale, origin.train_months)
            )
    return points


def metrics(points: list[Point]) -> dict[str, float]:
    """Pooled metrics over every holdout point, keyed by the CO_Validation_Measure names."""
    if not points:
        raise ValueError("No points to score.")
    n = len(points)
    errors = [p.forecast - p.actual for p in points]
    smape = [
        0.0 if p.actual == p.forecast == 0 else 2 * abs(e) / (abs(p.actual) + abs(p.forecast))
        for p, e in zip(points, errors, strict=True)
    ]
    return {
        "MAE": sum(abs(e) for e in errors) / n,
        "RMSE": math.sqrt(sum(e * e for e in errors) / n),
        "sMAPE": 100 * sum(smape) / n,
        "MASE": sum(abs(e) / p.scale for p, e in zip(points, errors, strict=True)) / n,
        "Bias": sum(errors) / n,
        "Training Months": float(min(p.train_months for p in points)),
        "Holdout Months": float(n),
    }


def benchmark_cells(
    version: str, series_by_card: dict[str, pd.Series], origins: list[Origin], period: int
) -> list[tuple[tuple[str, ...], float]]:
    """Seasonal-naive holdout forecasts as CO_Card_Demand cells, labelled as the benchmark."""
    cells: list[tuple[tuple[str, ...], float]] = []
    for card, series in series_by_card.items():
        for p in build_points(series, origins, period) or []:
            cells.append(((version, card, p.month, DEMAND), round(p.forecast, 4)))
            cells.append(((version, card, p.month, PROVENANCE), BENCHMARK_PROVENANCE_CODE))
    return cells


def detect_leakage(points: list[Point]) -> bool:
    """True if a "forecast" equals the actuals it should not have seen, to the unit, everywhere."""
    return bool(points) and all(abs(p.forecast - p.actual) < 0.5 for p in points)


def horizon_report(
    months: list[str],
    forecast: dict[str, float | None],
    lower: dict[str, float | None],
    upper: dict[str, float | None],
    year_length: int = 12,
) -> dict[str, float]:
    """Completeness and uncertainty of a horizon forecast for one card.

    `width` is the interval width relative to the forecast, (upper - lower) / forecast, averaged
    over the first and over the last `year_length` months that have bounds.
    """

    def present(d: dict[str, float | None], m: str) -> float | None:
        v = d.get(m)
        return None if v in (None, "") else float(v)

    fc = {m: present(forecast, m) for m in months}
    filled = [m for m in months if fc[m] is not None]
    out: dict[str, float] = {
        "expected": float(len(months)),
        "present": float(len(filled)),
        "negative": float(sum(1 for m in filled if fc[m] < 0)),
        "bound_violations": 0.0,
    }
    widths: list[tuple[str, float]] = []
    for m in filled:
        lo, hi = present(lower, m), present(upper, m)
        if lo is None or hi is None:
            continue
        if not lo <= fc[m] <= hi:
            out["bound_violations"] += 1
        if fc[m]:
            widths.append((m, (hi - lo) / fc[m]))
    out["with_bounds"] = float(len(widths))
    if widths:
        first = [w for _, w in widths[:year_length]]
        last = [w for _, w in widths[-year_length:]]
        out["width_first_year"] = sum(first) / len(first)
        out["width_last_year"] = sum(last) / len(last)
    return out
