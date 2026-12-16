# TechZone lab guide

A hands-on lab that lets another engineer rebuild the Card Optimization model from this repository
and reproduce the numbers in `docs/demo_script.md`. About 3 to 4 hours, most of it the manual
forecasting in Planning Analytics Workspace (PAW).

## 0. Read this first: which environment

This project was built and validated on **Planning Analytics as a Service, database `PA101`, server
version 12.6.3**, using an **API key**. That is the only environment it has been tested on.

The TechZone entry found while writing this guide, the "Business Analytics Demo Server" (PAW
2.0.96, see the Seismic document "PA TechZone Environment Provisioning-Guide"), is a different
product build. Whether it supports this lab has **not been tested**. Before you commit time, check
three things:

| Check | Why it matters |
|---|---|
| It exposes a database you can create `CO_` cubes in, with the administrator role | Deployment creates dimensions, cubes, rules and a process |
| It accepts API-key authentication (`PA_USER=apikey`) and the `/api/<tenant>/v0/tm1/<database>/` URL form | `src/co_pa/config.py` only accepts that URL shape and refuses non-HTTPS |
| It has the native forecasting feature, including multivariate, and the Workspace content API | Phase 4 and Phase 7 depend on them. Forecasting availability differs by edition and engine |

If any answer is no, use a Planning Analytics as a Service tenant instead. If you find that the
TechZone server works, record what you changed in section 9 so the next person does not repeat the
check.

## 1. Learning goals

By the end you will have:

1. Deployed 21 dimensions, 13 cubes, 5 rule sets and 1 process, with a dry run first.
2. Loaded 2,004 input cells and checked them against the source.
3. Produced native forecasts in PAW and audited them.
4. Planned supplier orders for three strategies and three demand scenarios.
5. Reconciled the cube results to an independent Python calculation.
6. Populated a seven-tab Workspace book from code.

## 2. Setup (15 minutes)

```bash
git clone <this repository>
cd "<folder>"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
```

Edit `.env` (it is git-ignored): `PA_HOST`, `PA_TENANT_ID`, `PA_DATABASE`, `PA_API_KEY`,
`PA_USER=apikey`. Leave `PA_APPROVED_TARGET_DATABASE` unset for now. Never paste the key into chat,
a ticket or a commit.

**Checkpoint 1.**

```bash
.venv/bin/ruff check . && .venv/bin/pytest          # expect: All checks passed, 227 passed
.venv/bin/python scripts/connect.py --probe         # expect: Connection OK (read-only)
```

If the connection fails, use the exit-code table in `docs/deployment_guide.md` section 7.

## 3. Lab 1: Data and model (30 minutes)

```bash
.venv/bin/python scripts/generate_data.py           # local files under data/
.venv/bin/python scripts/deploy_model.py            # DRY RUN: read the plan
```

Read the plan. It should list 21 dimensions, 13 cubes, 5 rule sets and 1 process as "create". If it
reports an existing `CO_` object, stop: that object belongs to someone else and will not be adopted.

Now allow writing, on purpose, in `.env`: `PA_APPROVED_TARGET_DATABASE=<same as PA_DATABASE>`.

```bash
.venv/bin/python scripts/deploy_model.py --apply
.venv/bin/python scripts/load_data.py               # local check, no connection
.venv/bin/python scripts/load_data.py --apply       # 2,004 cells
.venv/bin/python scripts/validate_model.py          # expect: All checks passed
```

**Checkpoint 2.** `validate_model.py` prints non-empty counts of 576, 864, 100, 40, 24, 10, 12 and
378 for the eight input cubes, and ends with "All checks passed".

**Question.** Open `docs/architecture.md` section 7. Why are there no feeders, and what does that
cost? (Answer: decision 17, correctness over speed.)

## 4. Lab 2: Native forecasting in PAW (90 to 120 minutes)

This is the part code cannot do: no documented API creates a baseline forecast.

```bash
.venv/bin/python scripts/prepare_forecasting.py             # report only
.venv/bin/python scripts/prepare_forecasting.py --apply     # 8 views + benchmark
```

Then follow the click path in `docs/forecasting_guide.md` ("Click path in PAW" and the table under
"Phase 4 as built"), in this order:

| Stage | What | Saves to |
|---|---|---|
| 0 | Open `CO_Fcst_History` and test the Forecast function (record any error text) | nothing |
| 1 | Forecast the 12 driver series (univariate), 2019-01 to 2024-12 into 2025-01 to 2032-12 | `Univariate Forecast` in `CO_Demand_Drivers` |
| 2 | Univariate demand for the 4 cards | `Univariate Forecast` |
| 3 | Same, with outliers adjusted | `Univariate Outlier Adjusted` |
| 4 | Combine drivers, then multivariate | `Multivariate Forecast` |
| 5 | Univariate rolling backtests, 3 origins | `Backtest Univariate` |
| 6 | Multivariate rolling backtests, 3 origins | `Backtest Multivariate` |

