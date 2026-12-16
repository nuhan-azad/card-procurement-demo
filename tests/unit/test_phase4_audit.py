"""Phase 4 final audit script: metric definitions must match the project's own (no network)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from co_pa.forecasting import Point, metrics

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("audit_phase4", ROOT / "scripts" / "audit_phase4.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


def test_audit_metrics_match_project_definitions():
    rows = [(100.0, 110.0, 8.0), (200.0, 180.0, 8.0), (50.0, 55.0, 8.0), (400.0, 390.0, 8.0)]
    ours = audit.metrics_for(rows)
    theirs = metrics([Point("m", a, f, s, 36) for a, f, s in rows])
    for name in ("MAE", "RMSE", "sMAPE", "MASE", "Bias"):
        assert ours[name] == pytest.approx(theirs[name])


def test_bias_sign_is_forecast_minus_actual():
    assert audit.metrics_for([(100.0, 120.0, 1.0)])["Bias"] == pytest.approx(20.0)
    assert audit.metrics_for([(100.0, 80.0, 1.0)])["Bias"] == pytest.approx(-20.0)


def test_mape_and_pct_bias():
    out = audit.metrics_for([(100.0, 110.0, 1.0), (200.0, 180.0, 1.0)])
    assert out["MAPE"] == pytest.approx(10.0)
    assert out["BiasPct"] == pytest.approx(100 * (10 - 20) / 300)
