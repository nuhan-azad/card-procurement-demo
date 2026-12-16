# Architecture (Phase 3)

Status: definitions complete and tested locally. **Nothing is deployed.** Deployment to PA101 needs explicit approval after the dry-run report is reviewed.

All project-owned objects start with `CO_`. The source of truth for the model is the files under `model/`; this document explains them. Structure, rule references, loaders and the deployment planner are covered by `tests/unit/test_phase3_model.py`. Rule behaviour on the real engine is **not yet verified**; that happens only after an approved deployment.

## 1. Cube-to-dimension matrix

Dimension order is the order shown. Final order is subject to a performance check at deployment (the cubes are small, so no problem is expected).

| # | Cube | Dimensions (in order) | Stored data | Rules |
|---|---|---|---|---|
| 1 | CO_Card_Demand | CO_Version, CO_Card_Type, CO_Time, CO_Demand_Measure | History (Phase 3), forecasts (Phase 4) | none |
| 2 | CO_Demand_Drivers | CO_Version, CO_Card_Type, CO_Demand_Driver, CO_Time | Driver history (Phase 3), driver forecasts (Phase 4) | none |
| 3 | CO_Supplier_Pricing | CO_Supplier, CO_Card_Type, CO_Price_Tier, CO_Pricing_Measure | Pricing tiers | none |
| 4 | CO_Supply_Parameters | CO_Supplier, CO_Card_Type, CO_Supply_Measure | Lead time, capacity, MOQ, share bounds | none |
| 5 | CO_Inventory_Parameters | CO_Card_Type, CO_Inv_Param_Measure | Initial inventory, valuation and cost rates | none |
| 6 | CO_Strategy_Parameters | CO_Procurement_Strategy, CO_Strategy_Measure | Strategy policy settings | none |
| 7 | CO_Scenario_Assumptions | CO_Demand_Scenario, CO_Card_Type, CO_Scenario_Measure | Demand multipliers | none |
| 8 | CO_Supplier_Allocation | CO_Procurement_Strategy, CO_Allocation_Scenario, CO_Card_Type, CO_Supplier, CO_Time, CO_Allocation_Measure | Custom shares (Phase 5) | preset shares, bounds flag |
| 9 | CO_Procurement_Orders | CO_Procurement_Strategy, CO_Demand_Scenario, CO_Allocation_Scenario, CO_Card_Type, CO_Supplier, CO_Time, CO_Order_Measure | Orders (Phase 5), scheduled receipts | receipts, tier price, purchase cost, breach flags |
| 10 | CO_Inventory_Planning | CO_Procurement_Strategy, CO_Demand_Scenario, CO_Allocation_Scenario, CO_Card_Type, CO_Time, CO_Inventory_Measure | none | monthly balance |
| 11 | CO_Procurement_Cost | CO_Procurement_Strategy, CO_Demand_Scenario, CO_Allocation_Scenario, CO_Card_Type, CO_Time, CO_Cost_Measure | none | cost components |
| 12 | CO_Scenario_Summary | CO_Procurement_Strategy, CO_Demand_Scenario, CO_Card_Type, CO_Time, CO_Summary_Measure | none | pulls and savings |
| 13 | CO_Forecast_Validation | CO_Version, CO_Card_Type, CO_Validation_Measure | Metrics (Phase 4) | none |

Cubes 2 and 3 follow the plan's order. Cube 2 has no measure dimension (values are driver volumes), which is the layout the native forecast needs: version, card and driver as context, time last.

## 2. Dimensions

