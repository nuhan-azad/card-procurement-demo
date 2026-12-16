# Phase 5 report: inventory planning and supplier optimisation

Status: **complete and validated on PA101.** Read-only checks pass. Phase 6 (financial analysis) is complete: see phase6_report.md.

---

## 1. What was done

| Step | Result |
|---|---|
| Populate Approved Forecast | 768 cells written and read back exactly: 96 months x 4 cards of Demand Volume plus provenance code 3. Values are copied from native PA forecast versions. Nothing was forecast in Python. |
| Close the Multivariate provenance gap (D1) | 384 provenance cells (code 3) written to `Multivariate Forecast`. The Phase 4 audit now shows 384 of 384 for every native version. |
| Fix blocker B1 (closing balances) | Root cause found and fixed, see section 2. Rules redeployed, `CheckRules` clean. |
| Planner (blocker B2) | `src/co_pa/planner.py` and `scripts/plan_orders.py`. Writes decisions only: orders and supplier shares. |
| Orders and shares written | 6,346 non-zero `Order Quantity` cells and 1,536 `Allocation Share` cells, read back exactly. |
| Validation | `scripts/validate_phase5.py`: 9 of 9 checks pass against the independent Python reference. |
| Tests | 182 unit tests pass. `ruff check` is clean for all Phase 5 files. |

---

## 2. Blocker B1: closing balances did not roll up over time

**Cause.** On this Planning Analytics engine a `C:` rule is **ignored for a measure that also has an `N:` rule**. The old rules had `['Ending Inventory'] = N: ...` and a separate `['Ending Inventory'] = C: ...`. The `C:` rule never ran, so quarters and years summed the monthly balances.

**Evidence.** Experiments in a throwaway cube (created and deleted, no project cube touched):

| Rule layout | Quarter result |
|---|---|
| `C:` rule alone | works |
| `N:` rule and `C:` rule for the same measure, either order | `C:` rule ignored |
| One unqualified rule that tests `DTYPE` on time and card | works |

**Fix.** Each balance measure (`Beginning Inventory`, `Beginning Backorder`, `Ending Inventory`, `Ending Backorder`) is now one unqualified rule. Branch order: time consolidation first (closing = last horizon month, opening = first), then card consolidation (`STET` = sum of cards), then the monthly leaf formula. The same pitfall existed for `Unit Price` in `CO_Procurement_Orders`, which is also now a single rule. A new test fails if any measure ever has both an `N:` and a `C:` rule.

**Check on live data.** The AI-Informed Base slice: the 2032-Q4, Y2032 and All Periods closing balances equal the 2032-12 value for every card, and All Cards equals the sum of the four cards (1,727,308.49 both ways).

**Side effect found and fixed.** `CO_Clear_Order_Slice` aborted on the server because its temporary subsets were not found by `ViewSubsetAssign`. It now creates normal subsets, destroys them first and at the end, and was redeployed. It had never been run before Phase 5. Its first run happened during the write, and it zeroes only `Order Quantity` of one strategy, scenario and allocation slice.

---

## 3. How orders are planned (decisions D4 and D5)

All three strategies use the same order-up-to policy, so they differ only in what the brief says they should differ in.

- **Inventory position** = beginning stock - backorder + all receipts already due. Backorders are part of it, so a strategy recovers after a surprise.
- **Order** = max(0, expected demand until arrival + cover - position), then adjusted for MOQ and capacity.
- **Traditional Purchasing:** demand = trailing 12-month average, cover = 1 month, fixed 70/30 split.
- **Lowest Unit Price:** same quantity rule; for each contract year it picks the share with the lowest weighted unit price among shares that respect bounds and MOQ.
- **AI-Informed Purchasing:** demand = the Approved Forecast, cover = z x sigma x sqrt(periods). sigma is the pooled backtest RMSE per card (native-derived, leakage-free, a 12-month figure). z is the larger of the service-level target (95%) and the cost-balanced ratio. Shares per contract year are found by enumerating a 17-point grid (10% to 90% in 5% steps) and keeping the lowest total relevant cost.

**Constraints, identical for every strategy:**

- MOQ: an order raises the total just enough that both legs reach their MOQ.
- Capacity: the total is capped so no leg exceeds capacity.
- Share bounds: only shares inside [Min Share, Max Share] for both suppliers; a share is also rejected if no order size satisfies both MOQs within capacity.
- Lead time: an order arrives lead months later. No order is placed that could not arrive inside the horizon.
- **Terminal inventory (I6):** the last order targets one month of the final forecast month for every strategy, so none looks cheaper by running stock down.
- Pricing: annual all-units tier per supplier and card.
- **Share bounds apply to months with orders (I4).** Months with no order have no split. This is needed because 10% of trough demand is below the Supplier B MOQ.

**Avoiding perfect foresight (B3, decision D4).** `Realized Demand` for the Base scenario equals the Approved Forecast, so the AI-Informed Base result is an explicitly labelled **best case**. The Upside and Downside rows are the honest test: the same policy is re-run against the stressed demand, and the AI strategy does **not** get to see the multiplier. Traditional plans from history, AI plans from the forecast, and each reacts through the inventory position.

---

## 4. Results (All Cards, All Periods, from the Summary cube)

