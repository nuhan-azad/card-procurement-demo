# Phase 4 Final Validation and Phase 5 Readiness Report

Status: **read-only audit complete. Nothing was written to PA101 and nothing was deployed.** Approved Forecast is still empty and stays empty until you approve the selection in section 7.

Evidence files (all reproducible with `.venv/bin/python scripts/audit_phase4.py`, which only reads):

| File | Content |
|---|---|
| [`results/phase4_audit/audit_phase4_output.txt`](../results/phase4_audit/audit_phase4_output.txt) | Console output of the integrity audit and comparative report |
| [`results/phase4_audit/integrity_audit.json`](../results/phase4_audit/integrity_audit.json) | Every check, inventory counts, and SHA-256 fingerprint per version and measure |
| [`results/phase4_audit/comparative_backtest.csv`](../results/phase4_audit/comparative_backtest.csv) | All metrics, every origin and pooled |
| [`results/phase4_audit/horizon_profiles.csv`](../results/phase4_audit/horizon_profiles.csv) | Horizon profiles |
| `results/phase4_audit/CO_Card_Demand_snapshot.csv`, `CO_Demand_Drivers_snapshot.csv` | Full read of both forecast cubes, so every number below can be re-derived offline |
| `results/phase4_audit/validate_forecasts_output.txt`, `validate_model_output.txt` | Output of the existing validators |

## Executive summary

1. **One audit failure, and it is a real one.** `Multivariate Forecast` holds all 384 predictions but **0 of 384 provenance codes**. Every other expected item passes. Total predictions are 2,592 as expected. Total provenance is 1,056, not 1,440; the whole 384 gap is this version. Nothing mislabels a missing prediction. Fixing it is a gated write of 384 cells with the value 3, and I have not done it. See decision D1.
2. **No native methodology clearly beats the seasonal naive benchmark.** Over the pooled 36 holdout months, the only win is **Univariate on 18g Titanium** (MASE 1.36 vs 1.53, sMAPE 9.53% vs 10.90%, modest and from three origins). For 13g Metal and PVC Plastic both native methods are clearly worse. For 18g Metal both are worse, Univariate narrowly (RMSE +6%).
3. **The multivariate forecast adds no independent information.** The three drivers are a decomposition of the target (they sum to 94 to 97% of demand in every one of the 288 card-months, level R-squared 0.99). The ARIMAX output equals about 1.04 to 1.06 times the sum of the three driver forecasts in every month. The 99%+ preview accuracy is therefore an accounting identity, not predictive evidence. The same driver forecasts exceed the univariate demand forecast itself in 91 of 96 months for 18g Metal and 96 of 96 for 18g Titanium. The multivariate path inherits that, and reaches 46% (18g Metal) and 53% (18g Titanium) above the historical maximum.
4. **Recommended candidate, pending your approval:** Univariate Forecast for 13g Metal, 18g Metal and 18g Titanium. For PVC Plastic, Univariate Outlier Adjusted, conditional on a three-run PVC-only backtest. Multivariate is not recommended for any card.
5. **Phase 5 is not ready to run yet.** The structure is sound and rules compile. I found three blockers and seven further issues (section 8), the most important blocker being that **Approved Forecast would be used both to plan and as "realized" demand**, which hands the AI-Informed strategy perfect foresight. Separately, a closing-balance roll-up is not working on the server (quarter, year and total values for Ending Inventory are sums of months).

---

## 1. Final data integrity audit

### 1.1 Inventory

| Cube / Version | Predictions | Expected | Provenance | Expected | Result |
|---|---:|---:|---:|---:|---|
| CO_Card_Demand / Univariate Forecast | 384 | 384 | 384 | 384 | Pass |
| CO_Card_Demand / Univariate Outlier Adjusted | 384 | 384 | 384 | 384 | Pass |
| CO_Card_Demand / **Multivariate Forecast** | 384 | 384 | **0** | 384 | **Fail (provenance)** |
| CO_Card_Demand / Backtest Univariate | 144 | 144 | 144 | 144 | Pass |
| CO_Card_Demand / Backtest Multivariate | 144 | 144 | 144 | 144 | Pass |
| CO_Demand_Drivers / Univariate Forecast | 1,152 | 1,152 | n/a | n/a | Pass |
| **Total** | **2,592** | 2,592 | **1,056** | 1,440 | Provenance short by 384 |

`CO_Driver_Combined` holds 2,016 copied values (864 history + 1,152 forecast) and is not counted as new predictions.

Other populated versions, all as designed: Historical Actual 288 demand and 288 provenance (256 code 1, 32 code 2); Seasonal Naive Benchmark 144 and 144 (code 6); `CO_Forecast_Validation` 28 metric cells.

