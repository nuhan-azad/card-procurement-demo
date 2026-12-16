# Project Status

| Phase | Sub-task | Status |
|---|---|---|
| 1 | Environment setup and connectivity (read-only) | Complete. Live read-only run against PA101 succeeded. |
| 2 | Synthetic data | Implemented and validated locally. **Awaiting review of profiling findings.** |
| 3 | Core TM1 model | Complete. Deployed to PA101, data loaded (2,004 cells), live validation passed. |
| 4 | Native AI forecasting | Complete. Approved Forecast populated and Multivariate provenance gap closed in Phase 5 (decisions D1, D2 need your confirmation). See `docs/phase4_final_validation_report.md`. |
| 5 | Inventory planning and supplier optimization | Complete and validated on PA101 (9 of 9 checks, 182 tests). See `docs/phase5_report.md`. |
| 6 | Financial analysis | Complete and validated on PA101 (6 of 6 checks, 8,910 cells, 200 tests). See `docs/phase6_report.md`. |
| 7 | Dashboard | Views, KPIs and guide complete; 24 views live on PA101 (57 of 57 checks, 213 tests). **The book is built by hand; awaiting your review.** See `docs/dashboard_guide.md`. |
| 8 | Testing, documentation and packaging | Complete, awaiting your review. 227 tests pass, lint clean, every live validator passes. See `docs/validation_report.md`. |

## Phase 1 notes

- Local validation: fresh-venv install, `py_compile`, `ruff check`, `ruff format --check`,
  50 unit tests (mocked 401, 403, 404, timeout, TLS and unexpected errors), secret and
  `verify=False` grep.
- No remote call has been made. No remote write code exists.
- Next step for the user: create `.env` from `.env.example`, then run
  `.venv/bin/python scripts/connect.py --probe`. Then review the output (including what already
  exists in PA101) before approving Phase 2.

## Phase 2 notes

- Added numpy 2.5.5 and pandas 3.1.2 (verified on Python 3.14.7). 80 unit tests passing, `ruff check` and `ruff format` clean.
- Synthetic data covers only supplier, inventory, receipts, strategy and scenario assumptions. No demand or driver values after 2024.
- Originals in `Final CSV Files/` untouched; raw copies have identical SHA-256 checksums.
- Review `docs/history_profile_findings.md` (probable clipping, weak pandemic dip, outliers) and `docs/data_dictionary.md` assumptions.
- 13g Metal 400,000 ceiling corrected by the user; reasons file rescaled to match (16 rows). Pre-fix copies in `data/historical/superseded/`. 83 tests pass.
- 18g Titanium 1,300 ceiling corrected by the user (5 months, values within about 3% of 1,300); 20 reason rows rescaled to match. Pre-fix copies in `data/historical/superseded/`.
- Pandemic overlay added on request (Mar-20 to Oct-20, 32 card-months, labelled `synthetic_overlay`, audit file, can be disabled). 93 tests pass.
- Phase 1 live check passes: PA101, version 12.6.3, Admin group, no cubes or `CO_` objects yet. 

## Phase 3 notes

- Local definitions: 21 dimensions (CO_Time generated, 168 months), 13 cubes, 5 rule files, 1 TI process (`CO_Clear_Order_Slice`, compiled but never run). See `docs/architecture.md`.
- 143 unit tests pass (50 Phase 1, 43 Phase 2, 50 Phase 3), `ruff check` and `ruff format` clean.
- Deployed to PA101 via `scripts/deploy_model.py --apply`: 21 dimensions, 13 cubes, 5 rule sets, 1 TI process created. All project-owned objects recorded in `results/manifest.json`.
- Loaded 2,004 input cells via `scripts/load_data.py --apply`:
  - `CO_Card_Demand`: 576 cells (historical actuals Jan 2019 to Dec 2024 for 4 card types)
  - `CO_Demand_Drivers`: 864 cells (New Account, Renewal, Replacement)
  - `CO_Supplier_Pricing`: 100 cells (Order Threshold and Unit Cost across 7 tiers)
  - `CO_Supply_Parameters`: 40 cells (Lead Time, Monthly Capacity, MOQ, Contract Terms)
  - `CO_Inventory_Parameters`: 24 cells (Initial Inventory, Carrying Cost, Obsolescence Rate, Storage Cost, Shortage Penalty, Reference Unit Value)
  - `CO_Strategy_Parameters`: 10 cells (Preset allocations and policies)
  - `CO_Scenario_Assumptions`: 12 cells (Demand multipliers for Base, Upside, Downside)
  - `CO_Procurement_Orders`: 378 cells (Scheduled receipts)
- Live server validation passed via `scripts/validate_model.py`:
  - 13 cubes verified with correct dimension order
  - Server-side rule syntax check (`CheckRules`) passed with 0 errors across all rule files
  - Expected non-empty cell counts match exactly on the server
  - Zero-volume unit pricing formula evaluated on TM1 matches Tier 1 baseline price
- Ready for Phase 4 (Native AI Forecasting).

## Phase 4 notes