| Dimension | Leaves | Consolidations | Attributes |
|---|---|---|---|
| CO_Version | Historical Actual, Univariate Forecast, Multivariate Forecast, Approved Forecast, Manual Plan, Backtest Univariate, Backtest Multivariate, Univariate Outlier Adjusted, Seasonal Naive Benchmark, Test Fixture Forecast, CO_Driver_Combined | none (flat; summing versions is meaningless) | Provenance (string) |
| CO_Card_Type | PVC Plastic, 13g Metal, 18g Metal, 18g Titanium | Plastic, Metal, All Cards | none |
| CO_Time | 168 months, 2019-01 to 2032-12 (generated from `config/synthetic.yaml`) | quarters (`2019-Q1`), years (`Y2019`), All Periods | see section 5 |
| CO_Demand_Driver | New Account, Renewal, Replacement | none ("Other" is a residual, so a total would not equal demand) | none |
| CO_Supplier | Supplier A, Supplier B | All Suppliers | Is Primary (numeric) |
| CO_Price_Tier | Tier 1 to Tier 7 | none | none |
| CO_Procurement_Strategy | Traditional Purchasing, Lowest Unit Price, AI-Informed Purchasing | none (adding strategies is meaningless) | Allocation Scenario (string) |
| CO_Demand_Scenario | Base, Upside, Downside | none | none |
| CO_Allocation_Scenario | Split 50-50, Split 60-40, Split 70-30, Split 80-20, Split 90-10, Lowest Price Rule, Custom | none | Is Preset, Primary Share (numeric) |
| Measure dimensions (12) | see section 3 | none | none |

Card-type names match the supplied files exactly. The card dimension stays configurable: adding a fifth card means adding one element, one consolidation edge and the data rows (a test checks the dimension against `config/synthetic.yaml`).

## 3. Measures, type and aggregation

"Flow" sums over time, cards and suppliers. "Closing" uses the last month of a period. "Opening" uses the first month. "Level" and "ratio" measures must be read at month level (or for ratios, are recomputed from consolidated parts).

| Cube | Measure | Kind | Time and other consolidation |
|---|---|---|---|
| 1 | Demand Volume | input, cards per month | flow |
| 1 | Forecast Lower Bound, Forecast Upper Bound | input | not meaningful above leaf level (intervals do not sum) |
| 1 | Provenance Code | input code (1 user supplied, 2 synthetic overlay, 3 native PA forecast, 4 test fixture, 5 manual) | month level only |
| 3 | Order Threshold (cards per year), Unit Cost | input | read at tier level only |
| 4 | Lead Time Months, Monthly Capacity, MOQ, Min Share, Max Share | input | read at leaf level only |
| 5 | Initial Inventory, Reference Unit Value, Capital Cost Annual Rate, Obsolescence Monthly Rate, Shortage Penalty Per Card Month, Service Level Target | input | read at card level only |
| 6 | Allocation Rule, Demand Basis, Safety Stock Method (string); Allocation Share Supplier A, Safety Buffer Months (numeric) | input | none |
| 7 | Demand Multiplier | input | read at leaf level only |
| 8 | Allocation Share | rule for presets, input for Lowest Price Rule and Custom | shares sum to 1 across suppliers at a month; not meaningful over time |
| 8 | Within Share Bounds Flag | rule, 0 or 1 | count when summed |
| 9 | Order Quantity, Scheduled Receipt Quantity | input | flow |
| 9 | Order Receipt Quantity, Receipt Quantity, Purchase Cost | rule | flow |
| 9 | Annual Ordered Volume, Unit Price | rule, repeated on every month of the contract year | month level only |
| 9 | Capacity Breach Flag, MOQ Breach Flag | rule, 0 or 1 | count when summed |
| 10 | Realized Demand, Receipts, Demand Fulfilled, Obsolescence Quantity, Inventory Month Total | rule | flow |
| 10 | Beginning Inventory, Beginning Backorder | rule | opening (first month of the period) |
| 10 | Ending Inventory, Ending Backorder | rule | closing (last month of the period) |
| 10 | Average Inventory | rule | time-weighted: Inventory Month Total divided by months in the period |
| 11 | Purchase Cost, Holding Cost, Obsolescence Cost, Shortage Cost, Total Relevant Cost | rule | flow |
| 12 | cost measures, Realized Demand, Demand Fulfilled | rule (pulled) | flow |
| 12 | Ending Inventory, Average Inventory | rule (pulled) | closing, time-weighted (computed in cube 10) |
| 12 | Service Level, Savings Percent vs Baseline | rule (ratio of consolidated parts) | recomputed at every level |
| 12 | Baseline Total Relevant Cost, Savings vs Baseline | rule | flow |
| 13 | MAE, RMSE, sMAPE, MASE, Bias, Training Months, Holdout Months | input (Phase 4) | none |

