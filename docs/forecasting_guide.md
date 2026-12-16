# Forecasting guide (Phase 4)

Native forecasts are created and run by hand in Planning Analytics Workspace (PAW). Python prepares the
data, scores the results and never produces a forecast that is passed off as native.

## Status: what is done and what is waiting for you

| Item | State |
|---|---|
| Forecast views, new version, seasonal-naive benchmark, validation scripts | Done and live on PA101 |
| Baseline forecast status endpoint | Reachable on this tenant with the API key (see findings) |
| Creating a baseline forecast | **Not possible through any documented API.** Manual in PAW |
| All seven manual native stages (0 to 6) | **Done in PAW.** Audited read-only, see [`phase4_final_validation_report.md`](phase4_final_validation_report.md) |
| Multivariate Forecast provenance | **Missing: 0 of 384 cells hold code 3.** Awaiting your decision (D1 in the report) |
| Approved Forecast | **Empty on purpose** until the forecast selection is approved |

The first sections below were written before the native runs and are kept as the original plan. The
sections from "Phase 4 as built" onward record what was actually done and what it showed.

## Findings

1. **Endpoints.** IBM documents three baseline forecast endpoints for Planning Analytics as a Service, under
   `https://<host>/api/<tenant>/v0/predict/api/v1/`: `RunBaseline` (POST, `id`, `startDate`, `endDate`),
   `BaselineStatus/<id>` (GET) and `ResetBaseline/<id>` (POST). There is no create endpoint.
2. **Live check.** `BaselineStatus/<unknown id>` on PA101 with the API key returns HTTP 400 with the body
   `{"error":{"code":404,"message":"Asset not exist"}}`. So the service answers on this tenant and accepts the key.
   A non-UUID id gives `code 500, Unexpected character`, which suggests ids are UUIDs. Note that the service
   puts its real status inside the JSON; the HTTP status is 400 either way.
3. **Not tested.** `RunBaseline` and `ResetBaseline` have never been called, because no baseline forecast
   exists to run. Whether `RunBaseline` honours the 96-month range and writes to the right version is unknown.
4. **Documentation gap on variable count.** The IBM page for the multivariate setup says you can add **up to two
   variables**. The plan says up to three. The model has exactly three drivers (New Account, Renewal,
   Replacement). Treat the limit as two until the PAW setup screen shows otherwise, and test a two-driver run first.
5. **Model details not re-verified.** The plan's table of model selection (VAR, ARIMAX, "optimal", not seasonal)
   was not re-checked against the installed version in this session; the IBM pages found did not repeat it.
   Confirm on the PAW preview before quoting it.
6. **DT504229.** No IBM record for this defect could be found by search. Its behaviour, and whether it affects
   `CO_Card_Demand`, can only be seen by opening the Setup tab (step 3 below).

## What Python prepared (all `CO_` objects, nothing deleted)

- Version `Univariate Outlier Adjusted` added to `CO_Version` (kept apart so the outlier comparison never
  overwrites the unadjusted forecast). Provenance code 6 (external Python benchmark) added to the code list.
- Views in `CO_Card_Demand`: `CO_Fcst_History`, `CO_Fcst_Univariate_Horizon`, `CO_Fcst_Univariate_Outlier_Horizon`,
  `CO_Fcst_Multivariate_Horizon`, `CO_Fcst_Backtest_Univariate`, `CO_Fcst_Backtest_Multivariate`,
  `CO_Fcst_Seasonal_Naive`; and in `CO_Demand_Drivers`: `CO_Fcst_Driver_History`.
- `Seasonal Naive Benchmark` filled for the 36 held-back months of each card (288 cells), provenance code 6.
- `CO_Forecast_Validation`: benchmark metrics written (28 cells).

## Backtest design

Three origins, all inside the supplied 2019 to 2024 history, no later data is used:

| Origin | Trains on | Scored on |
|---|---|---|
| 1 | 2019-01 to 2021-12 (36 months) | 2022-01 to 2022-12 |
| 2 | 2019-01 to 2022-12 (48 months) | 2023-01 to 2023-12 |
| 3 | 2019-01 to 2023-12 (60 months) | 2024-01 to 2024-12 |

Holdout windows do not overlap, so each backtest version holds all three. For each origin the native forecast
must be trained **only** on the months to its left. Settings live in `config/forecasting.yaml`.

Benchmark so far (pooled over 36 months, per card): sMAPE 5.9 to 10.9 percent, MASE 0.46 to 1.53. MASE below 1
means the seasonal-naive forecast beats its own in-sample seasonal repeat, so a native forecast has to clear
these numbers to be worth using. 18g Titanium is the weakest (volumes in the low hundreds).