For stage 4, run the combiner after stage 1 and before the multivariate forecast:

```bash
.venv/bin/python scripts/populate_driver_combined.py          # dry run
.venv/bin/python scripts/populate_driver_combined.py --apply  # 2,016 cells
```

**Gap in this guide.** The exact PAW screens for stage 4 (the variable-selection hierarchy
behaviour that made `CO_Driver_Combined` necessary) were never described to the author. Follow
`docs/forecasting_guide.md`, record what you see, and add it here.

PAW does not write the provenance code. After each saved demand forecast, write `3` to
`Provenance Code` for every saved month (forecasting guide, step 8).

**Checkpoint 3.**

```bash
.venv/bin/python scripts/audit_phase4.py       # expect: 41 pass, 0 fail
.venv/bin/python scripts/validate_forecasts.py
```

Expect 2,592 predictions and 1,440 provenance cells. A different count means a stage was missed;
the audit names which version.

**Your numbers will differ.** Native forecasts depend on the run. Your Approved Forecast, orders and
savings will not match the demo exactly. They should be of the same order, and Downside should still
lose against Traditional. If it does not, say so; that is a finding.

## 5. Lab 3: Approved Forecast, orders and financials (45 minutes)

Choose, per card, which native forecast is approved. The reference run used `Univariate Forecast`
for 13g Metal, 18g Metal and 18g Titanium, and `Univariate Outlier Adjusted` for PVC Plastic
(`SOURCE_BY_CARD` in `scripts/populate_approved_forecast.py`; decision D2 is provisional).

```bash
.venv/bin/python scripts/populate_approved_forecast.py            # dry run
.venv/bin/python scripts/populate_approved_forecast.py --apply     # 768 cells
.venv/bin/python scripts/plan_orders.py                           # plan and check, no write
.venv/bin/python scripts/plan_orders.py --apply                   # orders and supplier shares
.venv/bin/python scripts/validate_phase5.py                       # expect: 9 of 9 checks passed
.venv/bin/python scripts/analyze_phase6.py
.venv/bin/python scripts/validate_phase6.py                       # expect: 6 of 6 checks passed
```

**Checkpoint 4.** Both validators pass, with a cube-versus-Python difference of zero or rounding.
Open `results/phase6/summary.csv`. If you used the reference approved forecasts you should see Base
AI saving of about 41.8 million (3.41%).

**Questions.**
1. Why is the Base saving a best case? (`docs/phase6_report.md` section 5 and 6.)
2. Which part of the saving comes from the forecast? (13% in Base, 87% from the supplier split.)
3. Why does the AI strategy lose in Downside, and what would limit it?

## 6. Lab 4: Dashboard (30 minutes)

```bash
.venv/bin/python scripts/build_dashboard.py            # report only
.venv/bin/python scripts/build_dashboard.py --apply    # 24 CO_Dash_ views
.venv/bin/python scripts/validate_phase7.py --check-views   # expect: 57 of 57 checks passed
```

In Workspace, **create a new empty book named `CO Card Optimization` under `/shared` with seven
tabs**, named exactly: Executive Summary, Demand Forecast, Forecast Accuracy, Supplier Allocation & Purchasing, Inventory, Cost & Savings, Scenarios & Risk (`TAB_FOR_PAGE` in `src/co_pa/book_layout.py`). Code does not create books. Then:

```bash
.venv/bin/python scripts/build_book.py                 # read and check, no write
.venv/bin/python scripts/build_book.py --apply         # back up, one PUT, read back
```

Open the book and look at every tab. This is the only check of layout and text fit, and it is yours.
Turn two tables into charts by hand (select a widget, change its visualisation).

**Checkpoint 5.** Seven tabs, 24 table widgets, 15 text blocks, and the working capital tiles sitting
beside, not inside, the saving tiles.

## 7. Lab 5: Run the demo (30 minutes)

Pair up and run `docs/demo_script.md` end to end, timing it. Target: 12 to 14 minutes.

## 8. Clean up

Follow `docs/deployment_guide.md` section 5. Delete only objects in `results/manifest.json` (plus
the `CO_Fcst_` views, which it does not list). Delete the book yourself, and remove the API key
from `.env` and revoke it in the Workspace profile menu.

## 9. Lab notes to fill in

| Item | Your finding |
|---|---|
| Environment used and version | |
| Did the TechZone demo server work? What changed? | |
| PAW stage 4 screens (variable selection) | |
| Where your forecasts differ from the reference run | |
| Time each lab actually took | |