Time aggregation of balances is done in rules with Time attributes (`First Month`, `Last Month`, `Horizon Months`), never with hardcoded periods. The rule form is `['Ending Inventory'] = C: IF(DTYPE('CO_Time', !CO_Time) @= 'C', DB(... ATTRS('CO_Time', !CO_Time, 'Last Month') ...), STET)`, so consolidation over cards or suppliers still sums and only the time dimension is switched to the closing month.

## 4. Cross-cube reference table

Every `DB()` call is checked by `tests/unit/test_phase3_model.py` (via `src/co_pa/rules_check.py`): target cube exists, argument count equals the target's dimension count, each `!CO_x` variable sits at the position of the same dimension, and literal elements and measures exist.

| From cube (rule) | To cube | Mapping of dimensions |
|---|---|---|
| 8 bounds flag | 4 CO_Supply_Parameters | Supplier, Card, measure |
| 9 receipts, price, flags | 4 CO_Supply_Parameters | Supplier, Card, measure |
| 9 Unit Price | 3 CO_Supplier_Pricing | Supplier, Card, tier (literal `Tier n`), measure |
| 9 lag and annual volume | 9 itself | same cell, Time replaced by an attribute lookup |
| 10 Realized Demand | 1 CO_Card_Demand | literal version `Approved Forecast`, Card, Time, `Demand Volume` |
| 10 Realized Demand | 7 CO_Scenario_Assumptions | Demand Scenario, Card, `Demand Multiplier` |
| 10 Receipts | 9 CO_Procurement_Orders | Strategy, Demand Scenario, Allocation Scenario, Card, literal `All Suppliers`, Time, `Receipt Quantity` |
| 10 opening stock and rates | 5 CO_Inventory_Parameters | Card, measure |
| 11 Purchase Cost | 9 CO_Procurement_Orders | as Receipts, measure `Purchase Cost` |
| 11 holding, obsolescence, shortage | 10 CO_Inventory_Planning | Strategy, Demand Scenario, Allocation Scenario, Card, Time, measure |
| 11 holding, obsolescence, shortage | 5 CO_Inventory_Parameters | Card, measure |
| 12 all measures | 11 and 10 | Strategy, Demand Scenario, **Allocation Scenario from the strategy attribute**, Card, Time, measure |
| 12 baseline | 12 itself | literal strategy `Traditional Purchasing` |

Hardcoded literals in rules are limited to: the version `Approved Forecast`, the supplier consolidation `All Suppliers`, the baseline strategy `Traditional Purchasing`, and the tier names `Tier 1` to `Tier 7`. There are **no years or month names** in any rule (a test fails on any four-digit year).

Summary (cube 12) has no allocation-scenario dimension. Each strategy names its allocation scenario in the `Allocation Scenario` attribute: Traditional Purchasing uses Split 70-30, Lowest Unit Price uses Lowest Price Rule, AI-Informed Purchasing uses Custom (the optimizer output written in Phase 5).

## 5. CO_Time attributes (generated, no hardcoded years in rules)

| Attribute | Type | Meaning |
|---|---|---|
| Year | numeric | calendar year (0 for All Periods) |
| Month Number | numeric | 1 to 12 for months, 0 otherwise |
| Period Type | string | Month, Quarter, Year, Total |
| Month Index | numeric | 1 to 168 for months |
| Is History, Is Horizon | numeric | 1 when the month is in 2019 to 2024 (history) or 2025 to 2032 (horizon), from config |
| Horizon Index | numeric | 1 to 96 for horizon months, else 0 |
| Horizon Months | numeric | number of horizon months under the element |
| First Month, Last Month | string | first and last month under the element |
| Contract Year | string | the year element the month belongs to |
| Lag 1 to Lag 6 | string | the month n months earlier (blank before the first month) |