| Scenario | Strategy | Total relevant cost | Savings vs Traditional | Savings % |
|---|---|---:|---:|---:|
| Base (best case) | Traditional Purchasing | 1,225,803,381 | 0 | 0.0% |
| Base (best case) | Lowest Unit Price | 1,201,871,057 | 23,932,324 | 1.95% |
| Base (best case) | **AI-Informed Purchasing** | **1,183,993,620** | **41,809,761** | **3.41%** |
| Upside (+15%) | Traditional Purchasing | 1,385,837,905 | 0 | 0.0% |
| Upside (+15%) | Lowest Unit Price | 1,382,640,818 | 3,197,087 | 0.23% |
| Upside (+15%) | **AI-Informed Purchasing** | **1,347,374,514** | **38,463,392** | **2.78%** |
| Downside (-15%) | Traditional Purchasing | 1,051,652,860 | 0 | 0.0% |
| Downside (-15%) | Lowest Unit Price | 1,054,723,221 | -3,070,361 | -0.29% |
| Downside (-15%) | AI-Informed Purchasing | 1,059,681,052 | **-8,028,193** | **-0.76%** |

Base savings by card (AI-Informed): PVC Plastic 7.3%, 18g Metal 3.8%, 13g Metal 2.3%, 18g Titanium 2.0%.

Service level is 100% in every row. The only shortage cost is 90,213 for AI-Informed and 894 for Lowest Unit Price in the Upside scenario.

### What the numbers do and do not show

1. **The Base saving is a best case.** The AI strategy plans on exactly the demand it is then judged on.
2. **Most of the saving is supplier choice, not forecasting.** With the AI strategy's quantity rule but a fixed 70/30 split, the saving against Traditional is only 0.20%. Choosing a better fixed split alone (best single share per card) takes Traditional to 1,199,306,464, a 2.2% saving. The share search adds a further 1.28% on top of that.
3. **PVC Plastic dominates the percentage.** Its best fixed share is 85% Supplier A against Traditional's 70%. The saving depends on the synthetic price tiers, which are the user's reference file. The percentage is therefore a property of the pricing table, not proof of forecasting skill.
4. **Under Downside the AI strategy is worse than Traditional (-0.76%).** It carries more safety stock (holding 17.7M against 11.6M and obsolescence 2.3M against 1.5M) and its plan assumes demand that does not arrive. This is the correct, expected cost of a forecast-driven strategy when demand falls short, and it should be shown rather than hidden.
5. **Backtest evidence says the forecasts are weak** (Phase 4: only Titanium beats the naive benchmark). The Upside result shows the AI strategy still holds up, mainly through the larger safety stock, at the price of Downside holding cost.

---

## 5. Validation (`scripts/validate_phase5.py`, read only, 9 of 9 pass)

| Check | Result |
|---|---|
| Ending Inventory equals the Python reference, 36 series x 96 months | max difference 0.000000 |
| Ending Backorder equals the reference | 0.000000 |
| Demand Fulfilled and Receipts equal the reference | 0.000000 |
| Monthly balance identity (beginning + receipts - fulfilled - obsolescence = ending) | max gap 0.000000 |
| Orders respect capacity, MOQ and share bounds | 0 violations |
| Total Relevant Cost (All Periods) equals Python cost | relative difference 6.5e-16 |
| Yearly totals add up to All Periods | 7.8e-16 |
| Closing balances roll up over time (B1) | pass |
| Closing balances sum over cards | 1,727,308.49 both ways |

The reference (`src/co_pa/reference.py`) was written from the documented equations before the cubes existed, so agreement is a real check.

---

## 6. Decisions I made and need you to confirm

| # | Decision | Why | Easy to change? |
|---|---|---|---|
| D1 | Wrote provenance code 3 for Multivariate Forecast | Closes the audit gap; values are native PA output | Yes |
| D2 | PVC uses `Univariate Outlier Adjusted`; other cards use `Univariate Forecast` | Report section 5; PVC choice is provisional because its dedicated backtest was not run | Yes: change `SOURCE_BY_CARD` and re-run `populate_approved_forecast.py --apply`, then `plan_orders.py --apply` |
| D4 | Base reported as best case; Upside and Downside use the same policy without foresight | Avoids manufactured savings | Reporting only |
| D5 | Share bounds apply to months with orders; terminal cover of one month for all strategies | Without this the bounds cannot be met | Yes: constants in `planner.py` |
| New | Safety-stock sigma is the pooled 12-month backtest RMSE, applied over the cover period | The PA forecast bounds were not saved | Yes |
| New | No storage cost added | Not requested; the model states capital cost only | Phase 6 |

**Still open from Phase 4:** D3 (PVC-only outlier backtest) and D6 (engine of the production forecast).

---

## 7. Known limitations

- The Lowest Unit Price strategy is a heuristic per contract year, not a global optimiser.
- The AI share search is a coordinate descent over a 17-point grid per year, not an exact optimiser.
- Safety stock uses a 12-month error figure over horizons up to 3 months. Errors will be larger in later years.
- Savings are measured against the Traditional strategy, which uses a 70/30 split that may be a weak baseline (best fixed share would be 2.2% better).
- Stock is valued at Reference Unit Value, not at purchase cost (Phase 6).
- Not run: sensitivity to buffer months, to the share grid, or to a different sigma.

---

## 8. Reproduce

```bash
.venv/bin/python scripts/populate_approved_forecast.py          # dry run; add --apply to write
.venv/bin/python scripts/plan_orders.py                         # dry run; add --apply to write
.venv/bin/python scripts/validate_phase5.py                     # read-only validation
.venv/bin/python -m pytest -q                                   # 182 tests
```

Outputs are in `results/phase5/` (`plan_summary.csv`, `planned_orders.csv`, `year_shares.json`, `summary_all_periods.csv`, `validation.json`).
