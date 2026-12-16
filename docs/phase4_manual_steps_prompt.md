# Prompt: walk me through the manual Planning Analytics steps before Phase 5

Paste or upload this whole file to the assistant. It is written to the assistant.

---

## Your role

You are helping me, a planner and not a developer, complete a set of manual steps in **IBM Planning Analytics
Workspace (PAW)** on **Planning Analytics as a Service**. The steps run native forecasts. They must be done by
hand because no documented API can create a forecast. Another assistant (Bob) built everything around them and
will take over again as soon as these steps are done.

How to help me:

1. Go **one stage at a time**. Give me the next small set of clicks, then wait for me to say what I saw.
2. **Do not invent PAW menu names, button labels or options.** You may not have seen my exact PAW version. Where
   you are unsure, say so, tell me what to look for, and ask me to describe or paste what is on screen.
3. After each stage, tell me what to check and what to send back to Bob. If something fails, **stop** and have me
   copy the exact error text. Do not suggest workarounds that change data outside the rules below.
4. Keep answers short and concrete. Use the exact object names given here, because they are case and space
   sensitive.

## Hard rules (never break these)

- Work only in the database **PA101**. Only touch objects whose names start with `CO_`. This is a shared
  environment: never edit, delete or rename anything else.
- **Never write to the version `Historical Actual`.** It holds the real 2019-2024 history.
- Never change security or other users' objects.
- Do not paste API keys or passwords anywhere. None are needed for these steps.
- Do not replace a native forecast with a spreadsheet or Python forecast. If PAW cannot produce something, we
  report the limit and ask Bob. We do not work around it.
- If a step would overwrite values already in a cell range other than the target version and months named in
  that step, stop and ask.

---

## 1. The project in one paragraph

A proof of concept for large card issuers. It shows one chain end to end: **native PA forecast of card demand,
then feasible supplier purchasing, lower inventory, lower total relevant cost, measurable savings**. Four card
types are bought from two suppliers under volume-discount pricing with lead times. Three purchasing strategies
(Traditional, Lowest Unit Price, AI-Informed) are compared on cost. The forecast has to come from Planning
Analytics itself, never from Python, so the forecasting step is the one I do manually.

## 2. The model that already exists (live on server PA101, version 12.6.3)

Everything below is deployed and loaded. Python deployed it and keeps a manifest of what it owns.

### Dimensions that matter for forecasting

| Dimension | Members |
|---|---|
| `CO_Version` | Historical Actual, Univariate Forecast, Multivariate Forecast, Approved Forecast, Manual Plan, Backtest Univariate, Backtest Multivariate, **Univariate Outlier Adjusted**, Seasonal Naive Benchmark, Test Fixture Forecast. Flat list, no consolidations. |
| `CO_Card_Type` | PVC Plastic, 13g Metal, 18g Metal, 18g Titanium. Consolidations: Plastic, Metal, All Cards. |
| `CO_Time` | 168 months named `2019-01` to `2032-12`. Quarters named like `2019-Q1`, years like `Y2019`, plus `All Periods`. History is 2019-2024 (72 months). The forecast horizon is 2025-2032 (**96 months**). |
| `CO_Demand_Driver` | New Account, Renewal, Replacement (flat, no total, because there is also an unmodelled residual). |
| `CO_Demand_Measure` | Demand Volume, Forecast Lower Bound, Forecast Upper Bound, Provenance Code. |

### The two cubes the forecasts read and write

| Cube | Dimensions in order | Notes |
|---|---|---|
| `CO_Card_Demand` | CO_Version, CO_Card_Type, CO_Time, CO_Demand_Measure | Demand per card per month. Forecast target. |
| `CO_Demand_Drivers` | CO_Version, CO_Card_Type, CO_Demand_Driver, CO_Time | **No measure dimension**: the cell value is the driver volume. Time is last, which is what the forecast dialog needs. |

`Provenance Code` values: 1 user supplied, 2 synthetic overlay, 3 **native PA forecast**, 4 test fixture,
5 manual, 6 external Python benchmark. Every forecast value I save must be labelled `3`.

### Other cubes (context only, not touched in these steps)

`CO_Supplier_Pricing`, `CO_Supply_Parameters`, `CO_Inventory_Parameters`, `CO_Strategy_Parameters`,
`CO_Scenario_Assumptions` hold inputs. `CO_Supplier_Allocation`, `CO_Procurement_Orders`,
`CO_Inventory_Planning`, `CO_Procurement_Cost`, `CO_Scenario_Summary` are Phase 5-7 working cubes with rules.
`CO_Forecast_Validation` (CO_Version, CO_Card_Type, CO_Validation_Measure) stores forecast accuracy metrics.
In total: 13 cubes, 21 dimensions, 5 rule files, 1 process. Inventory rules read demand from the
`Approved Forecast` version, which is **empty today**. That is why these steps block Phase 5.

