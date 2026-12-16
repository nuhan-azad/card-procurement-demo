# Dashboard guide (Phase 7)

This guide covers the seven-page Planning Analytics Workspace (PAW) book for the card optimization
model. The views, MDX queries and KPI definitions exist on PA101, and the book is generated from them.

> **The seven pages are a proposal.** The brief that lists the pages is not in the repository, so
> the pages below were chosen to follow the Phase 6 story. If your brief names different pages,
> the views can be re-grouped without changing any definition (see "Adapting to the brief").

## 1. What can be automated

| Capability | Status | Evidence |
|---|---|---|
| Create cube views the book reads from | **Done.** 24 `CO_Dash_` views on PA101 | `scripts/build_dashboard.py --apply`, 24 of 24 views equal their MDX |
| List Workspace content | **Verified, read-only** | GET on `/api/v1/content/assets(path='shared')/assets` returned 200 |
| Read a book's layout | **Verified** | GET `/api/v1/content/assets('<id>')/content` returns the book JSON |
| Write a book's layout | **Done, on one book only** | PUT to the same `/content` URL (the `Allow` header lists PUT). 201, then read back identical |
| Create a new book through the API | **Not attempted** | The book `CO Card Optimization` was created by you with its seven empty tabs |
| Chart widgets | **Not generated** | No chart widget was ever saved by hand, so the format is unknown. Tables only |

### How the book is built

The book `/shared/CO Card Optimization` holds seven tabs. You added one view widget, one more
view widget and one text widget by hand on the first tab. Those showed the JSON that Workspace
writes. `src/co_pa/book.py` rebuilds that JSON from the MDX of each `CO_Dash_` view. A test
(`tests/unit/test_phase7_book.py`) regenerates your two saved view widgets and checks that the
query state inside them is identical, so the generator matches what Workspace itself wrote.

- `scripts/build_book.py` reads the book, generates the seven tabs and reports. Nothing is sent.
- `scripts/build_book.py --apply` backs up the current book to `dashboards/book/backups/`,
  then sends one PUT, then reads the book back and compares it.
- Guards (`src/co_pa/book_writer.py`): the approved-database gate must pass; the asset must be at
  exactly `/shared/CO Card Optimization` and be a book; tab titles and ids must be unchanged.
  Nothing is added, renamed or deleted, and no other Workspace asset is touched.
- Re-running replaces the widgets it generated, so it is safe to repeat. Edit the layout in
  `src/co_pa/book_layout.py` (positions, text) and re-run.

Your three sample widgets on Executive Summary were replaced by the generated ones. The book as
you saved it is kept in `dashboards/book/sample_widgets_book.json`.

## 2. Check the book in Workspace

1. Open `https://<host>/?perspective=dashboard&path=/shared/CO Card Optimization`.
2. Visit each tab and check that every table loads and the text is readable.
3. The tables are cube viewers. To make a chart, select the widget and change its visualization.
   Suggested types are in section 4. Save the book after any change in Workspace.
4. If you edit the book in Workspace, running `build_book.py --apply` again will replace the
   generated widgets on every tab. Edit `book_layout.py` instead, or skip the re-run.

The MDX for every view is in `dashboards/mdx/`, the page definition in
`dashboards/dashboard_spec.json`, and the KPI definitions in `dashboards/kpis.csv`.

## 3. Wording rules for the whole book

These come from the Phase 6 report. Keep them on the page, not only in this guide.

1. **Cost saving is the headline.** Put **working capital released** in its own tile beside it.
   Never add the two, never label the sum.
2. **Show Base beside Downside.** Base (3.41%, 41.8M) is a best case. Downside (-0.76%, -8.0M)
   loses money against Traditional.
3. **Say where the saving comes from.** In Base, 87% (36.6M of 41.8M) comes from the supplier
   split and 13% (5.2M) from forecast and safety stock.
4. **The Seasonal Naive Benchmark is a yardstick**, calculated outside Planning Analytics. It is
   never a forecast, and no demand after 2024 comes from it.
5. **Forecast uncertainty is unknown.** The lower and upper bound measures are empty. Do not draw
   bands and do not show zero.
6. **Prices and shares are monthly values.** Never sum a unit price or an allocation share over
   months or years.

## 4. The seven pages

Numbers below are the reference run (Base demand unless stated).

### Page 1. Executive summary
*How much does AI-Informed purchasing save, and how sure are we?*

| Widget | View (cube `CO_Scenario_Summary`) | Suggested visual |
|---|---|---|
| Saving tiles (Base, Upside, Downside) | `CO_Dash_01_Headline_Saving` | Three KPI tiles |
| Working capital tiles | `CO_Dash_01_Working_Capital` | Three KPI tiles, placed beside the saving tiles |

| KPI | Base | Upside | Downside |
|---|---:|---:|---:|
| Cost saving | 41.8M | 38.5M | -8.0M |
| Cost saving percent | 3.41% | 2.78% | -0.76% |
| Working capital released | -0.7M | +5.9M | -7.6M |

Add a text widget: "Base is a best case. 87% of the Base saving comes from the supplier split."

### Page 2. Demand forecast
*What demand do we plan for, and where does it come from?*

| Widget | View (cube `CO_Card_Demand`) | Suggested visual |
|---|---|---|
| Annual demand by version | `CO_Dash_02_Annual_By_Version` | Line chart |
| History and approved forecast by card | `CO_Dash_02_History_And_Approved_By_Card` | Line chart or table |
| Provenance check | `CO_Dash_02_Provenance_Check` | Small table, expect 3 everywhere |