- Added version `Univariate Outlier Adjusted` and provenance code 6 (external Python benchmark). Deployed additively; `deploy_model.py` also re-applied `CO_Clear_Order_Slice` (compiled, never run). The server adds a generated-statements header to stored process code, which made every dry run report it as changed; the planner now ignores that header (fixed in `src/co_pa/deploy.py`).
- Created 8 `CO_Fcst_` MDX views, wrote the seasonal-naive benchmark (288 cells) and its metrics (28 cells). The benchmark is a yardstick, never a native forecast.
- Finding: only `RunBaseline`, `BaselineStatus` and `ResetBaseline` are documented; `BaselineStatus` answers on PA101 with the API key. `RunBaseline` and `ResetBaseline` were not called. Baseline forecasts cannot be created by API.
- **Not done:** all native forecast runs, native backtests, the DT504229 test and the 96-month horizon test. Follow `docs/forecasting_guide.md`, then run `scripts/validate_forecasts.py`.
- 165 unit tests pass, `ruff check` and `ruff format` clean.
- All seven manual native stages were completed in PAW. Final read-only audit (`scripts/audit_phase4.py`): 2,592 predictions present, 1,056 of 1,440 provenance cells (Multivariate Forecast has none), Historical Actual and `CO_Driver_Combined` exact, Approved Forecast empty, `CheckRules` clean. 170 tests pass.
- Finding: no native method clearly beats the seasonal naive benchmark over 36 holdout months; only Univariate on 18g Titanium does, modestly. Multivariate preview accuracy is largely an identity, because the drivers decompose demand.
- Nothing was written to PA101 by the audit. Approved Forecast was not populated.

## Phase 6 notes

- Added 17 measures and rules to `CO_Scenario_Summary` (category, annual and cumulative savings, inventory value, terminal treatment, working capital released, cost per card). Added `src/co_pa/financials.py`, `scripts/analyze_phase6.py`, `scripts/validate_phase6.py`. No input data written.
- Base saving of AI-Informed is 41.8 million (3.41%); Upside 38.5 million (2.78%); Downside -8.0 million (-0.76%). 87% of the Base saving is the supplier split, not the forecast. See `docs/phase6_report.md` sections 3, 5 and 6.
- The reconciliation caught a wrong first version of the inventory-value rules (balances summed over time). Fixed before sign-off.
- Needs your view: whether to quote Base without the Downside, and whether to add a "smart buyer" benchmark (report section 9).

## Phase 7 notes

- Seven pages proposed, because the brief that lists them is not in the repository: executive summary, demand forecast, forecast accuracy, supplier allocation, inventory, cost and savings, scenarios and risk. If your brief differs, re-group the views (guide section 6).
- Added `src/co_pa/dashboard.py` (pages, 24 MDX views, 16 KPI definitions), `scripts/build_dashboard.py`, `scripts/validate_phase7.py`, `src/co_pa/workspace_api.py` and `scripts/probe_workspace_api.py`. Local assets are in `dashboards/`.
- Created 24 public `CO_Dash_` views on PA101 and recorded them in the manifest. Nothing else was written. Every query runs, the nine headline KPIs equal `results/phase6/key_numbers.json`, and each server view returns what its MDX returns (57 of 57 checks).
- Workspace content API: reading is verified on PA101 (a session cookie from the API key lists `/shared`). You then created the book `/shared/CO Card Optimization` (7 empty tabs) and authorised me to build in it. I read its layout JSON (GET `/content`), you saved three sample widgets, and I decoded them.
- Wrote the book: `src/co_pa/book.py` rebuilds the widget JSON from each view's MDX and matches your two saved widgets exactly (tested). `scripts/build_book.py --apply` backed up the book and sent one PUT; the book read back identical. Now 24 view widgets (all 24 views, once each) and 15 text blocks across the 7 tabs. Tabs, ids and titles are unchanged. Nothing else in Workspace was touched.
- Page 7's decomposition and sensitivity tables are read from `results/phase6/*.csv`, not typed in. Page notes come from `dashboard.py`, so the wording rules stay in one place.
- **Not done, needs you:** open the book and check how each tab looks (nothing checks layout or text fit). Widgets are tables; charts are a click in Workspace (no chart widget was ever saved by hand, so the format is unknown).
- Your three sample widgets on Executive Summary were replaced by generated ones. Your saved version is `dashboards/book/sample_widgets_book.json`; the pre-write book is in `dashboards/book/backups/`.
- `ensure_views` now takes a prefix (default still `CO_Fcst_`); it refuses any name outside the prefix it is given.
- Needs your view: the real list of seven pages (the tab names you chose match the proposal), and how the tabs look on screen.

## Phase 8 notes

