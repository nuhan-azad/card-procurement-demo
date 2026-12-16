"""Phase 2 tests: pricing fixtures, history loading, profiling, synthetic generation, quality."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pandas as pd
import pytest

from co_pa import history as hist
from co_pa import pricing, profiling, quality, synthetic

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "pricing_expected.json"


@pytest.fixture(scope="module")
def cfg():
    return synthetic.load_config(ROOT / "config" / "synthetic.yaml")


@pytest.fixture(scope="module")
def history():
    return hist.load_history(ROOT / "data/historical" / hist.HISTORY_FILE)


@pytest.fixture(scope="module")
def reasons():
    return hist.load_reasons(ROOT / "data/historical" / hist.REASONS_FILE)


@pytest.fixture(scope="module")
def tiers():
    return pricing.load_tiers(ROOT / "data/reference" / hist.PRICING_FILE)


# ---- pricing -------------------------------------------------------------------------------


def test_pricing_fixture_cases(tiers):
    cases = json.loads(FIXTURE.read_text())["cases"]
    for c in cases:
        vol = c["annual_volume"]
        assert pricing.tier_index(tiers, c["supplier"], c["card"], vol) == c["tier"], c
        price = pricing.unit_price(tiers, c["supplier"], c["card"], vol)
        assert price == pytest.approx(c["unit_price"]), c
        assert price * vol == pytest.approx(c["annual_cost"], abs=0.01), c


def test_all_units_not_incremental(tiers):
    ref = json.loads(FIXTURE.read_text())["all_units_vs_incremental"]
    price = pricing.unit_price(tiers, ref["supplier"], ref["card"], ref["annual_volume"])
    assert price * ref["annual_volume"] == pytest.approx(ref["all_units_cost"])


def test_price_never_rises_with_volume(tiers):
    for (supplier, card), _ in tiers.groupby(["supplier", "card"]):
        volumes = range(0, 20_000_001, 250_000)
        prices = [pricing.unit_price(tiers, supplier, card, v) for v in volumes]
        assert prices == sorted(prices, reverse=True)


def test_negative_volume_rejected(tiers):
    with pytest.raises(ValueError):
        pricing.unit_price(tiers, "Supplier A", "PVC Plastic", -1)


def test_unknown_supplier_rejected(tiers):
    with pytest.raises(KeyError):
        pricing.unit_price(tiers, "Supplier Z", "PVC Plastic", 10)


# ---- history -------------------------------------------------------------------------------


def test_history_shape_and_cards(history, cfg):
    assert len(history) == 288
    assert sorted(history["card"].unique()) == sorted(cfg["cards"])
    assert history["month"].min() == pd.Timestamp("2019-01-01")
    assert history["month"].max() == pd.Timestamp("2024-12-01")


def test_history_spot_values_parsed_with_thousands_separator(history):
    row = history[(history["card"] == "PVC Plastic") & (history["month"] == "2019-01-01")]
    assert int(row["volume"].iloc[0]) == 509_833


def test_no_demand_after_history_end(history, reasons, cfg):
    assert quality.check_history(history, cfg["cards"], "2019-01", "2024-12") == []
    assert quality.check_reasons(history, reasons) == []


def test_reasons_sum_to_volume(history, reasons):
    result = profiling.reasons_reconcile(history, reasons)
    assert result["rows_mismatched"] == 0
    assert result["rows_checked"] == 288


def test_driver_history_excludes_other(reasons, cfg):
    drivers = hist.build_driver_history(reasons, cfg["driver_reasons"])
    assert set(drivers["Demand Driver"]) == set(cfg["driver_reasons"])
    assert (drivers["Data Origin"] == "user_supplied").all()


def test_history_check_flags_missing_month(history, cfg):
    broken = history.drop(history.index[5])
    problems = quality.check_history(broken, cfg["cards"], "2019-01", "2024-12")
    assert any("missing 1 months" in p for p in problems)


def test_history_check_flags_future_month(history, cfg):
    extra = pd.DataFrame(
        [{"card": "PVC Plastic", "month": pd.Timestamp("2025-01-01"), "volume": 1}]
    )
    problems = quality.check_history(
        pd.concat([history, extra]), cfg["cards"], "2019-01", "2024-12"
    )
    assert any("after the history end" in p for p in problems)


# ---- profiling (synthetic series with known answers) -----------------------------------------


def _series(values, start="2019-01"):
    idx = pd.date_range(start, periods=len(values), freq="MS")
    return pd.Series(values, index=idx)


def test_clipping_detects_repeated_ceiling():
    s = _series([10, 20, 400, 30, 400, 15, 22, 19, 21, 18, 17, 400])
    flags = profiling.clipping_flags(s)
    assert flags["max"] == 400 and flags["max_repeats"] == 3 and flags["possible_ceiling"]


def test_clipping_no_flag_when_unique_extremes():
    s = _series([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21])
    flags = profiling.clipping_flags(s)
    assert not flags["possible_ceiling"] and not flags["possible_floor"]


def test_repetition_share():
    assert profiling.repetition_share(_series([1, 1, 2, 3])) == pytest.approx(0.5)


def test_flat_series_has_zero_seasonality():
    s = _series([100] * 24)
    assert profiling.seasonality_strength(s) == pytest.approx(0.0)


def test_outlier_found_in_seasonal_series():
    base = [100, 105, 110, 108, 104, 100, 98, 102, 106, 109, 111, 107]
    values = base * 4
    values[30] = 400
    flagged = profiling.robust_outliers(_series(values))
    assert [f["value"] for f in flagged] == [400]


def test_tier_coverage_flags_volume_above_top_tier(tiers):
    rows = profiling.tier_coverage(tiers, {"PVC Plastic": 20_000_000})
    pvc_a = next(r for r in rows if r["supplier"] == "Supplier A" and r["card"] == "PVC Plastic")
    assert pvc_a["full_volume_reaches_top_tier"] is True


# ---- synthetic generation --------------------------------------------------------------------


@pytest.fixture(scope="module")
def sets(cfg, history, tiers):
    return synthetic.generate_all(cfg, history, tiers)


def test_generation_is_deterministic(cfg, history, tiers, sets):
    again = synthetic.generate_all(cfg, history, tiers)
    for name, df in sets.items():
        pd.testing.assert_frame_equal(df, again[name])


def test_different_seed_changes_output(cfg, history, tiers, sets):
    other = copy.deepcopy(cfg)
    other["seed"] = cfg["seed"] + 1
    changed = synthetic.generate_all(other, history, tiers)
    assert not changed["supplier_parameters"].equals(sets["supplier_parameters"])


def test_all_rows_labelled_synthetic_and_quality_passes(sets, cfg):
    assert quality.check_synthetic(sets, cfg) == []


def test_supplier_parameters_cover_every_supplier_and_card(sets, cfg):
    sp = sets["supplier_parameters"]
    assert len(sp) == len(cfg["cards"]) * len(cfg["suppliers"])
    assert set(zip(sp["Supplier"], sp["Card Type"], strict=True)) == {
        (s, c) for s in cfg["suppliers"] for c in cfg["cards"]
    }


def test_capacity_covers_reference_peak_demand(sets, history, cfg):
    levels = synthetic.reference_levels(history, cfg)
    sp = sets["supplier_parameters"]
    for card in cfg["cards"]:
        cap = sp.loc[sp["Card Type"] == card, "Monthly Capacity"].max()
        assert cap >= levels.loc[card, "peak_monthly"]


def test_scheduled_receipts_only_inside_horizon_and_lead_time_window(sets, cfg):
    rec = sets["scheduled_receipts"]
    sp = sets["supplier_parameters"].set_index(["Supplier", "Card Type"])
    start = pd.Period(cfg["horizon_start"], freq="M")
    for _, row in rec.iterrows():
        lead = int(sp.loc[(row["Supplier"], row["Card Type"]), "Lead Time Months"])
        offset = (pd.Period(row["Month"], freq="M") - start).n
        assert 0 <= offset < lead - 1


def test_scenario_multipliers_match_config(sets):
    sc = sets["scenario_assumptions"]
    mult = sc.groupby("Demand Scenario")["Demand Multiplier"].first().to_dict()
    assert mult == {"Base": 1.0, "Upside": 1.15, "Downside": 0.85}


def test_no_storage_cost_column(sets):
    assert not any("storage" in c.lower() for c in sets["inventory_parameters"].columns)


def test_config_rejects_infeasible_shares(cfg):
    bad = copy.deepcopy(cfg)
    bad["suppliers"]["Supplier A"]["max_share"] = 0.4
    bad["suppliers"]["Supplier B"]["max_share"] = 0.4
    with pytest.raises(ValueError):
        synthetic.validate_config(bad)


def test_config_rejects_missing_lead_time(cfg):
    bad = copy.deepcopy(cfg)
    del bad["lead_time_months"]["Supplier A"]["PVC Plastic"]
    with pytest.raises(ValueError):
        synthetic.validate_config(bad)


def test_quality_flags_unlabelled_rows(sets, cfg):
    broken = {k: v.copy() for k, v in sets.items()}
    broken["supplier_parameters"].loc[0, "Data Origin"] = "user_supplied"
    assert any("not labelled synthetic" in p for p in quality.check_synthetic(broken, cfg))


# ---- raw inputs remain untouched ---------------------------------------------------------------


def test_raw_copies_match_originals():
    import hashlib

    pairs = [
        (
            "Final CSV Files/Card_Issuance_History_TM1_Ready.csv",
            "data/historical/Card_Issuance_History_TM1_Ready.csv",
        ),
        (
            "Final CSV Files/Issuance_Reasons_Corrected.csv",
            "data/historical/Issuance_Reasons_Corrected.csv",
        ),
        ("Final CSV Files/Supplier_Pricing Final.csv", "data/reference/Supplier_Pricing_Final.csv"),
    ]
    for original, copy_path in pairs:
        a = hashlib.sha256((ROOT / original).read_bytes()).hexdigest()
        b = hashlib.sha256((ROOT / copy_path).read_bytes()).hexdigest()
        assert a == b, copy_path


# ---- pandemic overlay ------------------------------------------------------------------------

from co_pa import overlay  # noqa: E402


def _mini_reasons(months, volume=1000):
    rows = []
    for card in ("PVC Plastic", "18g Titanium"):
        for reason in ("New Account", "Renewal", "Replacement", "Other"):
            for m in months:
                rows.append(
                    {"card": card, "reason": reason, "month": pd.Timestamp(m), "volume": volume}
                )
    return pd.DataFrame(rows)


def _mini_cfg():
    return {
        "cards": ["PVC Plastic", "18g Titanium"],
        "driver_reasons": ["New Account", "Renewal", "Replacement"],
        "history_start": "2019-01",
        "history_end": "2024-12",
        "pandemic_overlay": {
            "enabled": True,
            "curve": {"2020-04": 0.70, "2020-05": 0.80},
            "reason_sensitivity": {
                "New Account": 1.3,
                "Renewal": 0.7,
                "Replacement": 1.0,
                "Other": 1.0,
            },
            "card_sensitivity": {"PVC Plastic": 1.0, "18g Titanium": 0.5},
        },
    }


def test_overlay_multiplier_matches_hand_calculation():
    # multiplier = 1 - reason_sens * card_sens * (1 - curve)
    months = ["2020-03-01", "2020-04-01", "2020-05-01"]
    out = overlay.apply_pandemic_overlay(_mini_reasons(months), _mini_cfg())

    def mult(card, reason, month):
        row = out[(out.card == card) & (out.reason == reason) & (out.month == month)]
        return float(row["multiplier"].iloc[0])

    assert mult("PVC Plastic", "New Account", "2020-04-01") == pytest.approx(1 - 1.3 * 0.30)
    assert mult("PVC Plastic", "Renewal", "2020-04-01") == pytest.approx(1 - 0.7 * 0.30)
    assert mult("18g Titanium", "Replacement", "2020-05-01") == pytest.approx(1 - 0.5 * 0.20)
    assert mult("PVC Plastic", "New Account", "2020-03-01") == 1.0  # month not in the curve
    row = out[(out.card == "PVC Plastic") & (out.reason == "New Account")]
    assert int(row[row.month == "2020-04-01"]["volume"].iloc[0]) == 610


def test_overlay_disabled_returns_supplied_volumes():
    cfg = _mini_cfg()
    cfg["pandemic_overlay"]["enabled"] = False
    reasons = _mini_reasons(["2020-04-01"])
    out = overlay.apply_pandemic_overlay(reasons, cfg)
    assert (out["volume"] == reasons["volume"]).all() and (out["multiplier"] == 1.0).all()


def test_overlay_history_is_sum_of_reasons_and_reconciles():
    cfg = _mini_cfg()
    reasons = _mini_reasons(["2020-03-01", "2020-04-01", "2020-05-01"])
    hist_eff, reasons_eff = overlay.effective_data(
        reasons.groupby(["card", "month"], as_index=False)["volume"].sum(), reasons, cfg
    )
    total = reasons_eff.groupby(["card", "month"])["volume"].sum()
    base = hist_eff.set_index(["card", "month"])["volume"]
    assert (total == base).all()


def test_overlay_only_touches_configured_months_and_never_raises(cfg):
    reasons = hist.load_reasons(ROOT / "data/historical" / hist.REASONS_FILE)
    out = overlay.apply_pandemic_overlay(reasons, cfg)
    assert overlay.check_overlay(out, cfg) == []
    changed = out[out["volume"] != out["supplied_volume"]]
    assert set(changed["month"].dt.strftime("%Y-%m")) <= set(cfg["pandemic_overlay"]["curve"])
    assert (out["volume"] <= out["supplied_volume"]).all()


def test_overlay_check_flags_stray_month():
    cfg = _mini_cfg()
    out = overlay.apply_pandemic_overlay(_mini_reasons(["2020-04-01", "2021-01-01"]), cfg)
    out.loc[out["month"] == "2021-01-01", "volume"] -= 1
    assert any("outside the configured curve" in p for p in overlay.check_overlay(out, cfg))


def test_overlay_config_rejects_bad_values():
    for mutate in (
        lambda c: c["pandemic_overlay"]["curve"].update({"2025-03": 0.9}),  # after history end
        lambda c: c["pandemic_overlay"]["curve"].update({"2020-06": 1.2}),  # level above 1
        lambda c: c["pandemic_overlay"]["card_sensitivity"].pop("PVC Plastic"),
        lambda c: c["pandemic_overlay"]["reason_sensitivity"].update({"Renewal": -1}),
    ):
        bad = copy.deepcopy(_mini_cfg())
        mutate(bad)
        with pytest.raises(ValueError):
            overlay.validate_overlay_config(bad)


def test_overlay_produces_a_real_dip_in_every_card(cfg, history, reasons):
    hist_eff, _ = overlay.effective_data(history, reasons, cfg)
    for card in cfg["cards"]:
        before = profiling.pandemic_dip(hist.monthly_series(history, card))["change_pct"]
        s = hist_eff[hist_eff["card"] == card].set_index("month")["volume"]
        after = profiling.pandemic_dip(s)["change_pct"]
        assert after < before and after < -10, card


def test_overlay_applied_only_to_history_period_and_labelled(cfg, history, reasons):
    hist_eff, reasons_eff = overlay.effective_data(history, reasons, cfg)
    assert hist_eff["month"].max() == pd.Timestamp("2024-12-01")
    labels = overlay.label_reasons(reasons_eff)
    assert set(labels) == {overlay.SUPPLIED, overlay.OVERLAY}
    changed = reasons_eff.loc[labels == overlay.OVERLAY, "month"].dt.strftime("%Y-%m")
    assert set(changed) <= set(cfg["pandemic_overlay"]["curve"])


def test_audit_table_reconciles_to_total_change(cfg, history, reasons):
    hist_eff, reasons_eff = overlay.effective_data(history, reasons, cfg)
    audit = overlay.audit_table(reasons_eff)
    assert (audit["Data Origin"] == overlay.OVERLAY).all()
    assert audit["Delta"].sum() == int((hist_eff["volume"] - hist_eff["supplied_volume"]).sum())
    assert (audit["Overlaid Volume"] - audit["Supplied Volume"] == audit["Delta"]).all()


def test_generated_history_file_labels_overlay_rows():
    out = pd.read_csv(ROOT / "data/historical" / "history_normalised.csv")
    assert set(out["Data Origin"]) == {"user_supplied", "synthetic_overlay"}
    assert (
        out.loc[out["Data Origin"] == "synthetic_overlay", "Month"]
        .between("2020-03", "2020-10")
        .all()
    )
