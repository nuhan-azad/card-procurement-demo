# Phase 6 report: financial analysis

Status: **complete and validated on PA101.** Savings, cumulative savings, inventory value, terminal treatment and working capital are in `CO_Scenario_Summary` and agree with an independent Python calculation on 8,910 cells. Definitions are in [`architecture.md`](architecture.md) section 11.

## 1. What changed

| Item | Change |
|---|---|
| `CO_Summary_Measure` | 17 elements added (existing ones untouched) |
| `CO_Scenario_Summary` rules | 17 new measures, existing rules unchanged. One unqualified rule per measure |
| Cubes 8 to 11 | No change to calculations. Only the comment on valuation in `CO_Procurement_Cost.rux` |
| Data written | None. Phase 6 only adds rules and a measure list; it writes no input cells |
| Python | `src/co_pa/financials.py` (second implementation), small refactor `planner.strategy_policies` (no behaviour change) |
| Scripts | `scripts/analyze_phase6.py` (read only, writes `results/phase6/`), `scripts/validate_phase6.py` (read only) |
| Tests | `tests/unit/test_phase6_financials.py` (18 tests). Suite: 200 passed |

New measures: `Purchase/Holding/Obsolescence/Shortage Savings`, `Cumulative Baseline Cost`, `Cumulative Savings vs Baseline`, `Cumulative Savings Percent`, `Opening/Ending/Average Inventory Value`, `Inventory Value Month Total` (helper), `Inventory Build Value`, `Total Cost Net of Inventory Build`, `Net Savings vs Baseline`, `Working Capital Released`, `Closing Working Capital Released`, `Cost per Card Fulfilled`.

## 2. Reconciliation

`scripts/validate_phase6.py` reads the deployed cube and compares with `co_pa.financials`, which sits on the independent `reference.simulate_card`.

| # | Check | Result |
|---|---|---|
| 1 | 22 measures x 3 strategies x 3 scenarios x 5 card levels x 9 periods (All Periods + 8 years) = 8,910 cells | 0 mismatches, max abs diff 0.000001 |
| 2 | Cumulative savings and baseline cost, 96 months x 3 x 3, All Cards, plus the year and All Periods roll-ups | 0 mismatches |
| 3 | Category savings add up to total savings | gap 0.000001 |
| 4 | `Net Savings` = `Savings` - (baseline build - strategy build) | gap 0 |
| 5 | Traditional Purchasing saves exactly 0 against itself | 0 |
| 6 | Cube `Total Relevant Cost` equals Phase 5 `plan_summary.csv` | diff 0.0049 (that file is rounded to cents) |

The reconciliation caught one real defect before sign-off: the first version of the inventory-value rules summed balances over time (All Periods opening value read 1.5 billion instead of 16.8 million). The rule now follows the same first/last-month layout as cube 10. The Phase 5 checks were re-run after the redeploy and still pass (section 8).

## 3. Headline results (all cards, 2025 to 2032)

Total relevant cost, millions. Savings are against Traditional Purchasing in the same scenario.

| Scenario | Strategy | Purchase | Holding | Obsolescence | Shortage | **Total** | **Saving** | **Saving %** | Cost per card |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base | Traditional | 1,211.6 | 12.6 | 1.6 | 0.0 | 1,225.8 | | | 8.617 |
| Base | Lowest Unit Price | 1,187.3 | 12.9 | 1.7 | 0.0 | 1,201.9 | 23.9 | 1.95% | 8.449 |
| Base | **AI-Informed** | 1,169.1 | 13.2 | 1.7 | 0.0 | 1,184.0 | **41.8** | **3.41%** | 8.323 |
| Upside | Traditional | 1,370.0 | 14.1 | 1.8 | 0.0 | 1,385.8 | | | 8.471 |
| Upside | Lowest Unit Price | 1,366.4 | 14.4 | 1.8 | 0.0 | 1,382.6 | 3.2 | 0.23% | 8.452 |
| Upside | **AI-Informed** | 1,336.8 | 9.3 | 1.2 | 0.1 | 1,347.4 | **38.5** | **2.78%** | 8.236 |
| Downside | Traditional | 1,038.5 | 11.6 | 1.5 | 0.0 | 1,051.7 | | | 8.697 |
| Downside | Lowest Unit Price | 1,041.7 | 11.5 | 1.5 | 0.0 | 1,054.7 | -3.1 | -0.29% | 8.723 |
| Downside | **AI-Informed** | 1,039.7 | 17.7 | 2.3 | 0.0 | 1,059.7 | **-8.0** | **-0.76%** | 8.764 |