### 1.2 The twelve requested checks

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Full forecast and provenance completeness | **Fail for Multivariate provenance only** | Table above. All 12 horizon series have 96 of 96 months. |
| 2 | Provenance codes equal 3 | Pass where present | Univariate, Outlier Adjusted, both backtests: only code 3. Multivariate: none present. |
| 3 | No code labels a missing prediction | Pass | For all four versions that have codes, provenance coordinates equal demand coordinates exactly (0 orphan labels). |
| 4 | No negative or missing predictions | Pass | All 1,056 demand cells and all 1,152 driver cells are above zero; 96 of 96 months per series. |
| 5 | Flat forecasts, unrealistic growth | **Findings, section 4** | PVC univariate repeats the identical 12-month pattern for all eight years. Multivariate 18g Metal and 18g Titanium exceed history by 46 to 53%. VAR backtests are nearly flat. |
| 6 | Historical Actual preserved exactly | Pass | 288 of 288 demand values equal `history_normalised.csv`, max difference 0.0. 864 of 864 driver values equal `driver_history_normalised.csv`, max difference 0.0. |
| 7 | Previously validated forecast versions preserved | **Cannot be proven bit-for-bit** | No fingerprint of the earlier validated state was saved and the repo has no commits. Evidence available: counts match, `CO_Driver_Combined` equals history + Univariate driver forecast to 5.8e-11 over 2,016 of 2,016 cells, and the live read was identical on two reads. **I saved SHA-256 fingerprints for every version and measure today as the baseline** (in `integrity_audit.json`). |
| 8 | Approved Forecast untouched | Pass | No cell in `Approved Forecast`, `Manual Plan` or `Test Fixture Forecast` in `CO_Card_Demand`. |
| 9 | `CO_Driver_Combined` consistent with source | Pass | 2,016 of 2,016 cells; max difference 5.82e-11 (floating point). |
| 10 | No writes outside intended versions and periods | Pass | Cells exist only in expected versions. Horizon versions only in 2025-01 to 2032-12. Backtest and benchmark versions only in 2022-01 to 2024-12. No `Forecast Lower Bound` or `Forecast Upper Bound` cells anywhere. Stored cells in Phase 5 cubes: Orders 378 (scheduled receipts only), Allocation 0, Inventory 0, Cost 0, Summary 0. |
| 11 | No rule compilation or structure regression | Pass | `CheckRules` returns no errors for all 5 rule cubes. Server rule text equals the local `.rux` files for all 5. 13 cubes, 21 dimensions, 1 process on the server. `validate_model.py` passes (all loaded counts match). |
| 12 | Leakage | Pass, with one note | See 1.3. |

### 1.3 Leakage

- `Backtest Univariate`: 0 of 144 forecasts within 0.5 cards of the realized value.
- `Backtest Multivariate`: 1 of 144, **18g Titanium 2022-05** (difference 0.009 cards on a value near 1,100). Every other Titanium month differs by far more. With forecast errors of about 150 cards, one chance near-match in 144 cells is the expected rate (about 0.4), so this is not leakage. The project's own `detect_leakage` test (all points equal) is clean.
- Limit of this check: the training window is a PAW setting and is not stored in the cube. I can show the results are inconsistent with leakage; I cannot read the window back.

### 1.4 Missing confidence bounds

No bound measure is populated for any forecast version. `validate_forecasts.py` shows interval width as NaN. This means **uncertainty is unknown, not zero**. Section 6 shows how Phase 5 can still size safety stock from backtest errors.

---

## 2. Regression test results

| Check | Result |
|---|---|
| `pytest` | **170 passed** (167 existing, 3 new for the audit metrics) |
| `ruff check` on the files I added or changed | Clean |
| `ruff check` on the whole repo | 3 E501 errors in `scripts/populate_driver_combined.py`, and `ruff format --check` would reformat the same file. **Pre-existing, not changed by me.** |
| `scripts/validate_model.py` | Exit 0. 13 cubes, dimension order, `CheckRules`, loaded counts (CO_Card_Demand 576, CO_Demand_Drivers 864, Pricing 100, Supply 40, Inventory Parameters 24, Strategy 10, Scenario 12, Orders 378) and Tier 1 unit price all pass. |
| `scripts/validate_forecasts.py` (report only) | Exit 0. Shows `Provenance Code []` for all four Multivariate series, which confirms the audit finding. It would write 84 metric cells with `--apply`; I did not. |
| `scripts/audit_phase4.py` | 37 checks pass, 3 fail. All 3 failures are the same Multivariate provenance gap. |

The control-cube read of `}StatsByCube` is not available on this tenant (returns not found), so cell counts were taken from MDX reads instead.

---

## 3. Comparative forecast performance