- 227 tests pass; `ruff check` and `ruff format --check` clean on 72 files. Live read-only run on PA101: `validate_model` all pass, `audit_phase4` 41 of 41, `validate_phase5` 9 of 9, `validate_phase6` 6 of 6, `validate_phase7 --check-views` 57 of 57. Nothing was written to the server.
- Found and fixed two stale checks, not model faults: `validate_model.py` assumed zero annual volume for `Unit Price` (false since Phase 5; now compares with the tier for the volume on the server, all 8 pairs match), and `audit_phase4.py` expected Approved Forecast empty (now 0 or 768 cells). Fixed 3 long lines in `scripts/populate_driver_combined.py`, output unchanged.
- Added `docs/validation_report.md`, `docs/deployment_guide.md` (order, safety, backup, cleanup, limitations, troubleshooting), `docs/demo_script.md` (12 to 14 minutes) and `docs/techzone_lab.md`. README refreshed.
- No cleanup script exists, by design. The manifest lists 24 `CO_Dash_` views but not the 8 `CO_Fcst_` views; the guide says so.
- Not verified: the TechZone "Business Analytics Demo Server" (PAW 2.0.96) was found in Seismic but never tried; the lab guide says to check it first. The PAW screens for the multivariate variable selection were never described, so that lab step has a marked gap.
- Needs you: the open items in `docs/validation_report.md` section 5 (nine items), chiefly the real list of seven pages, how the book looks on screen, decisions D1 and D2, and whether to quote Base without Downside.
- The repository has no commits yet.

## Phase 5 notes

- Wrote 768 Approved Forecast cells (native values copied, nothing forecast in Python) and 384 Multivariate provenance cells. Read back exactly.
- Fixed B1: a `C:` rule is ignored when an `N:` rule exists for the measure. Inventory balances and `Unit Price` are now single rules. Redeployed, `CheckRules` clean.
- Fixed `CO_Clear_Order_Slice` (it aborted on first run because of temporary subsets) and redeployed.
- Added `src/co_pa/planner.py`, `scripts/plan_orders.py`, `scripts/populate_approved_forecast.py`, `scripts/validate_phase5.py`. Wrote 6,346 order cells and 1,536 share cells, read back exactly.
- Cube results equal the independent Python reference for 36 strategy, scenario and card series (difference 0). 182 tests pass.
- Base saving of AI-Informed against Traditional is 3.41%, a best case. Under Downside the AI strategy costs 0.76% more. Most of the Base saving comes from the supplier split, not from the forecast. See `docs/phase5_report.md` sections 4 and 6.

## Architecture decision log

| # | Decision | Value |
|---|---|---|
| 1 | Baseline | Fresh project folder; lessons learned only |
| 2 | Supplier discounts | All-units, by annual volume; below lowest threshold uses lowest-tier price; MOQ separate |
| 3 | Shortages | Backordered with per-card-month penalty, same for every strategy |
| 4 | Order planning basis | Base forecast; Upside and Downside are stress tests |
| 5 | Demand after 2024 | Not generated; comes only from native PA forecasts; validation is a backtest in 2019 to 2024 |
| 6 | Card portfolio | 4 cards (PVC Plastic, 13g Metal, 18g Metal, 18g Titanium); card dimension configurable |
| 7 | Forecast horizon | 96 months (Jan 2025 to Dec 2032) required; 12 to 72 month options also supported |
| 8 | Holding cost | Capital cost only |
| 9 | Version control | Separate git repository in this folder (home directory is one large repo) |
| 10 | Python | System Python 3.14.7 |
| 11 | Target database | PA101; no remote write without approved dry run and explicit approval |
| 12 | Modeling workbench | Created manually by the user in PAW; not created by Python |
| 13 | Auth (Phase 1) | PA API key via TM1py basic mode, user `apikey`, `verify=True`, `async_requests_mode=True` |
| 14 | Dependencies (Phase 1) | TM1py 2.5.0, python-dotenv 1.2.4, PyYAML 6.0.4; dev: ruff 0.17.6, pytest 9.2.0 |
| 15 | Config precedence | Process environment, then `.env`, then `config/environment.yaml` |
| 16 | Write gate | `approved_target_database` must equal the connected database; default is dry-run |
| 17 | Feeders (Phase 3) | None written, no `SKIPCHECK`; correctness over speed (architecture section 7) |
| 18 | Contract year (Phase 3) | Calendar only; other start months are refused |
| 19 | Time arithmetic (Phase 3) | `Lag n` attributes on CO_Time instead of `DIMIX` |
| 20 | Ownership (Phase 3) | An existing `CO_` object not recorded as deployed in the manifest blocks deployment; it is never adopted |
| 21 | Valuation (Phase 3, settled Phase 6) | Reference Unit Value for every strategy; price-paid valuation and storage cost are what-ifs only |
| 22 | Rule layout (Phase 5) | One unqualified rule per measure; no measure has both `N:` and `C:` rules |
| 23 | Order policy (Phase 5) | Order-up-to with inventory-position feedback; same constraints for every strategy; Base reported as best case |
| 24 | Working capital (Phase 6) | Reported separately, never added to savings; net-of-inventory-build saving is a second view |
| 25 | Dashboard build (Phase 7) | Views and KPIs by code. The book is created by the user and populated by code through one guarded PUT, after the user saved sample widgets so the JSON was learned from real output rather than invented. Everything else in Workspace stays read-only |
| 26 | View prefixes (Phase 7) | `CO_Fcst_` for forecasting, `CO_Dash_` for dashboards; one writer, each caller passes its own prefix |