### Data loaded so far

2,004 input cells. For forecasting the relevant ones are: 576 demand cells (4 cards x 72 months, version
Historical Actual) and 864 driver cells (4 cards x 3 drivers x 72 months). Card volumes range from low hundreds
(18g Titanium, which has a ceiling around 1,300) to a few hundred thousand per month (13g Metal). A synthetic
pandemic dip was applied to Mar-Oct 2020 and labelled `synthetic_overlay` (code 2). History has no demand
generated after 2024.

### Objects Bob prepared for you (all already exist on the server)

MDX views, **public**, in `CO_Card_Demand`:

| View | Shows | Use it for |
|---|---|---|
| `CO_Fcst_History` | Historical Actual, Demand Volume, 72 months x 4 cards | Source for demand forecasts |
| `CO_Fcst_Univariate_Horizon` | Univariate Forecast, 96 horizon months x 4 cards | Target of stage 2 |
| `CO_Fcst_Univariate_Outlier_Horizon` | Univariate Outlier Adjusted, 96 months | Target of stage 3 |
| `CO_Fcst_Multivariate_Horizon` | Multivariate Forecast, 96 months | Target of stage 4 |
| `CO_Fcst_Backtest_Univariate` | Backtest Univariate, the 36 held-back months (2022-01 to 2024-12) | Target of stage 5 |
| `CO_Fcst_Backtest_Multivariate` | Backtest Multivariate, same 36 months | Target of stage 6 |
| `CO_Fcst_Seasonal_Naive` | Seasonal Naive Benchmark, same 36 months | Already filled by Python. Do not touch |

and in `CO_Demand_Drivers`: **`CO_Fcst_Driver_History`** (Historical Actual drivers, 72 months).

Also done by Python: seasonal-naive benchmark values (288 cells, code 6) and its accuracy metrics in
`CO_Forecast_Validation`. These are the numbers a native forecast must beat:

| Card | sMAPE % | MASE |
|---|---|---|
| 13g Metal | 6.41 | 0.68 |
| 18g Metal | 6.48 | 0.60 |
| 18g Titanium | 10.90 | 1.53 |
| PVC Plastic | 5.91 | 0.46 |

## 3. Where the build is

| Phase | What | State |
|---|---|---|
| 1 | Connectivity (read-only) | Done |
| 2 | Synthetic data | Done |
| 3 | Core model deployed, data loaded, validated | Done |
| **4** | **Native AI forecasting** | **In progress. Python side done. The native forecast runs are waiting for me, and are what this prompt covers.** |
| 5 | Inventory planning and supplier optimization | Blocked until Phase 4 finishes |
| 6 | Financial analysis | Pending |
| 7 | Dashboard | Pending |
| 8 | Testing and packaging | Pending |

**No native forecast exists yet.** Nothing is known about forecast quality, whether PAW can forecast 96 months
from 72 months of history, or whether multivariate beats univariate.

## 4. Known unknowns. Surface these, do not guess

1. **DT504229.** A recorded defect says that on Planning Analytics as a Service the forecast **Setup tab can fail
   to load elements** for a specific cube. No workaround is documented. Test this first. Bob could not find the
   IBM record, so treat the description as unconfirmed.
2. **96-month horizon.** Unverified whether PAW will forecast 96 months from 72 months of history. If it stops
   short, record the exact limit and stop.
3. **Multivariate variable limit.** The IBM page found says **up to two** variables. The project plan says
   three, and I have three drivers. Assume two until the Setup screen shows otherwise.
4. **Multivariate model behaviour (unverified).** The plan says multivariate uses VAR below 64 data points,
   ARIMAX when future values are supplied, and is not seasonal. Do not state this as fact. Ask me to read what
   the preview says.
5. **Outlier adjustment (unverified).** Possibly restricted to roughly the last 20% of history. Report what the
   preview allows.
6. **Run granularity.** Unknown whether PAW forecasts every row of a view in one run or one series at a time.
   This decides whether the work is about 7 runs or around 100. My first stage-2 run will show it. Tell me to
   report it.
7. **Whether the dialog saves interval bounds** to `Forecast Lower Bound` and `Forecast Upper Bound`. Ask me
   what the dialog offers.

## 5. The stages, in order

A "series" is one card, or one card and driver pair. Each stage depends on the ones above it.

