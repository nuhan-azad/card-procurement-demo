# Deployment guide

How to build the Card Optimization model on a Planning Analytics as a Service database, run it,
check it, back it up and remove it. Everything here is gated: scripts report only unless you pass
`--apply`, and `--apply` is refused unless `PA_APPROVED_TARGET_DATABASE` equals the database you
are connected to.

## 1. Prerequisites

| Need | Detail |
|---|---|
| Python | 3.14 (developed on 3.14.7) |
| Database | A PA as a Service database where you can create cubes, dimensions, rules and processes. Developed on `PA101` |
| API key | Profile menu, Manage API Keys, Generate key. Shown once. Put it only in `.env` |
| Workspace | Planning Analytics Workspace, for the native forecasts (Phase 4) and the book (Phase 7) |
| Empty `CO_` namespace | An existing `CO_` object that this project's manifest does not list blocks deployment. It is never adopted or overwritten |

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env      # edit; git-ignored
```

In `.env` set `PA_HOST`, `PA_TENANT_ID`, `PA_DATABASE`, `PA_API_KEY` and `PA_USER=apikey`. To allow
writes, also set `PA_APPROVED_TARGET_DATABASE` to the same value as `PA_DATABASE`. Leave it unset to
stay read-only. Details: [`README.md`](../README.md).

## 2. Order of deployment

Run each step without `--apply` first and read the report.

| # | Step | Command | Writes to the server |
|---|---|---|---|
| 1 | Check the connection | `scripts/connect.py --probe` | No |
| 2 | Generate local data | `scripts/generate_data.py` | No (writes `data/`) |
| 3 | Deploy the model | `scripts/deploy_model.py` then `--apply` | 21 dimensions, 13 cubes, 5 rule sets, 1 process |
| 4 | Load inputs | `scripts/load_data.py` then `--apply` | 2,004 input cells |
| 5 | Check the model | `scripts/validate_model.py` | No |
| 6 | Prepare forecasting | `scripts/prepare_forecasting.py` then `--apply` | 8 `CO_Fcst_` views, benchmark cells |
| 7 | **Native forecasts in PAW** | By hand, see `docs/forecasting_guide.md` | Done in Workspace |
| 8 | Combine drivers (needed by the multivariate run, so do it between the driver forecasts and the multivariate step) | `scripts/populate_driver_combined.py` then `--apply` | 2,016 cells |
| 9 | Audit forecasts | `scripts/audit_phase4.py`, `scripts/validate_forecasts.py` | No |
| 10 | Approved Forecast | `scripts/populate_approved_forecast.py` then `--apply` | 768 cells |
| 11 | Plan orders | `scripts/plan_orders.py` then `--apply` | 6,346 order cells, 1,536 share cells |
| 12 | Check Phase 5 | `scripts/validate_phase5.py` | No |
| 13 | Financial analysis | `scripts/analyze_phase6.py`, `scripts/validate_phase6.py` | No |
| 14 | Dashboard views | `scripts/build_dashboard.py` then `--apply` | 24 `CO_Dash_` views |
| 15 | Book | Create an empty book with seven tabs by hand, then `scripts/build_book.py` and `--apply` | One book, one PUT |
| 16 | Check the dashboard | `scripts/validate_phase7.py --check-views` | No |

Step 7 cannot be automated: no documented API creates a baseline forecast. Step 8 sits inside it: the
driver forecasts come first, then the combined version, then the multivariate run (see the click
path in `docs/forecasting_guide.md`). Step 15 needs a book you create yourself; the script fills it
and never creates, renames or deletes tabs.

If you redeploy the model (step 3) after step 11, re-run steps 5, 12, 13 and 16. Phase 6 added
rules to `CO_Scenario_Summary`, so redeploying also refreshes those.

## 3. Safety design

- **Dry run by default** on every writing script. `--apply` needs the approved database to equal the
  connected one (`src/co_pa/deploy_safety.py`).
- **Ownership manifest.** `results/manifest.json` lists the dimensions, cubes, rule sets, process and
  `CO_Dash_` views this project created (21, 13, 5, 1 and 24). Deployment and loading refuse to change
  an object that is not in it. The 8 `CO_Fcst_` views are **not** in the manifest; they are guarded
  by their name prefix only, so find them by that prefix when cleaning up.
- **Additive.** No script deletes anything on the server. Loading sets individual cells and never
  clears a cube, view or slice. The one process, `CO_Clear_Order_Slice`, zeroes `Order Quantity` of one
  strategy and scenario slice, and is used only by `plan_orders.py`.
- **Prefixes.** Everything created starts with `CO_`. Views start with `CO_Fcst_` or `CO_Dash_`, and
  the view writer refuses any name outside the prefix it is given.
- **TLS** verification is always on. Secrets are masked in output.

## 4. Backup and export

The server is changed only by the steps above, and most of what it holds can be rebuilt from this
repository. What cannot be rebuilt is what you did by hand.

| What | Rebuildable from the repository? | How to keep a copy |
|---|---|---|
| Dimensions, cubes, rules, process | Yes (`model/`, step 3) | The repository |
| Input data | Yes (`data/`, step 4) | The repository. Originals are in `Final CSV Files/` |
| Native forecasts (2,592 predictions) | **No.** Made by hand in PAW | `scripts/audit_phase4.py` writes `results/phase4_audit/CO_Card_Demand_snapshot.csv` and `CO_Demand_Drivers_snapshot.csv`. Re-run after any forecast change and keep the files |
| Approved Forecast, orders, shares | Yes, from the native forecasts (steps 10 and 11) | `results/phase5/` |
| Financial results | Yes (step 13) | `results/phase6/` |
| `CO_Dash_` views | Yes (step 14) | `dashboards/mdx/` |
| The Workspace book | Partly: layout is regenerated (step 15), your edits in Workspace are not | `build_book.py --apply` saves the current book to `dashboards/book/backups/` before every write. Your hand-saved sample is `dashboards/book/sample_widgets_book.json` |

Also take a database backup through your tenant's normal administration, if you have one. This
project has no code that calls a server backup, and none was tested.

**Restore the book:** the backups are the book's layout JSON. Restoring one is a PUT of that JSON to
the same `/content` URL, which `book_writer.py` does for the generated layout. There is no restore
script; ask before doing it by hand.

**Export a result to a file:** open a `CO_Dash_` view or any cube view in Workspace and export it
from the widget menu, or use the local result files in `results/`.

## 5. Safe cleanup (project-owned objects only)

There is no clean-up script, on purpose: this project never deletes. To remove the project, delete
by hand, in Workspace or in your usual TM1 administration tool, **only** objects listed in
`results/manifest.json`, and check the name starts with `CO_`.

Suggested order, because cubes depend on dimensions:

1. Take the backups in section 4.
2. Delete the Workspace book `/shared/CO Card Optimization` (your own asset).
3. Delete the 24 `CO_Dash_` views (in the manifest) and the 8 `CO_Fcst_` views (not in it, so list
   them by prefix; names are in `docs/forecasting_guide.md`).
4. Delete the process `CO_Clear_Order_Slice`.
5. Delete the 13 `CO_` cubes. Their rules go with them.
6. Delete the 21 `CO_` dimensions.
7. Delete your local `results/manifest.json`, so a later deployment does not think the objects exist.

Do not delete `Sandboxes` or any dimension or cube without the `CO_` prefix. They are not ours.
Compare the manifest with the server (`scripts/connect.py` lists the `CO_` objects) before and after.

## 6. Known limitations

**Data**
- Supplier, inventory, pricing and strategy data are synthetic. Savings figures show the model works,
  not what a real programme would save.
- History was adjusted: two card ceilings were corrected by you and a labelled pandemic overlay (32
  card-months) was added. The Phase 2 profiling findings are not signed off.
- Demand after 2024 exists only as native PA forecasts. There is no actual to test it against.

**Forecasting**
- Native forecasts are made by hand in PAW. No documented API creates a baseline forecast, so the
  process is not repeatable by script. The PAW variable-selection behaviour behind `CO_Driver_Combined`
  is not described anywhere yet.
- No native method clearly beat the seasonal-naive benchmark in 36 holdout months. Multivariate
  accuracy is largely an identity, because the drivers decompose demand. The multivariate backtest
  (VAR) does not validate the production forecast (ARIMAX).
- Interval bounds were not saved, so forecast uncertainty is unknown and safety stock does not use it.
  The validators print `nan` for interval width.

**Optimisation and finance**
- Base saving (3.41%) is a best case. Downside is -0.76%. In Base, 87% of the saving is the supplier
  split, not the forecast, and Traditional is held to a fixed 70/30 split.
- The supplier-split search is an enumeration with perfect knowledge of the Base plan.
- Holding cost is capital cost only; there is no storage-cost measure. Stock is valued at Reference
  Unit Value for every strategy. Working capital released is reported separately and never added to savings.
- A forecast refreshed monthly is not modelled. That would limit the Downside loss.

**Dashboard**
- The seven pages are a proposal; the brief that names them is not in the repository.
- Only tables and text are generated. Charts are a click in Workspace.
- Nobody has checked how each tab looks on screen.
- Page 7's decomposition and sensitivity tables come from files in `results/phase6/`, not from cubes.
- The Workspace content API (read and write a book's layout) was learned from a tested tenant, not
  from published documentation. Re-check it after a Workspace upgrade.

**Engineering**
- Tests cover logic and server-error handling locally (227). Server behaviour is checked by the
  read-only validators in the validation report, which need a live database. `tests/integration/` is empty.
- No feeders are written (decision 17), so large rebuilds can be slow. Each live validator can take a
  few minutes.
- The repository has no commits yet.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Exit 2 | Missing or placeholder value in `.env`, non-HTTPS URL, wrong host domain, or `PA_USER` is not `apikey` |
| Exit 3 | Wrong, revoked or expired API key. Generate a new one |
| Exit 4 | The key's user cannot read that object. Ask the administrator. (From `deploy_model.py`, 4 means the deployment was blocked) |
| Exit 5 | Wrong region host, tenant ID or database name |
| Exit 6 | Timeout, DNS, VPN or proxy. Retry; check the VPN |
| Exit 7 | Certificate verification failed. It is never disabled. Fix the trust chain or proxy |
| Deployment blocked: existing `CO_` object | An object with a `CO_` name is not in the manifest. Rename or remove it yourself; it is never adopted |
| `--apply` refused | `PA_APPROVED_TARGET_DATABASE` is unset or differs from `PA_DATABASE` |
| Every dry run says a process changed | Fixed in Phase 4: the server adds a generated-statements header to stored process code and the planner now ignores it |
| Inventory balances or `Unit Price` look wrong after editing rules | A `C:` rule is ignored when an `N:` rule exists for the measure. Keep one unqualified rule per measure (decision 22) |
| `CO_Clear_Order_Slice` aborts | Fixed in Phase 5 (temporary subsets). Redeploy with step 3 |
| A validator fails after a redeploy | Re-run all of them (validation report section 6). Two had stale expectations in Phase 8 and were fixed |
| Book will not update | The book must be at `/shared/CO Card Optimization` with its original tab ids and titles |
| Slow live scripts | Expected. They read thousands of cells. The timeout can be set with `PA_TIMEOUT` |