Lags replace `DIMIX` arithmetic, which depends on element order rather than calendar order. Lead times above 6 months are rejected by a test. The contract year is the calendar year. A non-calendar contract year (`contract_year_start_month` other than 1) needs an alternate year hierarchy and is **not built**; the model builder refuses it with a clear error rather than silently using the wrong year.

## 6. Calculation definitions (cubes 8 to 12)

Month `t` of the horizon, card `c`, supplier `s`, one strategy, demand scenario and allocation scenario.

- Receipts. `Order Receipt(t) = Order Quantity(t - lead)`, using the `Lag n` attribute, and `0` when `lead` is 0 means same-month arrival. `Receipt(t) = Order Receipt(t) + Scheduled Receipt(t)`. Orders placed in month `t - lead` are available to serve demand in month `t`.
- Realized demand. `Approved Forecast demand(t) x Demand Multiplier(scenario, c)`.
- Opening position. Month 1 uses `Initial Inventory` and zero backorder. Later months use the prior ending values.
- `Available = Beginning Inventory + Receipts`. `Requirement = Realized Demand + Beginning Backorder`.
- `Demand Fulfilled = MIN(Available, Requirement)`.
- `Obsolescence Quantity = Obsolescence Monthly Rate x (Available - Demand Fulfilled)`.
- `Ending Inventory = Available - Demand Fulfilled - Obsolescence Quantity`. `Ending Backorder = Requirement - Demand Fulfilled`.
- `Inventory Month Total = (Beginning + Ending) / 2`. `Average Inventory = Inventory Month Total / Horizon Months`.
- `Annual Ordered Volume = sum of Order Quantity for the supplier, card and contract year`. `Unit Price` is the unit cost of the highest tier whose threshold is **less than or equal to** that volume (assumption: a volume equal to a threshold reaches the tier; still to be confirmed), and the Tier 1 price below the lowest threshold. A threshold of 0 means the tier does not exist for that card.
- `Purchase Cost = Order Quantity x Unit Price` (all-units pricing: every unit that year gets the tier price). Cash view: cost falls in the order month.
- `Holding Cost = Inventory Month Total x Reference Unit Value x Capital Cost Annual Rate / 12`. Capital cost only, no storage cost.
- `Obsolescence Cost = Obsolescence Quantity x Reference Unit Value`. `Shortage Cost = Ending Backorder x Shortage Penalty Per Card Month`.
- `Total Relevant Cost = Purchase + Holding + Obsolescence + Shortage`.

**Valuation settled in Phase 6** (section 11): stock is valued at `Reference Unit Value` for every strategy. Terminal inventory and working capital released are defined there. A Python reference ([`src/co_pa/reference.py`](../src/co_pa/reference.py)) implements the same equations independently, and `scripts/validate_model.py` runs read-only checks on a deployed model (structure, rule syntax, loaded cell counts, zero-volume unit price). Comparing inventory and cost with the reference needs approved-forecast demand and orders, so it waits for Phases 4 and 5.

## 7. Feeders

**No feeders are written and no `SKIPCHECK` is used.** Without `SKIPCHECK`, a consolidated cell is calculated from all of its children whether or not they are fed, so values are correct without feeders. The cost is calculation time. The largest cube (CO_Procurement_Orders) has about 760 thousand potential leaf cells (3 strategies x 3 demand scenarios x 7 allocation scenarios x 4 cards x 2 suppliers x 168 months x 9 measures), small enough to accept.

This was a deliberate choice: an incomplete feeder silently returns wrong totals once `SKIPCHECK` is on, and the feeder paths here are hard (orders feed receipts in a month that depends on lead time; cubes 10 to 12 would have to name every strategy and scenario). It is **unverified** whether Planning Analytics Engine v12 treats feeders differently from v11; no IBM documentation for this was available in this session. A test fails if `SKIPCHECK` ever appears in a rule file. `CheckRules` and a calculation-time check run against the real engine only after an approved deployment. If calculation is too slow there, writing feeders and enabling `SKIPCHECK` is a follow-up with its own tests, not part of Phase 3.