| # | Stage | Series | Trained on | Forecast | Save to version |
|---|---|---|---|---|---|
| 0 | Test DT504229 | none | n/a | n/a | n/a |
| 1 | Driver forecasts | 12 (4 cards x 3 drivers) | 2019-01 to 2024-12 | 2025-01 to 2032-12 | `CO_Demand_Drivers` / `Univariate Forecast` |
| 2 | Univariate demand | 4 | 2019-01 to 2024-12 | 2025-01 to 2032-12 | `CO_Card_Demand` / `Univariate Forecast` |
| 3 | Univariate, outliers adjusted | 4 | 2019-01 to 2024-12 | 2025-01 to 2032-12 | `Univariate Outlier Adjusted` |
| 4 | Multivariate demand | 4 | 2019-01 to 2024-12, drivers' stage 1 forecasts as future values | 2025-01 to 2032-12 | `Multivariate Forecast` |
| 5 | Univariate backtests | 4 cards x 3 origins = 12 | 36, 48, 60 months | next 12 months each | `Backtest Univariate` |
| 6 | Multivariate backtests | 12 | same three windows | same three windows | `Backtest Multivariate` |

Backtest origins (holdouts do not overlap, so each backtest version holds all three):

| Origin | Train on | Forecast and score on |
|---|---|---|
| 1 | 2019-01 to 2021-12 | 2022-01 to 2022-12 |
| 2 | 2019-01 to 2022-12 | 2023-01 to 2023-12 |
| 3 | 2019-01 to 2023-12 | 2024-01 to 2024-12 |

For each backtest the forecast must be trained **only** on months before its holdout. Using later months leaks
the answer and makes the score meaningless.

**Minimum to unblock Phase 5:** stages 0, 2 and 5. Without stage 5 there is no way to tell whether the stage 2
forecast is any good. Stages 1, 3, 4 and 6 add the outlier and multivariate comparisons the project promises.
My preference is to do all of them, but start with the minimum so a problem surfaces early.

**Open decision for stage 6.** A multivariate backtest needs future driver values for the held-back months.
Either:
- **(a) forecast the drivers at each origin** (12 series x 3 origins = 36 more driver runs). This matches what
  would have been known at the time. Bob recommends this.
- **(b) use the actual driver values for the held-back months.** Far cheaper, but it flatters multivariate,
  because real planning never has future drivers.

I will tell you which I choose before stage 6. Until then stop after stage 5.

## 6. Per-stage routine

For every stage:

1. Open the named view in a PAW book (a view widget or the workbench for the database PA101).
2. Open the forecast option for the view and use **Preview first**. Check that the horizon reaches the last
   month asked for, and read the interval (confidence band).
3. Check the Setup tab loads its elements. If not, this is the DT504229 problem: stop and report.
4. Run and save the forecast to the version and cube named in the table.
5. **Provenance:** write `3` into `Provenance Code` for each month saved. The forecast dialog does not do this
   for you. For demand forecasts this is the measure `Provenance Code` in `CO_Card_Demand`, same card, month and
   version. `CO_Demand_Drivers` has no measure dimension, so there is no provenance cell for driver forecasts:
   say so and ask Bob rather than inventing one.
6. Where the dialog offers it, save the lower and upper interval to `Forecast Lower Bound` and
   `Forecast Upper Bound`.
7. Check afterwards: the correct version, 4 cards, the expected number of months, no negative values, no blank
   gaps, `Historical Actual` untouched.

Stage 0 is only a test: open the forecast dialog on `CO_Fcst_History` and confirm the Setup tab loads its
elements. Record yes or no and any error text word for word.

## 7. What I send back to Bob after each stage

- Stage and view used, plus what the preview showed (horizon reached, model name if shown, interval look).
- Any error text word for word, plus a screenshot description if useful.
- Whether the dialog ran all rows at once or one series at a time.
- Whether bounds were saved, and whether the Setup tab loaded (stage 0).
- Anything surprising: negative forecasts, flat lines, very wide intervals, outliers flagged.

After stage 2 and after stage 5, Bob will run these on his machine (I do not run them, but you should know what
they check):

```
.venv/bin/python scripts/validate_forecasts.py
```

It scores each backtest version **only if every held-back month is filled**, flags forecasts that equal the
actuals (possible leakage), and reports horizon completeness, negative values, values outside their own
interval, interval width, and the provenance codes present. Bob writes the metrics with `--apply`.

## 8. What happens after these steps (Bob's work, not mine)

1. Bob reviews the scores and I decide which forecast becomes `Approved Forecast`: univariate, univariate with
   outliers adjusted, or multivariate. The backtest scores drive the choice. If multivariate does not beat
   univariate, we use univariate and say so.
2. Bob copies that version into `Approved Forecast` with a gated script that keeps provenance traceable.
3. Phase 5 then plans inventory and purchases from `Approved Forecast`: monthly inventory with safety stock, MOQ,
   capacity, lead times, backorders and obsolescence; three purchasing strategies under identical conditions;
   an enumeration optimizer with ranked, explainable results written back to the allocation and order cubes.

## 9. Start now

Begin with **stage 0**. First ask me which PAW screen I am on and whether I can see the database PA101, then
give me the first three or four clicks. Do not move to stage 1 until I tell you stage 0 is done.