## Click path in PAW

Do these in order. Stop and note the exact error text at any step that fails.

1. Open the view `CO_Card_Demand` / `CO_Fcst_History` in a PAW book (Workbench or view widget). Check it shows
   72 months for 4 cards with version Historical Actual.
2. **Drivers first.** Open `CO_Demand_Drivers` / `CO_Fcst_Driver_History`. Forecast each driver per card
   (12 series) to Dec 2032 and save to the version `Univariate Forecast`. These become the future values for
   the multivariate runs.
3. **Test DT504229.** Select the view, choose Forecast, open the Setup tab. Record whether the elements load.
   If they do not, stop and report; no workaround is documented.
4. **Univariate demand.** On `CO_Fcst_Univariate_Horizon`, forecast from Historical Actual to Dec 2032 and save
   to `Univariate Forecast`, measure `Demand Volume`. Preview first, check the horizon runs to 2032-12 and read
   the interval. Save the bounds to `Forecast Lower Bound` and `Forecast Upper Bound` if the dialog offers it.
5. **Outlier comparison.** Repeat step 4 with Adjust outliers turned on, saving to `Univariate Outlier Adjusted`.
   Do not change Historical Actual.
6. **Multivariate.** Add the drivers as variables (start with two, see finding 4), using the driver forecasts
   from step 2 as future values. Save to `Multivariate Forecast`.
7. **Backtests.** For each origin in the table, set the history range to end at the origin month and the forecast
   to the next 12 months. Save univariate runs to `Backtest Univariate` and multivariate runs to
   `Backtest Multivariate`.
8. **Provenance.** Write `3` to `Provenance Code` for every month you saved from a native forecast (the version
   and measure are in the same cube). The forecast dialog does not do this for you.
9. **Optional.** Create baseline forecasts instead of one-off forecasts, copy each id into
   `config/forecasting.yaml` under `baselines`, then use `scripts/forecast_api.py` (below).

## Commands

```bash
.venv/bin/python scripts/prepare_forecasting.py             # report only
.venv/bin/python scripts/prepare_forecasting.py --apply     # views and benchmark (gated)
.venv/bin/python scripts/validate_forecasts.py              # score what exists, report only
.venv/bin/python scripts/validate_forecasts.py --apply      # write metrics (gated)
.venv/bin/python scripts/forecast_api.py status --id <baseline id>
.venv/bin/python scripts/forecast_api.py run --id <id> --start <tuple> --end <tuple>           # report only
.venv/bin/python scripts/forecast_api.py run --id <id> --start <tuple> --end <tuple> --apply   # gated
```

`validate_forecasts.py` scores a backtest version only when every held-back month is filled, and flags a
forecast that equals the actuals as suspect (possible leakage). It also reports horizon completeness, negative
values, values outside their own interval, interval width in the first and last year, and the provenance codes
present. Run it after each PAW step.

## Rules for reporting results

- State the horizon actually produced. If PAW stops short of 96 months from 72 months of history, report the
  limit and ask how to proceed; do not substitute a Python forecast.
- Report uncertainty alongside the forecast. A forecast eight years out from six years of data will have wide
  intervals.
- If multivariate does not beat univariate in the backtest, say so.
- Any value written by Python is code 6 (benchmark) or 4 (test fixture), never 3.

## Phase 4 as built (native PAW runs, completed)

All runs were done by hand in PAW on PA101, on existing `CO_` objects only. Historical Actual and
Approved Forecast were not written. Values below are as reported from PAW; the saved cells were then
audited by `scripts/audit_phase4.py` (read-only).

| Stage | What | Source and target | Settings reported | Saved |
|---|---|---|---|---|
| 0 | Forecast function test | `CO_Fcst_History` | Reported completed and validated | nothing |
| 1 | Demand drivers, 12 series | `CO_Demand_Drivers`, Historical Actual to `Univariate Forecast` | Univariate, 2019-01 to 2024-12 | 1,152 cells, no provenance cell exists (the cube has no measure dimension) |
| 2 | Univariate demand, 4 cards | `CO_Card_Demand`, Historical Actual to `Univariate Forecast` | 2019-01 to 2024-12 into 2025-01 to 2032-12 | 384 + 384 provenance (code 3) |
| 3 | Univariate, outliers adjusted | to `Univariate Outlier Adjusted` | same | 384 + 384 provenance |
| 4 | Multivariate ARIMAX, 4 cards | to `Multivariate Forecast`, Standard engine | Variables New Account, Renewal, Replacement from `CO_Demand_Drivers` / `CO_Driver_Combined`, include future values on, bounds not saved | 384 predictions, **0 provenance** |
| 5 | Univariate rolling backtests | to `Backtest Univariate` | Extended Auto, 3 expanding origins | 144 + 144 provenance |
| 6 | Multivariate rolling backtests | to `Backtest Multivariate` | Standard, VAR, 3 origins, drivers from Historical Actual, **no future values** | 144 + 144 provenance |