## 8. Loaders, processes and deployment

- [`src/co_pa/loader.py`](../src/co_pa/loader.py) turns the files in `data/` into cell values, checking that every member exists in the model. [`scripts/load_data.py`](../scripts/load_data.py) reports counts by default and writes only with `--apply`.
- Loading **overwrites individual input cells and never clears anything**.
- TI process `CO_Clear_Order_Slice` zeroes only `Order Quantity` in `CO_Procurement_Orders` for one strategy, demand scenario and allocation scenario (used by Phase 5 re-runs). The cube and measure are fixed in the code, not parameters. It stops with an error if any of the three parameters is not an existing element. Scheduled receipts are never cleared. Deployment compiles it but **never runs it**; `scripts/plan_orders.py --apply` runs it. Its helper subsets are normal (non-temporary) subsets destroyed at the start and end of each run, because `ViewSubsetAssign` did not find temporary ones on PA101 (Phase 5).
- [`scripts/deploy_model.py`](../scripts/deploy_model.py) is dry-run by default. With `--apply` it still needs `PA_APPROVED_TARGET_DATABASE` to equal the connected database. It only creates `CO_` objects, only adds (never removes) elements, and refuses to touch a cube whose dimensions differ or a `CO_` object that is not in the manifest.
- Dimension, hierarchy and attribute writes use plain REST calls (`write_values`, one typed update per cell; no blob upload and no TI-based writes; zero and blank values are skipped because they are the cell defaults), so no Contents API is needed. **Unverified on PA101:** writing mixed numeric and string attribute values to the `}ElementAttributes_` control cubes in one batch. If the server rejects it, deployment stops at that dimension with its progress saved in the manifest.

## 9. Architecture decisions recorded in Phase 3

1. No `SKIPCHECK`; feeders limited to same-cell relationships (section 7).
2. Calendar contract year only (section 5).
3. `Lag n` attributes instead of `DIMIX` arithmetic.
4. Summary cube picks the allocation scenario through a strategy attribute.
5. Valuation at Reference Unit Value, confirmed in Phase 6 (section 11).
6. Scheduled receipts are loaded into every strategy, demand scenario and allocation scenario combination (63 combinations x 6 rows), because stock after receipt does not depend on those choices.
7. A pre-existing `CO_` object that is not in the manifest blocks deployment instead of being adopted.

## 10. Decisions recorded in Phase 5

1. **A `C:` rule is ignored when an `N:` rule exists for the same measure on this engine** (verified on PA101 with a scratch cube). Balance measures and `Unit Price` therefore use one unqualified rule that branches on `DTYPE` for time, then card, then the leaf formula. A test rejects any measure with both rule kinds. This supersedes the separate `C:` rules described in section 6.
2. Orders are decisions written by `src/co_pa/planner.py`: order-up-to with inventory-position feedback. Details, constraints and results are in [`phase5_report.md`](phase5_report.md).
3. Share bounds apply to months with orders; every strategy ends with one month of cover of the final forecast month; Base is a labelled best case because Base demand equals the Approved Forecast.

## 11. Financial analysis definitions (Phase 6)

Phase 6 adds measures to `CO_Summary_Measure` and rules to `CO_Scenario_Summary`. No cost formula in cubes 10 and 11 changed. Python twins are in [`src/co_pa/financials.py`](../src/co_pa/financials.py); results and reconciliation are in [`phase6_report.md`](phase6_report.md).

**Cash, accounting, inventory value and modelled cost are kept apart.**

| Idea | What it is here | Where it appears |
|---|---|---|
| Cash purchase cost | `Order Quantity x Unit Price` in the order month (all-units annual tier price) | `Purchase Cost` |
| Holding cost | Opportunity cost of capital tied up in stock. `Inventory Month Total x Reference Unit Value x Capital Cost Annual Rate / 12`. **No storage cost** (decision 8) | `Holding Cost` |
| Obsolescence cost | Stock written off, at Reference Unit Value | `Obsolescence Cost` |
| Shortage cost | Modelled penalty per backorder card month. Not cash | `Shortage Cost` |
| Total relevant cost | The four above | `Total Relevant Cost` |
| Inventory value | A balance (an asset), not a cost | `Opening/Ending/Average Inventory Value` |