Reference: history 15.44M (2022), 15.85M (2023), 16.18M (2024); Approved Forecast 16.41M (2025).
Multivariate runs 46 to 53% above history for 18g Metal and 18g Titanium; say so in a note.

### Page 3. Forecast accuracy
*How good are the native forecasts against a simple yardstick?*

| Widget | View (cube `CO_Forecast_Validation`) | Suggested visual |
|---|---|---|
| Metrics per card and method | `CO_Dash_03_Backtest_Metrics` | Table |
| MASE per card and method | `CO_Dash_03_MASE_By_Version` | Clustered bar |

Over 36 holdout months no native method beats the benchmark, except Univariate on 18g Titanium,
which is modestly better. A MASE above 1 means worse than the yardstick.

### Page 4. Supplier allocation and purchasing
*How is the volume split between suppliers, and what does it cost?*

| Widget | View | Suggested visual |
|---|---|---|
| Allocation share by month (18g Metal) | `CO_Dash_04_Share_By_Month` (`CO_Supplier_Allocation`) | Line chart |
| Purchase cost by supplier and year | `CO_Dash_04_Purchase_Cost_By_Year` (`CO_Procurement_Orders`) | Stacked column |
| Order quantity by supplier and year | `CO_Dash_04_Order_Quantity_By_Year` | Stacked column |
| Unit price at each December | `CO_Dash_04_Unit_Price_December` | Table (a price is a point value) |

### Page 5. Inventory
*How much stock do we hold, and do we still serve demand?*

| Widget | View | Suggested visual |
|---|---|---|
| Month-end inventory | `CO_Dash_05_Ending_Inventory_Monthly` (`CO_Inventory_Planning`) | Line chart |
| Month-end backorder | `CO_Dash_05_Ending_Backorder_Monthly` | Line chart (all zero in Base: say "no backorders") |
| Service level and inventory by strategy | `CO_Dash_05_Inventory_KPIs` (`CO_Scenario_Summary`) | Table |
| Per-year view for AI-Informed | `CO_Dash_05_Inventory_By_Year` | Column chart |

### Page 6. Cost and savings
*Where does the saving come from, and when does it arrive?*

| Widget (cube `CO_Scenario_Summary`) | View | Suggested visual |
|---|---|---|
| Cost by category and strategy | `CO_Dash_06_Cost_Breakdown` | Stacked bar |
| Saving by category | `CO_Dash_06_Savings_By_Category` | Waterfall or bar |
| Saving by year | `CO_Dash_06_Savings_By_Year` | Column plus line (cumulative) |
| Saving by card | `CO_Dash_06_Savings_By_Card` | Bar |
| Running saving by month, 3 scenarios | `CO_Dash_06_Cumulative_Savings_Monthly` | Line chart |
| Cash view including inventory change | `CO_Dash_06_Cash_View` | Table, labelled "cash view, not the headline" |

Purchase savings are positive while holding and obsolescence savings are slightly negative:
AI-Informed holds a little more stock. Show that, do not hide it.

### Page 7. Scenarios and risk
*How does the answer change if demand turns out differently?*

| Widget (cube `CO_Scenario_Summary`) | View | Suggested visual |
|---|---|---|
| Saving percent, strategy by scenario | `CO_Dash_07_Saving_Percent_Matrix` | Heat-map table |
| Saving, strategy by scenario | `CO_Dash_07_Saving_Matrix` | Table |
| Total cost, strategy by scenario | `CO_Dash_07_Total_Cost_Matrix` | Table |

Add text widgets for the 87% / 13% split and the sensitivity range. The split and the
sensitivity tables are not in a cube; take them from `results/phase6/decomposition.csv` and
`results/phase6/sensitivity.csv`, or read them from `docs/phase6_report.md`.

## 5. Checks you can run

```bash
.venv/bin/python scripts/build_dashboard.py              # report only, rewrites local assets
.venv/bin/python scripts/validate_phase7.py --check-views  # read-only, 57 checks
.venv/bin/python scripts/probe_workspace_api.py          # read-only list of /shared
.venv/bin/python scripts/build_book.py                   # generate and check the book, no write
.venv/bin/python scripts/build_book.py --apply           # back up, write, read back
```

`validate_phase7.py` runs all 24 queries, checks that the nine headline KPIs equal
`results/phase6/key_numbers.json`, and checks each server view returns exactly what its MDX
returns. Its report is `dashboards/validation.json`.

## 6. Adapting to the brief

Each page is a list of views in `src/co_pa/dashboard.py`. To add or move a view, edit one function
there (`_page1` to `_page7`), add its position in `src/co_pa/book_layout.py`, run
`scripts/build_dashboard.py --apply`, then `scripts/build_book.py --apply`, then re-run the validation.
The writer only creates or replaces views whose name starts with `CO_Dash_`; it never deletes.

## 7. Known limits

- Only table and text widgets are generated. Charts are a click in Workspace (section 2).
- Whether each tab looks right on screen has not been checked by code. Please look at it.
- The book itself is created by you, not by code (section 1).
- Page 7's decomposition and sensitivity are files, not cube data.
- Backorder is zero in the reference plan, so that chart is flat by design.
- The views read the model as deployed. If the model is redeployed with different members, run
  `build_dashboard.py`; it checks every view against the model before writing.
