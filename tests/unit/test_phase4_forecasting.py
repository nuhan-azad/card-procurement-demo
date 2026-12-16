"""Phase 4: backtest layout, metrics, benchmark, API client and view definitions (no network)."""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import pytest

from co_pa import forecast_api, forecast_io
from co_pa.config import Settings
from co_pa.deploy_safety import check_write_allowed
from co_pa.errors import ConfigError, DeploymentBlockedError
from co_pa.forecast_views import build_views
from co_pa.forecasting import (
    BENCHMARK_PROVENANCE_CODE,
    ForecastConfig,
    Point,
    benchmark_cells,
    build_origins,
    build_points,
    detect_leakage,
    horizon_report,
    load_forecast_config,
    load_history_series,
    metrics,
    month_label,
    seasonal_naive,
    seasonal_scale,
)
from co_pa.model_defs import load_model

ROOT = Path(__file__).resolve().parents[2]
MONTHS = [month_label(2019 * 12 + i) for i in range(72)]
CFG = ForecastConfig(12, 12, ("2021-12", "2022-12", "2023-12"), {})


def series(values=None) -> pd.Series:
    values = values or [100.0 + (i % 12) * 10 + i for i in range(72)]
    return pd.Series(values, index=MONTHS)


# ---- layout ---------------------------------------------------------------------------------


def test_origins_are_inside_history_and_holdouts_are_disjoint():
    origins = build_origins(MONTHS, CFG)
    assert [o.train_months for o in origins] == [36, 48, 60]
    flat = [m for o in origins for m in o.holdout]
    assert len(flat) == len(set(flat)) == 36
    assert flat[0] == "2022-01" and flat[-1] == "2024-12"
    assert all(m in MONTHS for m in flat)


def test_training_never_includes_its_own_holdout():
    for o in build_origins(MONTHS, CFG):
        assert MONTHS.index(o.holdout[0]) == o.train_months


def test_origin_without_two_cycles_or_enough_holdout_is_rejected():
    with pytest.raises(ConfigError):
        build_origins(MONTHS, ForecastConfig(12, 12, ("2019-12",), {}))
    with pytest.raises(ConfigError):
        build_origins(MONTHS, ForecastConfig(12, 12, ("2024-06",), {}))
    with pytest.raises(ConfigError):
        build_origins(MONTHS, ForecastConfig(12, 12, ("2030-01",), {}))


def test_overlapping_holdouts_are_rejected():
    with pytest.raises(ConfigError):
        build_origins(MONTHS, ForecastConfig(12, 12, ("2021-12", "2022-06"), {}))


def test_config_file_is_valid():
    cfg = load_forecast_config()
    assert cfg.seasonal_period == 12 and cfg.holdout_months == 12
    assert len(build_origins(MONTHS, cfg)) == len(cfg.origins)


def test_history_has_no_gaps_for_every_card():
    data = load_history_series()
    assert len(data) == 4
    assert all(len(s) == 72 for s in data.values())


# ---- benchmark and metrics --------------------------------------------------------------------


def test_seasonal_naive_repeats_last_cycle():
    assert seasonal_naive([1, 2, 3, 4, 5, 6], 5, 3) == [4, 5, 6, 4, 5]
    with pytest.raises(ValueError):
        seasonal_naive([1, 2], 3, 3)


def test_benchmark_uses_only_training_data():
    s = series()
    origins = build_origins(MONTHS, CFG)
    points = build_points(s, origins, 12)
    assert points is not None
    # Changing a holdout actual must not change that origin's forecast.
    changed = s.copy()
    changed.iloc[36] = 99999.0
    again = build_points(changed, origins, 12)
    assert [p.forecast for p in again[:12]] == [p.forecast for p in points[:12]]
    assert again[0].actual != points[0].actual


def test_scale_is_mean_absolute_seasonal_difference():
    assert seasonal_scale([1.0, 2.0, 3.0, 5.0, 4.0, 9.0], 3) == pytest.approx((4 + 2 + 6) / 3)


def test_metrics_known_values():
    pts = [Point("m1", 100.0, 110.0, 5.0, 36), Point("m2", 200.0, 180.0, 5.0, 36)]
    m = metrics(pts)
    assert m["MAE"] == 15 and m["Bias"] == -5
    assert m["RMSE"] == pytest.approx(math.sqrt((100 + 400) / 2))
    assert m["MASE"] == pytest.approx(3.0)
    assert m["sMAPE"] == pytest.approx(100 * (2 * 10 / 210 + 2 * 20 / 380) / 2)
    assert m["Holdout Months"] == 2 and m["Training Months"] == 36


def test_perfect_forecast_scores_zero_and_is_flagged_as_suspect():
    pts = [Point("m", 50.0, 50.0, 4.0, 36)] * 3
    assert metrics(pts)["MAE"] == 0 and detect_leakage(pts)
    assert not detect_leakage([Point("m", 50.0, 80.0, 4.0, 36)])


def test_missing_forecast_month_is_never_scored_as_partial():
    s = series()
    origins = build_origins(MONTHS, CFG)
    partial = {m: 1.0 for o in origins for m in o.holdout[:-1]}
    assert build_points(s, origins, 12, partial) is None
    full = {m: 1.0 for o in origins for m in o.holdout}
    assert len(build_points(s, origins, 12, full)) == 36