### Standard versus Extended engine

IBM documents that Administrators and Modelers choose a Standard or Extended algorithm engine on the
Advanced tab, that Standard offers a core set of models, that Extended adds more advanced models (complex
seasonality, granular data), and that the models and options available depend on the engine
([Forecasting](https://www.ibm.com/docs/en/planning-analytics/3.1.0?topic=views-forecasting)). The
documentation reachable from this project does not list which algorithm each engine runs. In this project the
multivariate runs used Standard (ARIMAX in production, VAR in backtests, as shown in PAW previews) and the
univariate backtests used Extended Auto. Do not describe the engine-to-algorithm mapping as documented fact.

### The `CO_Driver_Combined` dependency

The multivariate dialog needs future values of the variables in the same version as their history. The drivers
therefore live in a version member, `CO_Driver_Combined`, holding the 72 months of Historical Actual driver
values and the 96 months of native Univariate driver forecasts (2,016 cells; 12 series x 168 months).
`scripts/populate_driver_combined.py` copies them (gated, no Python forecast). It must be rebuilt if the driver
forecasts change. These cells are copies, not new predictions, and are never counted in the 2,592 inventory.
The audit checks the copy against its sources (max difference 5.8e-11).

### PAW variable-selection hierarchy behaviour

The manual configuration hit a hierarchy behaviour in the variable selection that made a dedicated combined
version the working route. The exact on-screen behaviour has not been described to Bob yet, so it is **not
recorded here**. Decision D9 in the final report asks for it so the TechZone lab notes are exact.

### Provenance

Code 3 means native PA forecast. The dialog does not write it; it was entered per saved month for demand
forecasts. Driver forecasts have no provenance cell. Code 6 is the Python seasonal-naive benchmark. A missing
code is not read as zero uncertainty or as a different code: the audit checks that provenance coordinates equal
prediction coordinates exactly.

### Rolling backtesting method

Three expanding windows (train 36, 48 and 60 months, hold out the following 12 months). Settings are held
constant across origins. Scoring is done in `scripts/audit_phase4.py`, independent of PAW: error is forecast
minus actual, MASE scales by the training months of each origin only, and all methods are scored on the same
36 months. The seasonal naive benchmark is recomputed from the same windows.

### VAR versus ARIMAX validation distinction

Production multivariate forecasts are ARIMAX on 72 observations with forecast future drivers. The multivariate
backtests are VAR on 36 to 60 observations with no future drivers. They are different models on different
inputs, so **the VAR backtests do not validate the production ARIMAX forecast**, and the ARIMAX preview
accuracy is in-sample, not holdout accuracy. A VAR-versus-Extended-Auto comparison is valid only as a comparison
of those two historical configurations.

### Why preview accuracy is flattering

The three drivers are the issuance-reason decomposition of demand and sum to 93 to 97% of it in every
card-month. The ARIMAX forecast equals about 1.04 to 1.06 times the sum of the three driver forecasts in every
month, so high in-sample accuracy mostly reflects an accounting relationship. See section 4.1 of the final
report.

### Confidence interval storage limitation

Interval bounds were not saved for any forecast. `Forecast Lower Bound` and `Forecast Upper Bound` are empty.
Missing bounds mean the uncertainty is unknown, not zero. Phase 5 safety stock should use backtest errors until
bounds are stored.

### Variable contributions

Reported model contributions (PAW):

| Card | New Account | Renewal | Replacement |
|---|---:|---:|---:|
| PVC Plastic | 34.70% | 37.50% | 27.80% |
| 13g Metal | 33.90% | 32.00% | 34.10% |
| 18g Metal | 40.06% | 32.70% | 27.23% |
| 18g Titanium | 32.63% | 36.87% | 30.49% |

These are model contributions as reported. They are not causal effects and not evidence of robustness: the
drivers are nearly collinear parts of the target (pairwise correlation 0.81 to 0.97, stable mix). They may be
shown on a dashboard with that caveat.

### Reproducing the audit

```bash
.venv/bin/python scripts/audit_phase4.py             # reads PA101, writes results/phase4_audit/, exit 1 if any check fails
.venv/bin/python scripts/audit_phase4.py --offline   # re-run on the saved snapshots
```

Results and the Phase 5 readiness assessment: [`phase4_final_validation_report.md`](phase4_final_validation_report.md).