- **Where the saving comes from.** In Base, purchase cost is a 42.4 million saving; holding and obsolescence are 0.6 and 0.1 million worse. The saving is price, not stock. Storage cost is not in the model (decision 8).
- **Cost per card** is total relevant cost per card fulfilled. The `CO_Card_Type` dimension gives it by card type.
- **Annual and cumulative (Base, AI-Informed).** Cumulative saving after 2025: 3.5 million; 2027: 23.8; 2032: 41.8 (3.41% of cumulative baseline cost). 2028 is a loss of 4.1 million, so the path is not smooth. Upside and Downside paths are in `results/phase6/yearly_savings.csv`.
- **By card (Base, AI-Informed).** PVC Plastic 7.3%, 18g Metal 3.8%, 13g Metal 2.3%, 18g Titanium 2.0%. 18g Metal is 70% of the money saved.
- Per-card figures, yearly figures and all scenarios: `results/phase6/summary.csv`, `yearly_savings.csv`.

## 4. Terminal inventory and working capital

| Base, all cards | Opening stock value | Closing stock value | Average stock value | Inventory build | Saving | Net saving (after build) | Working capital released |
|---|---:|---:|---:|---:|---:|---:|---:|
| Traditional | 16.8 | 12.2 | 15.8 | -4.6 | | | |
| Lowest Unit Price | 16.8 | 12.2 | 16.1 | -4.6 | 23.9 | 23.9 | -0.3 |
| AI-Informed | 16.8 | 15.4 | 16.5 | -1.4 | 41.8 | 45.0 | -0.7 |

(millions, stock valued at Reference Unit Value)

- Every strategy orders the same ending cover (one month of the last forecast month), so none runs stock down at the end. Closing stock still differs by up to 3.2 million in Base and 13.5 million in Downside.
- **Net saving is a second view, and it flatters AI where it over-stocks.** In Downside the AI strategy shows a net saving of +5.4 million while its cost is 8.0 million worse, because 13.5 million more stock is on hand at the end. That stock is valued at full price; it is exposed to the obsolescence rate in the model, not to any write-down. Use the cost saving as the headline.
- **Working capital released is negative in Base** (-0.7 million): AI holds slightly *more* stock on average, so it does not release cash there. It releases 5.9 million in Upside and ties up 7.6 million more in Downside. It is reported separately and never added to savings.

## 5. Forecasting benefit versus allocation benefit

2 x 2 design, total saving of AI-Informed against Traditional (millions), Shapley split:

| Scenario | Total saving | Quantity policy (forecast + safety stock) | Supplier allocation |
|---|---:|---:|---:|
| Base | 41.8 | 5.2 (13%) | 36.6 (87%) |
| Upside | 38.5 | 22.7 (59%) | 15.8 (41%) |
| Downside | -8.0 | -8.1 | 0.0 |

- In Base, **87% of the saving comes from choosing the supplier split**, not from the forecast. A fixed 70/30 split with a searched split on the Traditional quantity rule already saves 33.7 million.
- Forecast-led ordering earns its keep when demand rises (Upside) and costs money when it falls (Downside).
- "Quantity policy" bundles the demand basis and the safety stock, which change together between the two rules, so the two cannot be separated further without adding more cells. This is cost accounting, not a causal experiment. Per card: `results/phase6/decomposition.csv`.
- Caveat for the executive story: the allocation search is an enumeration with perfect knowledge of the Base plan, and Traditional is held to a fixed 70/30 split. A competent buyer who simply moved the split would capture most of the Base saving without a forecast.

## 6. Why AI-Informed does not win everywhere

Todo 5 asked for an explanation of any result where AI-Informed does not win. It loses in **Downside (-0.76%)**, and the sensitivity shows it also loses at a 30% demand shortfall and a 30% surge.