def test_benchmark_cells_are_labelled_and_never_touch_history():
    data = {"PVC Plastic": series()}
    cells = benchmark_cells("Seasonal Naive Benchmark", data, build_origins(MONTHS, CFG), 12)
    assert len(cells) == 36 * 2
    assert all(c[0][0] == "Seasonal Naive Benchmark" for c in cells)
    assert all(c[0][2] >= "2022-01" for c in cells)
    prov = [v for c, v in cells if c[3] == "Provenance Code"]
    assert prov and set(prov) == {BENCHMARK_PROVENANCE_CODE}


def test_horizon_report_counts_gaps_negatives_and_widening():
    months = [month_label(2025 * 12 + i) for i in range(24)]
    fc = {m: 100.0 for m in months}
    fc[months[3]] = None
    fc[months[4]] = -5.0
    lo = {m: 90.0 for m in months[:12]} | {m: 50.0 for m in months[12:]}
    hi = {m: 110.0 for m in months[:12]} | {m: 150.0 for m in months[12:]}
    hi[months[5]] = 90.0  # forecast above its upper bound
    rep = horizon_report(months, fc, lo, hi)
    assert rep["present"] == 23 and rep["negative"] == 1 and rep["bound_violations"] >= 1
    assert rep["width_last_year"] > rep["width_first_year"]


# ---- model, views and API ---------------------------------------------------------------------


def test_new_version_exists_in_the_model_and_docs():
    model = load_model()
    versions = model.dimensions["CO_Version"].leaves
    assert "Univariate Outlier Adjusted" in versions
    assert "CO_Driver_Combined" in versions
    doc = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "Univariate Outlier Adjusted" in doc
    assert "CO_Driver_Combined" in doc


def test_views_only_read_existing_members_and_are_prefixed():
    model = load_model()
    origins = build_origins(MONTHS, CFG)
    horizon = [m for m in model.dimensions["CO_Time"].leaves if m not in MONTHS]
    views = build_views(MONTHS, horizon, origins)
    versions = set(model.dimensions["CO_Version"].leaves)
    assert len(horizon) == 96
    for v in views:
        assert v.name.startswith("CO_Fcst_") and v.cube in model.cubes
        assert v.mdx.count("[") == v.mdx.count("]")
    horizon_views = [v for v in views if "_Horizon" in v.name]
    assert len(horizon_views) == 3
    for name in ("Historical Actual", "Univariate Forecast", "Univariate Outlier Adjusted"):
        assert name in versions
        assert any(f"[{name}]" in v.mdx for v in views)


def test_view_writer_refuses_foreign_view_names(monkeypatch):
    from co_pa.forecast_views import ViewDef

    with pytest.raises(ValueError):
        forecast_io.ensure_views(object(), [ViewDef("CO_Card_Demand", "Other", "SELECT", "x")])


def settings(approved: str | None = None) -> Settings:
    from co_pa.config import Secret

    return Settings(
        base_url="https://eu-central-1.planninganalytics.saas.ibm.com/api/TENANT1/v0/tm1/PA101/",
        database="PA101",
        user="apikey",
        api_key=Secret("k" * 30),
        approved_target_database=approved,
    )


def test_predict_root_is_built_from_the_tenant():
    assert forecast_api.predict_root(settings()).endswith("/api/TENANT1/v0/predict/api/v1")
    assert forecast_api.predict_root(settings()).startswith("https://")


def test_baseline_id_is_validated():
    assert forecast_api.check_baseline_id("abc-123_DEF")
    for bad in ("", "a b c d e f", "../etc/passwd", "x" * 80, "ab"):
        with pytest.raises(ConfigError):
            forecast_api.check_baseline_id(bad)


def test_run_and_reset_are_dry_by_default_and_gated():
    assert forecast_api.run_baseline(settings(), "abc-123", "s", "e") is None
    assert forecast_api.reset_baseline(settings(), "abc-123") is None
    with pytest.raises(DeploymentBlockedError):
        forecast_api.run_baseline(settings(), "abc-123", "s", "e", dry_run=False)
    with pytest.raises(DeploymentBlockedError):
        forecast_api.reset_baseline(settings("OTHER"), "abc-123", dry_run=False)
    check_write_allowed(settings("PA101"), dry_run=False)


def test_service_error_inside_a_400_response_is_classified():
    err = forecast_api.api_error(
        forecast_api.ApiResult(400, {"error": {"code": 404, "message": "Asset not exist"}})
    )
    assert err is not None and "No baseline" in err.message
    assert forecast_api.api_error(forecast_api.ApiResult(200, {"status": "ok"})) is None


def test_api_uses_verified_tls_and_basic_apikey_auth(monkeypatch):
    seen = {}

    class Resp:
        status_code = 200
        text = "{}"

        def json(self):
            return {}

    def fake(method, url, **kw):
        seen.update(method=method, url=url, **kw)
        return Resp()

    monkeypatch.setattr(forecast_api.requests, "request", fake)
    forecast_api.baseline_status(settings(), "abc-123")
    assert seen["verify"] is True and seen["auth"][0] == "apikey" and seen["timeout"] > 0
    assert seen["method"] == "GET" and seen["url"].endswith("/BaselineStatus/abc-123")