Definitions (identical for every method, and tested against the project's `forecasting.metrics`):

- Error = forecast minus actual. **Signed bias is positive when the forecast is too high.**
- MAPE = mean of |error| / actual. sMAPE = mean of 2|error| / (|actual| + |forecast|). Both in percent.
- MASE scales each origin by the mean absolute seasonal (12-month) difference **of that origin's training months only** (36, 48, 60 months). I checked one scale independently by hand (Titanium origin 1: 70.96).
- All three methods are scored on the same 36 months (2022-01 to 2024-12). The seasonal naive forecast is recomputed from the same training windows.
- "vs naive" is the percentage change against the benchmark on the same origin. **Positive means worse.**
- Not covered: Univariate Outlier Adjusted and production ARIMAX have no rolling backtest. They are not scored here.

### 3.1 Pooled summary (36 months)

| Card | Method | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % | MASE vs naive | Beats naive? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 13g Metal | Seasonal Naive | 22,705 | 28,317 | 6.30 | 6.41 | 0.68 | -10,059 | -2.8 | n/a | benchmark |
| | Univariate (Extended Auto) | 40,109 | 50,855 | 11.47 | 11.10 | 1.18 | +8,408 | +2.4 | +72.4% | No |
| | Multivariate (VAR) | 29,654 | 38,709 | 8.03 | 8.44 | 0.88 | -15,610 | -4.4 | +28.2% | No |
| 18g Metal | Seasonal Naive | 32,520 | 44,822 | 6.21 | 6.48 | 0.60 | -21,034 | -3.9 | n/a | benchmark |
| | Univariate (Extended Auto) | 38,798 | 47,630 | 7.61 | 7.68 | 0.67 | -9,666 | -1.8 | +12.2% | No (RMSE +6.3%) |
| | Multivariate (VAR) | 45,257 | 59,020 | 8.34 | 8.64 | 0.79 | -24,128 | -4.5 | +33.3% | No |
| 18g Titanium | Seasonal Naive | 118.9 | 163.3 | 10.74 | 10.90 | 1.53 | -63.0 | -5.5 | n/a | benchmark |
| | **Univariate (Extended Auto)** | **105.9** | **156.0** | **9.67** | **9.53** | **1.36** | **-18.6** | **-1.6** | **-11.2%** | **Yes (modest)** |
| | Multivariate (VAR) | 161.2 | 200.2 | 13.59 | 14.84 | 2.07 | -135.7 | -11.8 | +35.0% | No |
| PVC Plastic | Seasonal Naive | 25,116 | 28,842 | 6.08 | 5.91 | 0.46 | +14,045 | +3.3 | n/a | benchmark |
| | Univariate (Extended Auto) | 49,534 | 64,482 | 11.89 | 10.98 | 0.89 | +31,609 | +7.5 | +94.9% | No |
| | Multivariate (VAR) | 42,258 | 50,185 | 10.59 | 9.86 | 0.79 | +36,916 | +8.8 | +72.3% | No |

Reading the table:

- **Titanium Univariate** is the only pooled win: better MAE (-10.9%), RMSE (-4.5%), sMAPE (-12.6%), MASE (-11.2%) and bias (-1.6% vs -5.5%). It wins on origins 2022 (-24%) and 2024 (-12%) and loses 2023 (+3.6%). It has the smaller absolute error in 23 of 36 months. Three origins is thin evidence, and the naive benchmark itself is weak on this noisy card (MASE above 1).
- **18g Metal Univariate** is close to the benchmark (MASE +12%, RMSE +6%) and wins origin 2023 (-33%), but loses 2022 and 2024.
- **13g Metal and PVC**: both native methods are clearly worse than repeating last year. Univariate over-forecasts PVC by 7.5% on average and by 21% in 2023.
- **VAR vs Univariate** (both native): VAR beats Univariate on 13g Metal and PVC and loses on 18g Metal and Titanium. This is a comparison of two historical configurations, not evidence about production ARIMAX.
- **Bias direction matters for Phase 5.** The naive and VAR methods under-forecast three of four cards. Univariate over-forecasts PVC and 13g Metal, which means overstock risk there.

### 3.2 Every origin, every method

Bias is forecast minus actual (positive = over-forecast). 'vs naive' is the percentage
change relative to the seasonal naive benchmark on the same origin: positive = worse.

#### 13g Metal

| Method | Origin | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % | MAE vs naive | RMSE vs naive | sMAPE vs naive | MASE vs naive |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Seasonal Naive | 1 (2022) | 25,731 | 32,465 | 7.37 | 7.28 | 0.68 | -2,426 | -0.7 | - | - | - | - |
| Seasonal Naive | 2 (2023) | 15,789 | 20,183 | 4.37 | 4.40 | 0.47 | -2,512 | -0.7 | - | - | - | - |
| Seasonal Naive | 3 (2024) | 26,596 | 30,727 | 7.17 | 7.54 | 0.90 | -25,239 | -6.7 | - | - | - | - |
| Seasonal Naive | **Pooled** | 22,705 | 28,317 | 6.30 | 6.41 | 0.68 | -10,059 | -2.8 | - | - | - | - |
| Univariate (Extended Auto) | 1 (2022) | 34,721 | 40,643 | 10.21 | 9.78 | 0.91 | 14,139 | +4.1 | +34.9% | +25.2% | +34.4% | +34.9% |
| Univariate (Extended Auto) | 2 (2023) | 65,094 | 74,430 | 18.62 | 17.74 | 1.92 | 27,199 | +7.8 | +312.3% | +268.8% | +302.9% | +312.3% |
| Univariate (Extended Auto) | 3 (2024) | 20,514 | 23,809 | 5.56 | 5.76 | 0.70 | -16,115 | -4.3 | -22.9% | -22.5% | -23.6% | -22.9% |
| Univariate (Extended Auto) | **Pooled** | 40,109 | 50,855 | 11.47 | 11.10 | 1.18 | 8,408 | +2.4 | +76.7% | +79.6% | +73.2% | +72.4% |
| Multivariate (VAR) | 1 (2022) | 32,706 | 45,517 | 8.82 | 9.43 | 0.86 | -15,786 | -4.6 | +27.1% | +40.2% | +29.6% | +27.1% |
| Multivariate (VAR) | 2 (2023) | 32,782 | 36,972 | 9.17 | 9.42 | 0.97 | -7,572 | -2.2 | +107.6% | +83.2% | +114.0% | +107.6% |
| Multivariate (VAR) | 3 (2024) | 23,473 | 32,502 | 6.10 | 6.46 | 0.80 | -23,473 | -6.3 | -11.7% | +5.8% | -14.2% | -11.7% |
| Multivariate (VAR) | **Pooled** | 29,654 | 38,709 | 8.03 | 8.44 | 0.88 | -15,610 | -4.4 | +30.6% | +36.7% | +31.8% | +28.2% |

#### 18g Metal

| Method | Origin | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % | MAE vs naive | RMSE vs naive | sMAPE vs naive | MASE vs naive |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Seasonal Naive | 1 (2022) | 22,983 | 30,999 | 5.00 | 4.85 | 0.35 | 4,497 | +0.9 | - | - | - | - |
| Seasonal Naive | 2 (2023) | 60,884 | 69,523 | 11.20 | 12.15 | 1.18 | -60,884 | -10.9 | - | - | - | - |
| Seasonal Naive | 3 (2024) | 13,692 | 15,251 | 2.43 | 2.45 | 0.25 | -6,716 | -1.2 | - | - | - | - |
| Seasonal Naive | **Pooled** | 32,520 | 44,822 | 6.21 | 6.48 | 0.60 | -21,034 | -3.9 | - | - | - | - |
| Univariate (Extended Auto) | 1 (2022) | 57,209 | 61,397 | 12.05 | 11.80 | 0.87 | 1,193 | +0.2 | +148.9% | +98.1% | +143.3% | +148.9% |
| Univariate (Extended Auto) | 2 (2023) | 40,597 | 50,336 | 7.51 | 8.01 | 0.79 | -39,712 | -7.1 | -33.3% | -27.6% | -34.1% | -33.3% |
| Univariate (Extended Auto) | 3 (2024) | 18,589 | 22,419 | 3.27 | 3.23 | 0.35 | 9,522 | +1.7 | +35.8% | +47.0% | +31.9% | +35.8% |
| Univariate (Extended Auto) | **Pooled** | 38,798 | 47,630 | 7.61 | 7.68 | 0.67 | -9,666 | -1.8 | +19.3% | +6.3% | +18.5% | +12.2% |
| Multivariate (VAR) | 1 (2022) | 52,288 | 70,600 | 10.57 | 10.85 | 0.80 | -26,406 | -5.3 | +127.5% | +127.7% | +123.7% | +127.5% |
| Multivariate (VAR) | 2 (2023) | 40,653 | 47,216 | 7.17 | 7.34 | 0.79 | -9,223 | -1.7 | -33.2% | -32.1% | -39.6% | -33.2% |
| Multivariate (VAR) | 3 (2024) | 42,829 | 56,890 | 7.27 | 7.74 | 0.80 | -36,754 | -6.5 | +212.8% | +273.0% | +216.7% | +212.8% |
| Multivariate (VAR) | **Pooled** | 45,257 | 59,020 | 8.34 | 8.64 | 0.79 | -24,128 | -4.5 | +39.2% | +31.7% | +33.3% | +33.3% |

#### 18g Titanium

| Method | Origin | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % | MAE vs naive | RMSE vs naive | sMAPE vs naive | MASE vs naive |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Seasonal Naive | 1 (2022) | 91.9 | 103.2 | 8.40 | 8.69 | 1.30 | -61.2 | -5.5 | - | - | - | - |
| Seasonal Naive | 2 (2023) | 92.8 | 161.5 | 10.07 | 8.69 | 1.19 | 44.2 | +4.1 | - | - | - | - |
| Seasonal Naive | 3 (2024) | 171.8 | 208.1 | 13.74 | 15.32 | 2.10 | -171.8 | -13.8 | - | - | - | - |
| Seasonal Naive | **Pooled** | 118.9 | 163.3 | 10.74 | 10.90 | 1.53 | -63.0 | -5.5 | - | - | - | - |
| Univariate (Extended Auto) | 1 (2022) | 70.0 | 85.7 | 6.32 | 6.31 | 0.99 | 13.0 | +1.2 | -23.8% | -17.0% | -27.4% | -23.8% |
| Univariate (Extended Auto) | 2 (2023) | 96.2 | 171.3 | 10.58 | 8.87 | 1.23 | 81.4 | +7.6 | +3.6% | +6.1% | +2.1% | +3.6% |
| Univariate (Extended Auto) | 3 (2024) | 151.4 | 190.6 | 12.10 | 13.41 | 1.85 | -150.2 | -12.0 | -11.9% | -8.4% | -12.4% | -11.9% |
| Univariate (Extended Auto) | **Pooled** | 105.9 | 156.0 | 9.67 | 9.53 | 1.36 | -18.6 | -1.6 | -10.9% | -4.5% | -12.6% | -11.2% |
| Multivariate (VAR) | 1 (2022) | 121.8 | 147.0 | 10.47 | 11.28 | 1.72 | -113.9 | -10.2 | +32.5% | +42.4% | +29.9% | +32.5% |
| Multivariate (VAR) | 2 (2023) | 83.4 | 119.3 | 8.13 | 8.04 | 1.07 | -14.8 | -1.4 | -10.2% | -26.1% | -7.5% | -10.2% |
| Multivariate (VAR) | 3 (2024) | 278.5 | 290.5 | 22.16 | 25.18 | 3.41 | -278.5 | -22.3 | +62.1% | +39.6% | +64.4% | +62.1% |
| Multivariate (VAR) | **Pooled** | 161.2 | 200.2 | 13.59 | 14.84 | 2.07 | -135.7 | -11.8 | +35.6% | +22.6% | +36.1% | +35.0% |

#### PVC Plastic

| Method | Origin | MAE | RMSE | MAPE % | sMAPE % | MASE | Bias | Bias % | MAE vs naive | RMSE vs naive | sMAPE vs naive | MASE vs naive |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Seasonal Naive | 1 (2022) | 24,062 | 26,146 | 5.50 | 5.44 | 0.36 | 8,414 | +1.9 | - | - | - | - |
| Seasonal Naive | 2 (2023) | 33,958 | 36,378 | 8.37 | 8.02 | 0.65 | 29,236 | +7.1 | - | - | - | - |
| Seasonal Naive | 3 (2024) | 17,329 | 22,103 | 4.37 | 4.27 | 0.36 | 4,484 | +1.1 | - | - | - | - |
| Seasonal Naive | **Pooled** | 25,116 | 28,842 | 6.08 | 5.91 | 0.46 | 14,045 | +3.3 | - | - | - | - |
| Univariate (Extended Auto) | 1 (2022) | 45,701 | 53,080 | 10.49 | 10.24 | 0.68 | 9,067 | +2.1 | +89.9% | +103.0% | +88.2% | +89.9% |
| Univariate (Extended Auto) | 2 (2023) | 89,794 | 96,954 | 21.88 | 19.44 | 1.71 | 86,401 | +21.0 | +164.4% | +166.5% | +142.3% | +164.4% |
| Univariate (Extended Auto) | 3 (2024) | 13,106 | 16,015 | 3.29 | 3.26 | 0.27 | -641.5 | -0.2 | -24.4% | -27.5% | -23.6% | -24.4% |
| Univariate (Extended Auto) | **Pooled** | 49,534 | 64,482 | 11.89 | 10.98 | 0.89 | 31,609 | +7.5 | +97.2% | +123.6% | +85.8% | +94.9% |
| Multivariate (VAR) | 1 (2022) | 32,878 | 39,262 | 7.73 | 7.38 | 0.49 | 22,595 | +5.1 | +36.6% | +50.2% | +35.7% | +36.6% |
| Multivariate (VAR) | 2 (2023) | 51,159 | 58,212 | 12.93 | 11.90 | 0.97 | 50,437 | +12.2 | +50.7% | +60.0% | +48.4% | +50.7% |
| Multivariate (VAR) | 3 (2024) | 42,736 | 51,239 | 11.12 | 10.29 | 0.89 | 37,717 | +9.2 | +146.6% | +131.8% | +141.2% | +146.6% |
| Multivariate (VAR) | **Pooled** | 42,258 | 50,185 | 10.59 | 9.86 | 0.79 | 36,916 | +8.8 | +68.2% | +74.0% | +66.8% | +72.3% |

### 3.3 Caveats on these results

- The backtest horizon is **12 months**. Production forecasts run **96 months**. These scores say nothing about 2027 to 2032 accuracy.
- Only three origins, 36 months pooled. Differences of 10% are within what one bad year can produce.
- Production Univariate Forecast settings (engine and model) are not recorded in the repo. I have assumed they match the Extended Auto backtest. **Please confirm (decision D6).**

### 3.4 PAW preview metrics are not comparable to these

The reported PAW MASE values for two VAR backtests do not reproduce on any basis I tried:

| Series | PAW preview MASE | My MASE (12-month seasonal scale) | My MASE (1-month scale) |
|---|---:|---:|---:|
| 18g Metal, 2022 holdout | 2.04 | 0.80 | 1.99 |
| PVC Plastic, 2024 holdout | 2.03 | 0.89 | 1.72 |

PAW's MASE is clearly on a different scaling basis from the project benchmark (which uses 12-month seasonal differences). **Do not compare PAW MASE against the benchmark MASE table (0.46 to 1.53).** The sMAPE for 18g Metal that looked inconsistent was not used anywhere in this report.

---

## 4. Forecast horizon profiles

Source: saved forecasts. Historical maximum month in brackets. "Above history max" counts months out of 96.

| Card | Version | 2024 actual | 2025 | 2028 | 2032 | CAGR 2025-32 | Dec-2032 | Peak vs hist max | Months above | Seasonal amplitude |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 13g Metal (max 414,895) | Univariate | 4,489,243 | 4,637,407 | 5,081,898 | 5,674,553 | +2.9% | 500,666 | +20.7% | 62 | 12.6% |
| | Outlier Adjusted | identical to Univariate | | | | | | | | |
| | Multivariate | | 4,629,237 | 5,008,431 | 5,591,896 | +2.7% | 500,144 | +20.5% | 58 | 15.3% |
| 18g Metal (max 613,359) | Univariate | 6,778,447 | 6,782,166 | 7,170,337 | 8,513,342 | +3.3% | 768,613 | +26.1% | 59 | 19.0% |
| | Outlier Adjusted | identical to Univariate | | | | | | | | |
| | **Multivariate** | | 7,205,398 | 8,470,789 | 10,157,977 | **+5.0%** | **898,844** | **+46.5%** | 85 | 14.6% |
| 18g Titanium (max 1,321) | Univariate | 14,970 | 15,590 | 17,452 | 19,933 | +3.6% | 1,710 | +31.3% | 85 | 12.1% |
| | Outlier Adjusted | identical to Univariate | | | | | | | | |
| | **Multivariate** | | 16,735 | 19,349 | 22,776 | **+4.5%** | **2,026** | **+53.4%** | 93 | 14.5% |
| PVC Plastic (max 531,490) | Univariate | 4,894,572 | 4,886,081 | 4,886,081 | 4,886,081 | 0.0% | 463,376 | -12.8% | 0 | 34.0% |
| | Outlier Adjusted | | 4,979,526 | 4,979,526 | 4,979,526 | 0.0% | 463,922 | -12.7% | 0 | 24.6% |
| | Multivariate | | 5,008,891 | 4,918,848 | 4,798,791 | -0.6% | 447,601 | -12.5% | 0 | 25.0% |

Historical context: 2019 to 2024 CAGR is 13g Metal +3.7%, 18g Metal +7.2%, Titanium +4.8%, PVC -3.5%. Historical seasonal amplitude (2023 to 2024) is 16.7%, 18.9%, 25.7% and 24.4% respectively.

Exact values for the preview observations you listed: 13g Metal reaches 500,144 per month (Dec 2032), 18g Metal 898,844, Titanium 2,026, PVC 447,601. They match your approximations.

### Findings

1. **Outlier Adjusted equals Univariate to full precision for 13g Metal, 18g Metal and Titanium** (maximum difference 0.0). Only PVC differs (up to 27,922 cards a month). So for three cards the outlier run produced no information. I cannot tell from the cubes whether PAW flagged nothing, or flagged points it did not use. This needs your preview notes (decision D7).
2. **PVC Univariate repeats one 12-month pattern for all eight years** (every annual total is 4,886,081; Outlier Adjusted 4,979,526). That is a zero-trend seasonal model. It does not continue the historical decline of about -1% a year (2024) to -3.5% a year (five years). The unadjusted PVC seasonal amplitude (34.0%) is well above history (24.4%), consistent with the synthetic 2020 dip distorting the seasonal shape. The Outlier Adjusted amplitude (24.6%) matches history. This is an observation, not a validated result.
3. **Both univariate forecasts damp the seasonality** for Titanium (12.1% against 25.7% historically) and 13g Metal (12.6% against 16.7%). Monthly peaks will be understated, which matters for safety stock.
4. **Multivariate growth is driven by the driver forecasts**, not by an independent signal. See 4.1.
5. **Titanium feasibility.** Multivariate Titanium peaks at 2,026 cards a month against supplier capacity of 2,550 (A) and 2,200 (B): 79% of A alone, 92% of B alone, 43% of both combined. It is feasible only with both suppliers. Univariate peaks at 1,735 (68% of A, 79% of B). Capacity is not binding in aggregate for any card or version (highest combined utilisation 43%), but single-sourcing Titanium or 18g Metal under the multivariate path would be.

### 4.1 Why the multivariate result cannot be treated as evidence

Investigated as you asked, using the stored data:

- The drivers are the issuance-reason decomposition of demand ([`history_profile_findings.md`](history_profile_findings.md) section 4 already noted this target-leakage risk). The three drivers equal 93 to 97% of demand in every card-month, with the remaining 3 to 7% being the unmodelled "Other" residual. Level correlation of the driver sum with demand is 0.995 to 0.997. Correlation of month-on-month changes is 0.965 to 0.988.
- Their mix is nearly constant (New Account about 40%, Renewal about 35%, Replacement about 20%, each with a standard deviation of about 1 point), and they are strongly correlated with each other (0.81 to 0.97). So the near-equal contributions (about 33% each) are what you would expect from nearly collinear parts. **They carry no causal or robustness meaning.**
- ARIMAX output divided by the sum of the three future driver forecasts is 1.034 to 1.077 in every month (history implies about 1.05). The multivariate forecast is effectively "forecast the components, add them up, add the usual 5%". That is a bottom-up forecast, not a demonstration that drivers help.
- The driver forecasts themselves disagree with the univariate demand forecast. Their sum exceeds Univariate demand in 91 of 96 months for 18g Metal and 96 of 96 for Titanium, although in history they never exceed 97% of demand. Titanium New Account is forecast to reach 995 against a historical maximum of 542.
- The VAR backtests used only history and no future drivers, so they cannot test any of this.

Conclusion: the 99% preview accuracy and the variable contributions are best described as "how closely a decomposition of demand tracks demand". They should not be shown to the client as proof of predictive power.

---

## 5. Recommended forecast methodology by card

This is a **candidate recommendation for your approval**. Nothing is populated.

| Card | Recommended candidate | Confidence | Why | Main risk |
|---|---|---|---|---|
| PVC Plastic | **Univariate Outlier Adjusted**, conditional on a PVC-only outlier-adjusted backtest (3 runs). If that backtest is worse than the unadjusted one, use Univariate Forecast. | Low | Seasonal shape matches history (24.6% against 24.4%); total is flat, close to 2024. | Both univariate variants over-forecast PVC in backtest (+7.5% bias). No decline is projected although history declines. Overstock and obsolescence exposure (PVC has the highest obsolescence rate, 0.3% a month). |
| 13g Metal | **Univariate Forecast** | Low | Growth 2.9% a year is below the 3.7% historical rate. Multivariate is within 1.7% of it in every year, so the choice barely changes planning. | Loses to the benchmark in backtest (MASE 1.18 against 0.68), worst in 2023 (+312%). 62 of 96 months exceed the historical maximum. |
| 18g Metal | **Univariate Forecast** | Low to medium | Closest to the benchmark of any card (RMSE +6%). Growth 3.3% a year is half the historical 7.2%. | Still behind the benchmark. Multivariate rejected: +46.5% above the historical peak and +50% by 2032, built on driver forecasts that run ahead of demand. |
| 18g Titanium | **Univariate Forecast** | Medium (the best-supported choice) | The only method that beats the benchmark, with the lowest bias. | Damped seasonality (12% against 26%). Small volumes, so absolute errors are in the hundreds. Multivariate rejected: +53% above the historical peak with a driver forecast nearly double its history. |

Cross-cutting points:

- **Naive is the performance floor, not a candidate.** It repeats last year, so it cannot represent an eight-year horizon. If the demo is asked "is the AI forecast better than last year's pattern", the honest answer from this evidence is "not clearly, except for Titanium".
- **Use Upside and Downside (±15%) as the stress band.** Backtest RMSE is 7 to 17% of the mean monthly demand at a 12-month horizon, and it will be larger further out, so ±15% is a floor on uncertainty, not a ceiling.
- **Uncertainty source for Phase 5.** Since PAW bounds were not saved, derive a safety-stock sigma from the pooled backtest RMSE per card (section 3). It is native-derived, leakage-free and documented. It is a 12-month figure.

### Do we need more testing?

| Option | Recommendation | Reason and cost |
|---|---|---|
| Dedicated outlier-adjusted univariate backtests | **Yes, for PVC only (3 manual runs).** | Outlier Adjusted differs from Univariate only for PVC, so one card decides it. Not needed for the other three, whose outlier-adjusted outputs are identical to the already-tested univariate (assuming identical settings, decision D7). |
| Limited ARIMAX holdout with at least 64 observations | **Optional, and only if multivariate is going to be presented as a candidate.** | Design: train 2019-01 to 2024-04 (64 months), hold out 2024-05 to 2024-12 (8 months), drivers forecast natively at the origin (12 runs) then 4 ARIMAX runs, 16 manual runs in all. Using actual future drivers would leak. Eight months per card is weak evidence, and per section 4.1 it would test the driver pipeline, not independent information. I recommend not blocking Phase 5 on it. |
| Other native experiments | **None required to unblock Phase 5.** | Optional extras if you want a stronger story: a bottom-up comparison (sum of the three driver forecasts) as an explicit alternative. |

---

## 6. Remaining forecasting limitations

1. No native method clearly beats the seasonal benchmark. Titanium is the only exception.
2. Backtests cover 12 months. Nothing validates years 2 to 8.
3. No confidence bounds are stored, so there is no forecast uncertainty in the model. Safety stock must use backtest errors.
4. Production ARIMAX (Standard engine, 72 points, forecast drivers) and backtest VAR (36, 48, 60 points, no future drivers) are different algorithms and inputs. VAR results do not validate ARIMAX. Preview accuracy is in-sample.
5. Drivers are a decomposition of demand, so multivariate "accuracy" is largely an identity.
6. Driver forecasts are univariate, are mutually inconsistent with demand for 18g Metal and Titanium, and extrapolate beyond history.
7. History has a synthetic 2020 dip (32 card-months, labelled code 2). It affects every seasonal estimate.
8. PAW's preview MASE is on a different basis from the project's.
9. Three of four outlier-adjusted forecasts equal the unadjusted ones, so the outlier method is untested for them.
10. 18g Metal and Titanium forecasts exceed the historical maximum by 26 to 53% for most of the horizon, which is extrapolation.
11. The earlier validated forecast states could not be compared bit-for-bit (fingerprints now saved).

---

## 7. Proposed Approved Forecast population plan

**Not executed. Needs your approval of the selection and of the gated write.**

| Step | Action | Gate |
|---|---|---|
| 0 | You approve a source version per card (table in section 5). | Decision D2 |
| 1 | Fix Multivariate provenance (384 cells, value 3) if you want that version kept as a documented comparison. | Decision D1 |
| 2 | Add `scripts/populate_approved_forecast.py`, modelled on `populate_driver_combined.py`: dry-run by default, `--apply` plus `PA_APPROVED_TARGET_DATABASE` required. | New script, no server change |
| 3 | Pre-flight (read only): Approved Forecast has zero cells; source versions complete at 96 of 96 per card; no negatives; Historical Actual fingerprint unchanged. | Automatic |
| 4 | Dry-run report: 384 `Demand Volume` plus 384 `Provenance Code` cells, with source version per card. | You review |
| 5 | Apply. Copy values only for 2025-01 to 2032-12, only two measures, no bounds. Provenance stays **3** (the value is a copy of a native forecast); the source mapping is recorded in the manifest and in the docs rather than in the cell. | You approve the report |
| 6 | Read-back: 768 of 768 equal to source, all other versions' fingerprints unchanged, `CheckRules` clean, `validate_model.py` and `audit_phase4.py` pass. | Automatic |
| 7 | Rollback if needed: Approved Forecast started empty, so rollback is clearing those 768 cells. Needs its own approval at the time. | You approve |

---

## 8. Phase 5 readiness assessment

Method: read the five rule files and compared them with the live server (identical text, `CheckRules` clean). Read the live Summary cube. Ran the supply, MOQ and capacity arithmetic on the saved forecasts in Python (not stored anywhere). **No Phase 5 model change was made.**

### 8.1 Verdict

**Structurally sound, not ready to optimise.** The equations are coherent and the inputs are loaded. Do not start live Phase 5 work until the items marked **Blocker** are decided.

### 8.2 Requirement by requirement

| Requirement | State | Note |
|---|---|---|
| Monthly demand planning | Ready once Approved Forecast is populated | `Realized Demand` reads `Approved Forecast` times scenario multiplier. Currently empty, so zero. |
| Supplier volume-tier pricing | Ready | All-units tiers by calendar-year ordered volume; verified at zero volume against Tier 1. The price depends on the whole year's orders, so a planner must evaluate full-year volume (look-ahead by design). |
| Supplier capacity | Rule is a diagnostic only | `Capacity Breach Flag` flags but does not prevent. The planner must enforce it. Capacity is ample in aggregate (maximum 43% combined). |
| Minimum order quantity | Diagnostic only | `MOQ Breach Flag` flags orders between 0 and MOQ. Dual sourcing is feasible every month (lowest monthly demand 345,681 PVC against combined MOQ 305,900). At PVC trough the feasible Supplier A share is narrow (59 to 71%). |
| Lead times | Ready | `Lag 1` to `Lag 6` attributes, lead times 1 to 3 months. |
| Beginning and ending inventory | Monthly ready; **time roll-ups wrong** | See Blocker B1. |
| Safety stock | **Gap** | No safety-stock measure exists. Strategies carry a `Safety Buffer Months` value (1.0) and a method label, but nothing in the cubes uses them. |
| Holding cost | Ready (capital cost only) | Stock valued at `Reference Unit Value` (provisional, Phase 6). |
| Storage cost | **Gap** | Your requirement list has it. The model has capital cost only (`architecture.md` decision 8). `PROJECT_STATUS.md` mentions a storage cost that does not exist in the measures. |
| Obsolescence | Ready | Monthly rate on idle stock times reference value. |
| Shortages and backorders | Ready | Backorders carried, penalty per card-month. |
| Feasible allocation | **Gap** | `Allocation Share` and `Order Quantity` are not linked by any rule. Nothing checks that orders follow the share. |
| Traditional and Lowest Unit Price strategies | **Blocker B2** | No logic produces `Order Quantity`; it is an input. Parameters describe the policy in words only. |
| AI-Informed strategy | **Blocker B2 and B3** | Optimizer is planned but not written; see below. |
| Total relevant cost and savings | Rules ready; **values currently meaningless** | See 8.3. |

### 8.3 Live Summary cube today

The three strategies currently all show an identical Total Relevant Cost of **21,305,689** (Holding 18,884,139, Obsolescence 2,421,550) in the All Cards, All Periods Base cell. This is an artefact: with no demand and no orders, only the starting inventory and scheduled receipts exist, and they are held for 96 months. **It is not a result and must not be quoted.**

### 8.4 Blockers and issues

| ID | Issue | Detail | Proposed handling |
|---|---|---|---|
| **B1** | Closing balances do not roll up over time | For PVC under AI-Informed Base, Q4-2032 Ending Inventory is 2,024,524, which is exactly the sum of the three month-end values (676,870 + 674,839 + 672,815), not December's 672,815. Year 2032 shows 8,208,744, and All Periods 74,756,833, against a monthly level near 673,000. The `C:` closing-balance rule that should return the last month is not taking effect, although the server rule text equals the local file and `CheckRules` is clean. `Beginning Inventory` is affected the same way. Flow measures and Average Inventory are correct. | **Root cause not yet known.** I have not changed any rule. Proposal: a read-only diagnostic first, then a rules-only fix with a test, under your approval. Costs are flows and are not affected; `Ending Inventory` in the Summary cube is. |
| **B2** | No order generation for any strategy | Orders are inputs. A planner is needed that writes `Order Quantity` per strategy, card, supplier and month under the same constraints (capacity, MOQ, lead time, share bounds, annual tier price). | Python writes decision inputs, as already planned for Phase 5. This is not a forecast, so it respects the "no Python forecasts" rule. Needs your approval to write. |
| **B3** | Perfect foresight for the AI strategy | `Realized Demand` is the Approved Forecast, and the AI-Informed strategy plans from the same Approved Forecast. It therefore never faces forecast error, while Traditional plans from a trailing average. Savings measured this way partly measure "knowing the future". This is exactly the "manufactured savings through inconsistent assumptions" you warned about. | Report Base as an explicitly labelled **best-case** figure. Measure the real result by planning on Base and **realizing under Upside and Downside** (plans copied into those scenario slices, which the cube supports), and by realizing a deliberately different path. Use backtest error for AI safety stock. Decision D4. |
| I1 | Storage cost missing | See table above. | Add a measure and parameter (model change, synthetic assumption), or document the exclusion. Decision D5. |
| I2 | Safety stock not represented | Policy values exist but no measure. | Optionally add a reporting measure. Decision D5. |
| I3 | Allocation and orders unlinked | See table above. | Planner derives orders from shares; add a check in validation. |
| I4 | Min share (10%) and MOQ interact | At trough demand, a 10% share is below the Supplier B MOQ for every card (for example PVC 10% of 345,681 is 34,568 against MOQ 101,950). | Define share bounds as applying to months with orders. Decision D5. |
| I5 | Start-up lead-time constraint | With no new orders, PVC runs short in month 2 and the other cards in month 3. Titanium Supplier A has a 3-month lead time, so a month-1 order from A does not arrive until month 4. Month-3 Titanium cover can only come from a month-1 order with Supplier B (lead time 2), which a fixed 70/30 split may under-serve. Not yet tested. | Planner must handle months 1 to 3 explicitly and every strategy gets the same constraint. |
| I6 | End-of-horizon effect | A strategy that runs stock down at 2032-12 would look cheaper. | Equalise terminal inventory (for example one month of coverage) across strategies, or value terminal stock identically. Decision D5. |
| I7 | Comparable assumptions | Traditional and Lowest Unit Price are specified as "trailing 12-month average" demand basis, AI as the forecast. | That is the intended difference, but all three must share realized demand, initial inventory, scheduled receipts, supplier parameters, service target (95%) and shortage penalty. Verified in the data: those inputs are common. |

### 8.5 Phase 5 implementation plan

| Step | Work | Needs approval |
|---|---|---|
| 5.0 | Approve forecast selection (D2), fix provenance (D1) | Yes |
| 5.1 | Populate Approved Forecast (section 7) | Yes |
| 5.2 | Diagnose and fix B1 (read-only diagnostic, then a rules-only change with tests) | Yes for the rule change |
| 5.3 | Decide assumptions D4 and D5; update `architecture.md` and, if needed, the model (storage cost, safety-stock measure) | Yes |
| 5.4 | Extend `src/co_pa/reference.py` into a planner: Traditional, Lowest Unit Price, then AI-Informed (enumeration over allocation shares and order timing, feasibility-first, ranked and explainable) | No (local) |
| 5.5 | Dry-run: write nothing, print orders and cost per strategy, compare with the Python reference | You review |
| 5.6 | Gated write of `Order Quantity` and Custom allocation shares, using `CO_Clear_Order_Slice` to reset (never run so far) | Yes |
| 5.7 | Validate against the reference: balance identity, no capacity or MOQ breach, same service level across strategies, Upside and Downside stress | Automatic |
| 5.8 | Read the Summary cube and report savings with the best-case and stress figures side by side | You review |

---

## 9. Decisions and approvals needed from you

| ID | Decision | My recommendation |
|---|---|---|
| **D1** | Write 384 `Provenance Code = 3` cells for `Multivariate Forecast`? (Gated script, dry-run first. Or enter them in PAW yourself.) | Yes, so the audit passes and the version is traceable. |
| **D2** | Approve the per-card source version in section 5. | Univariate for 13g Metal, 18g Metal and Titanium. PVC Outlier Adjusted if the PVC backtest supports it, otherwise Univariate. Multivariate for none. |
| **D3** | Run the 3 PVC outlier-adjusted backtests in PAW (Extended Auto, same three origins, into `Backtest Univariate Outlier Adjusted` or a new version)? | Yes. Saving them needs a new version member (a model change) or reusing an existing empty one, so tell me which you prefer. |
| **D4** | How to avoid perfect foresight (B3): plan on Base and realize under Upside and Downside, and report Base as best case. | Yes. |
| **D5** | Storage cost, safety-stock measure, terminal inventory rule, and the share-bound definition (I1, I2, I4, I6). | Add storage cost and terminal-inventory equalisation; document the rest. |
| **D6** | Confirm the engine and model of the production **Univariate Forecast** run (stage 2), and Outlier Adjusted (stage 3). The repo does not record them. | Please paste the PAW preview details. |
| **D7** | Did the PAW preview flag outliers for 13g Metal, 18g Metal and Titanium? Their outlier-adjusted output is identical to the unadjusted one. | Please confirm. |
| **D8** | Whether to run the optional 64-observation ARIMAX holdout (16 manual runs). | Skip unless multivariate will be presented. |
| **D9** | PAW variable-selection hierarchy behaviour. I have no description of what you encountered, so section 9 of the docs records only the workaround (the combined version). | Please send what happened so the TechZone lab notes are exact. |
| **D10** | Commit the repo (it has no commits yet) so future audits have a real baseline. | Yes. |

---

## Appendix A. Method notes

- The audit reads leaf cells of `CO_Card_Demand` and `CO_Demand_Drivers` with MDX (`execute_mdx`, reads only), writes CSV snapshots, and does everything else offline. Re-run with `--offline` to reuse the snapshot.
- The seasonal naive benchmark is the same Python yardstick used since Phase 4 (provenance 6). No replacement forecast was generated.
- The live snapshot was read twice during the session and was byte-identical both times.
- Phase 5 observations come from reads of `CO_Scenario_Summary`, `CO_Inventory_Planning` and the rule text. The supply and MOQ arithmetic is local Python on the saved forecasts.
- IBM documentation confirms the existence of the Standard and Extended engines and that available models depend on the engine ([Forecasting, Planning Analytics 3.1.0](https://www.ibm.com/docs/en/planning-analytics/3.1.0?topic=views-forecasting)). The documentation I could reach does not state which algorithms each engine uses, so the engine-to-algorithm mapping in this project rests on what your PAW previews showed (ARIMAX and VAR under Standard, Extended Auto for the univariate backtests).