**Valuation.** Every strategy values stock at the card's `Reference Unit Value` (mean over suppliers of each supplier's median tier price). One common basis keeps strategies comparable; valuing at price paid would favour whichever strategy bought at the lowest price twice. A what-if at the average price paid is in the report. Stock units are valued per card and then added; units are never added across cards first.

**Time behaviour.**

| Measure | Month | Quarter, year, All Periods |
|---|---|---|
| Cost categories, savings, `Demand Fulfilled`, `Inventory Value Month Total` | flow | sum of months |
| `Opening Inventory Value` | beginning stock x value | first horizon month under the period |
| `Ending Inventory Value` | ending stock x value | last horizon month under the period |
| `Average Inventory Value` | `Inventory Value Month Total / 1` | sum of month totals / horizon months |
| `Cumulative Savings vs Baseline`, `Cumulative Baseline Cost` | running total from the first horizon month | running total at the last month under the period |
| `Cumulative Savings Percent`, `Savings Percent vs Baseline`, `Cost per Card Fulfilled` | ratio | ratio of the consolidated parts |

**Savings.** Baseline is Traditional Purchasing in the same demand scenario. `Savings = Baseline - Strategy`, positive means cheaper. `Purchase/Holding/Obsolescence/Shortage Savings` are the same difference per category and add up to `Savings vs Baseline`. `Savings Percent = Savings / Baseline Total Relevant Cost`. Annual savings are read at the year element; cumulative savings at the year element are the running total at December.

**Terminal inventory.** Every strategy orders the same ending cover (one month of the last Approved Forecast month), so none looks cheaper by running stock down. Differences in closing stock are still real:

- `Inventory Build Value = Ending Inventory Value - Opening Inventory Value` (positive: the plan ends holding more stock than it started with).
- `Total Cost Net of Inventory Build = Total Relevant Cost - Inventory Build Value`. This credits the closing stock as an asset: cash spent on stock still on hand is not a cost of the period.
- `Net Savings vs Baseline` is the difference of that measure. It is a **second view**, not a replacement for `Savings vs Baseline`.

**Working capital released.** `Working Capital Released = baseline Average Inventory Value - strategy Average Inventory Value` (one-off cash tied up on average). `Closing Working Capital Released` is the same on the closing balance. Positive means the strategy ties up less cash. It is **never added to savings**: a recurring cost saving and a one-off cash release are different things.

**Per-card cost.** `Cost per Card Fulfilled = Total Relevant Cost / Demand Fulfilled`. Per-card here means per card issued; the `CO_Card_Type` dimension gives cost by card type.

**Forecasting benefit versus allocation benefit** (diagnostic, Python only; [`financials.decompose_card`](../src/co_pa/financials.py)). A 2 x 2 of total relevant cost per card and demand scenario:

| | Fixed 70/30 split | Searched split |
|---|---|---|
| Traditional quantity rule (trailing average, fixed buffer) | Traditional Purchasing | same quantities, shares chosen to minimise cost |
| AI quantity rule (Approved Forecast, forecast-error safety stock) | AI quantities, 70/30 | AI-Informed Purchasing |

Each effect is the average of its two paths (Shapley), so quantity-policy effect plus allocation effect equals the total AI saving exactly. "Quantity policy" bundles the demand basis and the safety stock, which change together between the two rules. The searched shares are the Base ones, reused in the other scenarios. This is cost accounting, not a causal experiment.

**Decisions recorded in Phase 6.**

1. Valuation at Reference Unit Value is final for the model; price-paid valuation and storage cost are what-ifs only.
2. Working capital released is separate from savings; net-of-inventory-build savings is a second view.
3. Inventory balance measures in cube 12 use the first/last month of a period (same layout as cube 10); a plain sum of balances would be wrong, and a first version of this rule that did so was caught by the Python reconciliation.