**Cause.** The AI strategy plans to the Approved Forecast and does not know the scenario multiplier; Traditional and Lowest Unit Price order from trailing realised demand, so they adjust within months. With realised demand 15% below the forecast, AI ordered 0.8% to 1.7% more cards than Traditional on the three large cards and ended with 1.6 to 2.3 times as much stock (18g Metal: 1.41 million cards against 0.61 million). Average stock value is 22.1 million against 14.5 million. The result:

| Downside, millions | Purchase | Holding | Obsolescence | Total |
|---|---:|---:|---:|---:|
| AI minus Traditional | +1.2 | +6.1 | +0.8 | +8.0 |

It is a real effect of the policy design (decision D4, scenarios realised by the same rules), not a calculation error: reconciliation matches Python to the cent. It is also partly a consequence of the test: the forecast is deliberately wrong by 15% in this scenario. A forecast refreshed monthly would limit it; that is not modelled.

## 7. Sensitivity (Base, AI saving against Traditional)

| Change | AI saving | AI saving % |
|---|---:|---:|
| Reference case | 41.8 | 3.41% |
| Capital cost rate 5% / 15% (replanned) | 41.0 / 42.2 | 3.36% / 3.42% |
| Shortage penalty x0.5 / x2 (replanned) | 40.0 / 39.8 | 3.26% / 3.25% |
| Stock valued at average price paid (plan fixed) | 42.4 | 3.46% |
| Storage cost what-if 2% / 4% of stock value a year | 41.7 / 41.6 | 3.39% / 3.38% |
| Realised demand x0.70 / x0.85 | -34.3 / -8.0 | -3.96% / -0.76% |
| Realised demand x1.15 / x1.30 | 38.5 / -6.3 | 2.78% / -0.41% |

- **The ranking is not sensitive to cost assumptions.** Capital cost, penalties, valuation and a storage cost that the model does not have all move the AI saving by under 0.2 points. Holding is about 1% of total cost, so this is expected.
- **It is sensitive to demand.** The saving is largest when demand is near the forecast and turns negative when demand is 15% below, 30% below or 30% above. Treat Base as a best case.
- Storage cost is a what-if only; no storage cost measure exists in the model.
- Full table: `results/phase6/sensitivity.csv`.

## 8. Checks run

- `pytest`: 200 passed (18 new).
- `scripts/validate_phase6.py`: 6 of 6 checks pass on PA101.
- `scripts/validate_phase5.py` re-run after the redeploy: 9 of 9 checks pass.
- `ruff check` and `ruff format --check` clean on all files added or changed. Existing lint findings in `scripts/populate_driver_combined.py` are untouched.
- Deployment was additive: elements added to one dimension, rules replaced on `CO_Scenario_Summary` and (comment only) `CO_Procurement_Cost`. Nothing deleted.

## 9. Decisions and open points

| # | Decision | Impact | Reversible |
|---|---|---|---|
| D6 | Valuation stays at Reference Unit Value for all strategies | Price-paid valuation moves the AI saving from 3.41% to 3.46% | Yes: what-if in `sensitivity.csv`, one rule change |
| D7 | Working capital released is separate and never added to savings | Savings are not inflated by one-off cash | Yes |
| D8 | Net-of-inventory-build saving is a second view, not the headline | Avoids crediting excess stock as a gain | Yes |
| D9 | No storage cost added | Still decision 8; a 4% what-if does not change the ranking | Yes, if you want one added |

Open points for you:

1. Base is a best case. The Base saving of 3.41% should not be quoted without the Downside -0.76% beside it.
2. Do you want the headline to include the fixed-split-with-searched-shares result (33.7 million in Base) as a "smart buyer" benchmark?
3. Phase 7 (dashboard) should show cost saving as the headline, working capital released next to it and never inside it.

## 10. Files

| File | Purpose |
|---|---|
| `src/co_pa/financials.py` | KPI, savings, decomposition and what-if functions |
| `scripts/analyze_phase6.py` | Builds the plans, writes `results/phase6/*.csv` and `key_numbers.json` |
| `scripts/validate_phase6.py` | Read-only reconciliation against the deployed cubes; `results/phase6/validation.json` |
| `model/rules/CO_Scenario_Summary.rux`, `model/dimensions/measures.yaml` | New rules and measures |
| `tests/unit/test_phase6_financials.py` | Unit tests |
