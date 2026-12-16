#!/usr/bin/env python
"""Phase 4 final read-only audit and comparative backtest report.

Reads CO_Card_Demand and CO_Demand_Drivers from the server (no writes of any kind), saves a
CSV snapshot under results/phase4_audit/, and scores each backtest version against the
held-back actuals with the project's own metric definitions. No forecast is produced here;
the seasonal naive benchmark is the only Python-computed series and it is a yardstick.

Usage:
  .venv/bin/python scripts/audit_phase4.py                # read server, refresh snapshots
  .venv/bin/python scripts/audit_phase4.py --offline      # reuse the last snapshots
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from co_pa.forecasting import (  # noqa: E402
    build_origins,
    load_forecast_config,
    load_history_series,
    seasonal_naive,
    seasonal_scale,
)

OUT = ROOT / "results" / "phase4_audit"
DEMAND = "Demand Volume"
PROV = "Provenance Code"
EXPECTED = {  # version -> (demand cells, provenance cells)
    "Univariate Forecast": (384, 384),
    "Univariate Outlier Adjusted": (384, 384),
    "Multivariate Forecast": (384, 384),
    "Backtest Univariate": (144, 144),
    "Backtest Multivariate": (144, 144),
}
APPROVED_FORECAST_CELLS = 768  # Phase 5: 384 demand + 384 provenance, copied from native forecasts

HORIZON = ("Univariate Forecast", "Univariate Outlier Adjusted", "Multivariate Forecast")
METHODS = {
    "Seasonal Naive": None,
    "Univariate (Extended Auto)": "Backtest Univariate",
    "Multivariate (VAR)": "Backtest Multivariate",
}


def _el(key: str) -> str:
    return re.sub(r"^.*\.\[(.*)\]$", r"\1", key)


def snapshot() -> None:
    from co_pa.config import load_settings
    from co_pa.connection import open_service

    OUT.mkdir(parents=True, exist_ok=True)
    with open_service(load_settings()) as svc:
        for cube in ("CO_Card_Demand", "CO_Demand_Drivers"):
            names = svc.cubes.get_dimension_names(cube)
            others = "*".join(
                f"{{TM1FILTERBYLEVEL({{TM1SUBSETALL([{n}].[{n}])}},0)}}"
                for n in names
                if n != "CO_Time"
            )
            time_axis = "{TM1FILTERBYLEVEL({TM1SUBSETALL([CO_Time].[CO_Time])},0)}"
            mdx = f"SELECT NON EMPTY {time_axis} ON 0, NON EMPTY {others} ON 1 FROM [{cube}]"  # noqa: S608
            cells = svc.cells.execute_mdx(mdx, skip_zeros=False, skip_consolidated_cells=True)
            rows = []
            for key, cell in cells.items():
                value = cell["Value"]
                if value in (None, "", 0):
                    continue
                rows.append([_el(k) for k in key[1:]] + [value])
            frame = pd.DataFrame(rows, columns=[*names, "Value"])
            frame.to_csv(OUT / f"{cube}_snapshot.csv", index=False)
            print(f"snapshot {cube}: {len(frame)} non-empty leaf cells")


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    return (
        pd.read_csv(OUT / "CO_Card_Demand_snapshot.csv"),
        pd.read_csv(OUT / "CO_Demand_Drivers_snapshot.csv"),
    )


def vol(demand: pd.DataFrame, version: str, measure: str = DEMAND) -> pd.DataFrame:
    x = demand[(demand.CO_Version == version) & (demand.CO_Demand_Measure == measure)]
    return x.pivot(index="CO_Time", columns="CO_Card_Type", values="Value").sort_index()


def integrity(demand: pd.DataFrame, drivers: pd.DataFrame, history: dict[str, pd.Series]) -> dict:
    res: dict = {"checks": [], "inventory": {}}

    def add(name: str, ok: bool, detail: str) -> None:
        res["checks"].append({"check": name, "pass": bool(ok), "detail": detail})

    total_d = total_p = 0
    for version, (exp_d, exp_p) in EXPECTED.items():
        d = demand[(demand.CO_Version == version) & (demand.CO_Demand_Measure == DEMAND)]
        p = demand[(demand.CO_Version == version) & (demand.CO_Demand_Measure == PROV)]
        res["inventory"][version] = {
            "demand": len(d),
            "provenance": len(p),
            "expected_demand": exp_d,
            "expected_provenance": exp_p,
        }
        total_d += len(d)
        total_p += len(p)
        add(f"{version}: demand cells = {exp_d}", len(d) == exp_d, f"found {len(d)}")
        add(f"{version}: provenance cells = {exp_p}", len(p) == exp_p, f"found {len(p)}")
        key = lambda f: set(zip(f.CO_Card_Type, f.CO_Time, strict=True))  # noqa: E731
        add(
            f"{version}: provenance coordinates match demand coordinates",
            key(d) == key(p),
            f"{len(key(p) - key(d))} labels without a prediction, "
            f"{len(key(d) - key(p))} predictions without a label",
        )
        if len(p):
            codes = sorted(p.Value.unique().tolist())
            add(f"{version}: provenance code is 3", codes == [3.0], f"codes {codes}")
        add(f"{version}: no zero or negative demand", bool((d.Value > 0).all()), "")
    drv = drivers[drivers.CO_Version == "Univariate Forecast"]
    res["inventory"]["Drivers / Univariate Forecast"] = {
        "demand": len(drv),
        "expected_demand": 1152,
    }
    total_d += len(drv)
    add("Drivers Univariate Forecast = 1,152", len(drv) == 1152, f"found {len(drv)}")
    add("Total predictions = 2,592", total_d == 2592, f"found {total_d}")
    add("Total provenance = 1,440", total_p == 1440, f"found {total_p}")
    add("Driver forecasts non-negative", bool((drv.Value > 0).all()), "")

    # Historical Actual preserved exactly
    ha = vol(demand, "Historical Actual")
    ref = pd.DataFrame(history)
    add(
        "Historical Actual demand equals source CSV",
        ha.shape == ref.shape and float((ha - ref).abs().max().max()) == 0.0,
        f"max abs diff {float((ha - ref).abs().max().max()):.6f}",
    )
    # nothing in Approved Forecast / Manual Plan / Test Fixture, nothing outside windows
    versions = set(demand.CO_Version)
    stray = versions - set(EXPECTED) - {"Historical Actual", "Seasonal Naive Benchmark"}
    stray -= {"Approved Forecast"}  # populated on purpose in Phase 5, checked on the next line
    approved = int((demand.CO_Version == "Approved Forecast").sum())
    add(
        "Approved Forecast holds only the Phase 5 copy (768 cells)",
        approved in (0, APPROVED_FORECAST_CELLS),
        f"found {approved}",
    )
    add("No cells in unexpected versions", not stray, f"unexpected {sorted(stray)}")
    for version in HORIZON:
        m = set(demand[demand.CO_Version == version].CO_Time)
        add(f"{version}: only 2025-01..2032-12", min(m) >= "2025-01" and max(m) <= "2032-12", "")
    for version in ("Backtest Univariate", "Backtest Multivariate", "Seasonal Naive Benchmark"):
        m = set(demand[demand.CO_Version == version].CO_Time)
        add(f"{version}: only 2022-01..2024-12", min(m) >= "2022-01" and max(m) <= "2024-12", "")
    # CO_Driver_Combined consistent with its sources
    idx = ["CO_Card_Type", "CO_Demand_Driver", "CO_Time"]
    g = lambda v: drivers[drivers.CO_Version == v].set_index(idx).Value  # noqa: E731
    src = pd.concat([g("Historical Actual"), g("Univariate Forecast")])
    comb = g("CO_Driver_Combined")
    diff = (
        float((comb - src.reindex(comb.index)).abs().max()) if len(comb) == len(src) else math.nan
    )
    add(
        "CO_Driver_Combined = history + univariate driver forecast",
        diff < 1e-6,
        f"max diff {diff:.2e}",
    )
    # Leakage: the project treats a backtest as leaked only when forecasts equal actuals everywhere
    # (forecasting.detect_leakage). Isolated near-matches are listed, and fail only above 10%.
    for version in ("Backtest Univariate", "Backtest Multivariate"):
        f = vol(demand, version)
        a = ha.loc[f.index]
        close = (f - a).abs() < 0.5
        n_close, n_all = int(close.sum().sum()), int(close.size)
        where = [f"{c} {m}" for m in close.index for c in close.columns if close.loc[m, c]]
        add(
            f"{version}: no leakage (holdout predictions are not the actuals)",
            n_close / n_all < 0.10,
            f"{n_close} of {n_all} within 0.5 cards of the actual {where}",
        )
    for version in HORIZON:
        f = vol(demand, version)
        for card in f.columns:
            if f[card].nunique() == 1:
                add(f"{version}/{card}: not a flat line", False, "constant forecast")
    res["fingerprints"] = fingerprints(demand, drivers)
    res["total_predictions"] = total_d
    res["total_provenance"] = total_p
    return res


def fingerprints(demand: pd.DataFrame, drivers: pd.DataFrame) -> dict[str, dict]:
    """SHA-256 of each version/measure slice (values to 6 dp): a baseline for later diffs."""
    out: dict[str, dict] = {}
    for cube, frame, keys in (
        ("CO_Card_Demand", demand, ["CO_Version", "CO_Demand_Measure"]),
        ("CO_Demand_Drivers", drivers, ["CO_Version"]),
    ):
        for key, part in frame.groupby(keys):
            name = f"{cube} / " + " / ".join(key if isinstance(key, tuple) else (key,))
            part = part.sort_values([c for c in part.columns if c != "Value"])
            text = "\n".join(
                "|".join(str(v) for v in row[:-1]) + f"|{row[-1]:.6f}"
                for row in part.itertuples(index=False)
            )
            out[name] = {
                "cells": len(part),
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
            }
    return out


def metrics_for(rows: list[tuple[float, float, float]]) -> dict[str, float]:
    """rows: (actual, forecast, scale). Positive bias = forecast too high."""
    a = np.array([r[0] for r in rows])
    f = np.array([r[1] for r in rows])
    s = np.array([r[2] for r in rows])
    e = f - a
    return {
        "n": len(rows),
        "MAE": float(np.mean(np.abs(e))),
        "RMSE": float(np.sqrt(np.mean(e**2))),
        "MAPE": float(100 * np.mean(np.abs(e) / np.abs(a))),
        "sMAPE": float(100 * np.mean(2 * np.abs(e) / (np.abs(a) + np.abs(f)))),
        "MASE": float(np.mean(np.abs(e) / s)),
        "Bias": float(np.mean(e)),
        "BiasPct": float(100 * np.sum(e) / np.sum(a)),
    }


def comparative(demand: pd.DataFrame, history: dict[str, pd.Series]) -> pd.DataFrame:
    cfg = load_forecast_config()
    months = list(next(iter(history.values())).index)
    origins = build_origins(months, cfg)
    stored = {v: vol(demand, v) for v in ("Backtest Univariate", "Backtest Multivariate")}
    out = []
    for card, series in history.items():
        values = [float(v) for v in series.tolist()]
        for method, version in METHODS.items():
            pooled: list[tuple[float, float, float]] = []
            for i, origin in enumerate(origins, start=1):
                train = values[: origin.train_months]
                scale = seasonal_scale(train, cfg.seasonal_period)  # training data only
                naive = seasonal_naive(train, len(origin.holdout), cfg.seasonal_period)
                rows = []
                for h, month in enumerate(origin.holdout):
                    actual = values[months.index(month)]
                    fc = naive[h] if version is None else float(stored[version].loc[month, card])
                    rows.append((actual, fc, scale))
                pooled += rows
                out.append(
                    {"card": card, "method": method, "origin": f"{i} ({origin.holdout[0][:4]})"}
                    | metrics_for(rows)
                )
            out.append({"card": card, "method": method, "origin": "Pooled"} | metrics_for(pooled))
    frame = pd.DataFrame(out)
    base = frame[frame.method == "Seasonal Naive"].set_index(["card", "origin"])
    for m in ("MAE", "RMSE", "sMAPE", "MASE"):
        frame[f"{m}_vs_naive_pct"] = [
            100 * (r[m] - base.loc[(r.card, r.origin), m]) / base.loc[(r.card, r.origin), m]
            for _, r in frame.iterrows()
        ]
    return frame


def horizon_profiles(demand: pd.DataFrame, history: dict[str, pd.Series]) -> pd.DataFrame:
    rows = []
    for card, series in history.items():
        last = series.iloc[-12:]
        peak = series.max()
        for version in HORIZON:
            f = vol(demand, version)[card]
            yearly = f.groupby(f.index.str[:4]).sum()
            by_year = {f"Y{y}": round(float(v)) for y, v in yearly.items()}
            y1, y8 = yearly.iloc[0], yearly.iloc[-1]
            rows.append(
                {
                    "card": card,
                    "version": version,
                    "hist_2024_total": round(float(last.sum())),
                    "hist_max_month": round(float(peak)),
                    "min_month": round(float(f.min())),
                    "max_month": round(float(f.max())),
                    "last_month": round(float(f.iloc[-1])),
                    "Y2025_total": by_year["Y2025"],
                    "Y2032_total": by_year["Y2032"],
                    "CAGR_2025_2032_pct": round(100 * ((y8 / y1) ** (1 / 7) - 1), 2),
                    "growth_2024_to_2025_pct": round(100 * (y1 / last.sum() - 1), 2),
                    "max_vs_hist_max_pct": round(100 * (f.max() / peak - 1), 1),
                    "months_above_hist_max": int((f > peak).sum()),
                    "seasonal_amplitude_pct": round(
                        100
                        * float(
                            (
                                f.groupby(f.index.str[5:]).mean().max()
                                / f.groupby(f.index.str[5:]).mean().min()
                            )
                            - 1
                        ),
                        1,
                    ),
                    "yearly_totals": by_year,
                }
            )
    return pd.DataFrame(rows)


def _fmt(x: float, digits: int = 0) -> str:
    return f"{x:,.{digits}f}"


def markdown_tables(comp: pd.DataFrame, prof: pd.DataFrame) -> str:
    """Per-card comparative tables (every origin and pooled) and horizon profiles."""
    lines = [
        "Bias is forecast minus actual (positive = over-forecast). 'vs naive' is the percentage",
        "change relative to the seasonal naive benchmark on the same origin: positive = worse.",
        "",
    ]
    for card in comp.card.unique():
        lines += [
            f"#### {card}",
            "",
            "| Method | Origin | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % "
            "| MAE vs naive | RMSE vs naive | sMAPE vs naive | MASE vs naive |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in comp[comp.card == card].itertuples():
            vs = (
                ["-"] * 4
                if r.method == "Seasonal Naive"
                else [
                    f"{v:+.1f}%"
                    for v in (
                        r.MAE_vs_naive_pct,
                        r.RMSE_vs_naive_pct,
                        r.sMAPE_vs_naive_pct,
                        r.MASE_vs_naive_pct,
                    )
                ]
            )
            origin = f"**{r.origin}**" if r.origin == "Pooled" else r.origin
            lines.append(
                f"| {r.method} | {origin} | {_fmt(r.MAE, 1 if r.MAE < 1000 else 0)} "
                f"| {_fmt(r.RMSE, 1 if r.RMSE < 1000 else 0)} | {r.MAPE:.2f} | {r.sMAPE:.2f} "
                f"| {r.MASE:.2f} | {_fmt(r.Bias, 1 if abs(r.Bias) < 1000 else 0)} "
                f"| {r.BiasPct:+.1f} | " + " | ".join(vs) + " |"
            )
        lines.append("")
    lines += [
        "#### Horizon profiles, 2025-01 to 2032-12",
        "",
        "| Card | Version | 2024 actual | 2025 | 2028 | 2032 | CAGR 2025-32 % | Min month "
        "| Max month | Max vs history max | Months above history max | Seasonal amplitude % |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in prof.itertuples():
        y = r.yearly_totals
        lines.append(
            f"| {r.card} | {r.version} | {_fmt(r.hist_2024_total)} | {_fmt(y['Y2025'])} "
            f"| {_fmt(y['Y2028'])} | {_fmt(y['Y2032'])} | {r.CAGR_2025_2032_pct:+.2f} "
            f"| {_fmt(r.min_month)} | {_fmt(r.max_month)} "
            f"| {r.max_vs_hist_max_pct:+.1f}% | {r.months_above_hist_max} "
            f"| {r.seasonal_amplitude_pct:.1f} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offline", action="store_true", help="reuse saved snapshots, no server call")
    args = ap.parse_args()
    if not args.offline:
        snapshot()
    demand, drivers = load()
    history = load_history_series()

    audit = integrity(demand, drivers, history)
    print("\n== Integrity audit ==")
    for v, c in audit["inventory"].items():
        print(f"  {v:<34} {c}")
    failed = [c for c in audit["checks"] if not c["pass"]]
    for c in audit["checks"]:
        print(f"  [{'PASS' if c['pass'] else 'FAIL'}] {c['check']}  {c['detail']}")
    print(f"\n  {len(audit['checks']) - len(failed)} pass, {len(failed)} fail")

    comp = comparative(demand, history)
    prof = horizon_profiles(demand, history)
    OUT.mkdir(parents=True, exist_ok=True)
    comp.round(4).to_csv(OUT / "comparative_backtest.csv", index=False)
    prof.drop(columns="yearly_totals").to_csv(OUT / "horizon_profiles.csv", index=False)
    (OUT / "comparative_backtest.md").write_text(markdown_tables(comp, prof), encoding="utf-8")
    (OUT / "integrity_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    pd.set_option("display.width", 250, "display.max_columns", 40, "display.max_rows", 500)
    print("\n== Comparative backtest (pooled) ==")
    cols = ["card", "method", "n", "MAE", "RMSE", "MAPE", "sMAPE", "MASE", "Bias", "BiasPct"]
    print(comp[comp.origin == "Pooled"][cols].round(2).to_string(index=False))
    print("\n== Horizon profiles ==")
    print(prof.drop(columns="yearly_totals").to_string(index=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
