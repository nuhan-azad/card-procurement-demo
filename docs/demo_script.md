# Client demo script (12 to 14 minutes)

An honest story: AI-informed purchasing can lower cost, the saving depends on what demand does, and
the forecast is not where most of the Base saving comes from. Give the client those three points and
the numbers will stand up to questions.

**Before you start (5 minutes, not part of the demo)**
- Open the book `/shared/CO Card Optimization` and visit all seven tabs. Check each table loads and the
  text fits. This has never been checked on screen by code.
- Have `docs/phase6_report.md` open at section 6 (why AI does not win everywhere) and section 7
  (sensitivity) in case of questions.
- Say up front that supplier, inventory and price data are **synthetic**; the card demand history is
  the client's shape of data with a labelled pandemic overlay. Do not let a figure be mistaken for a
  forecast of their real saving.

| Time | Tab | Message |
|---|---|---|
| 0:00 | Slides or talk | The problem and the three strategies |
| 1:30 | 1. Executive summary | The headline, with the risk beside it |
| 3:30 | 2. Demand forecast | Native Planning Analytics forecasts, with provenance |
| 5:00 | 3. Forecast accuracy | The forecast is not magic |
| 6:30 | 4. Supplier allocation | Where the saving actually comes from |
| 8:00 | 5. Inventory | Stock and service |
| 9:00 | 6. Cost and savings | By category, year and card |
| 11:00 | 7. Scenarios and risk | When it loses |
| 12:30 | Close | What it takes to make this real |

## 0:00 The problem (1.5 minutes)

"A card programme buys four card types, PVC plastic, 13 gram metal, 18 gram metal and 18 gram
titanium, from two suppliers. Price falls with annual volume, lead times and capacity limit what
you can order, and every card in stock costs capital and can go obsolete. We compared three ways of
buying, over 96 months, 2025 to 2032:"

1. **Traditional**: order from recent demand, fixed 70/30 split between suppliers.
2. **Lowest Unit Price**: orders from recent demand like Traditional, but shifts the supplier split
   to favour the lowest price.
3. **AI-Informed**: order to the native Planning Analytics forecast and choose the split by search.

"All three obey the same capacity, minimum order and share rules, and the same shortage penalty.
Anything the AI strategy wins, it wins under the same constraints."

## 1:30 Tab 1, Executive summary (2 minutes)

Point at the three saving tiles, then the working-capital tiles beside them.

- **Base: 41.8 million saved, 3.41%** against Traditional.
- **Upside** (demand 15% higher): 38.5 million, 2.78%.
- **Downside** (demand 15% lower): **-8.0 million, -0.76%**. AI costs more.

Say: "Base is a best case, and I will show you why. Working capital released is shown separately and
never added to the saving: it is -0.7 million in Base, because the AI plan holds slightly more stock
on average."

Read the text block on the page: Base is a best case; 87% of the Base saving comes from the supplier
split.

*If asked, "why show the loss on page one?"* Because the result flips with demand, and a client
who sees only Base will find the Downside later.

## 3:30 Tab 2, Demand forecast (1.5 minutes)

- The forecast was produced **inside Planning Analytics** with its native forecasting, from 72 months
  of history to December 2032, and copied to the Approved Forecast version. Nothing was forecast in
  Python.
- Show the provenance check: code 3 everywhere means "native PA forecast".
- Call out the note: the multivariate run sits 46 to 53% above history for 18g Metal and 18g
  Titanium. "The approved forecast takes the univariate runs, and PVC uses the outlier-adjusted
  one. That is a choice we want you to confirm."

## 5:00 Tab 3, Forecast accuracy (1.5 minutes)

"We tested the forecasts on 36 months we held back, against a simple seasonal-naive yardstick
calculated outside the model. A MASE above 1 means worse than the yardstick."

- No native method clearly beats the yardstick. Only univariate on 18g Titanium does, modestly.
- Multivariate looks very accurate in the preview, but the three drivers are the reason codes that
  add up to demand, so a good fit is mostly arithmetic.

Say: "This is the honest finding. The forecast lives in the same model as the plan, so the plan can
read it directly. It is not shown to beat a seasonal rule."

## 6:30 Tab 4, Supplier allocation (1.5 minutes)

- Share by month for 18g Metal: the AI strategy moves volume between suppliers to reach a lower price
  tier, within the share limits.
- Purchase cost and quantity by supplier and year, and the unit price at each December. "A price is a
  point value, so it is shown by month, never added up."

Say: "Price drops when annual volume crosses a threshold. The choice of split decides which tier you
reach."

## 8:00 Tab 5, Inventory (1 minute)

- Month-end inventory for the three strategies. Backorders are zero in Base: say "no backorders".
- Service level and average stock by strategy.

Say: "The AI plan does not save by running thin. It holds about the same stock, slightly more. The
saving is price."

## 9:00 Tab 6, Cost and savings (2 minutes)

- Cost by category: purchase is 1,169 million for AI against 1,212 for Traditional.
- Savings by category: purchase **+42.4 million**; holding **-0.6 million** and obsolescence
  **-0.1 million**. "We show the small negatives."
- Savings by year: cumulative 3.5 million after 2025, 23.8 million after 2027, 41.8 million by 2032.
  "2028 is a loss of 4.1 million. The path is not smooth."
- By card: PVC 7.3%, 18g Metal 3.8%, 13g Metal 2.3%, 18g Titanium 2.0%. 18g Metal is 70% of the money.
- The cash view is labelled "not the headline".

## 11:00 Tab 7, Scenarios and risk (1.5 minutes)

Heat-map matrix, saving percent by strategy and scenario. Then the text blocks.

- **87 / 13.** In Base, 36.6 of 41.8 million is the supplier split; 5.2 million is forecast and
  safety stock. In Upside it is 59% forecast; in Downside the forecast part is negative.
- **Why Downside loses.** The AI plan orders to the forecast and does not know demand fell 15%. It
  ordered slightly more than Traditional and ended with 1.6 to 2.3 times the stock.
- **Sensitivity.** Cost assumptions (capital rate, penalties, valuation) move the saving by under
  0.2 points. Demand moves it a lot: negative at 30% below, 15% below and 30% above.

Say: "Honest caveats. Traditional is held at a fixed 70/30, and a buyer who just moved the split
would capture most of the Base saving without any forecast. And we did not model a forecast that is
refreshed every month, which would reduce the Downside loss."

## 12:30 Close (1.5 minutes)

"What this proves: the model is built, the forecast is native, and every result reconciles to an
independent calculation to the cent. What it does not prove: a saving for your real programme.
For that we need your supplier price tiers, contracts, lead times, stock and obsolescence costs. With
those, the model reruns unchanged."

Ask for: (1) real supplier terms, (2) the forecast refresh frequency they would operate at, (3)
whether storage cost matters to them.

## Likely questions

| Question | Answer |
|---|---|
| Is 3.41% what we would save? | No. Synthetic data, best-case Base. The point is the method and the range: +3.4% to -0.8% across the scenarios |
| Why not a better forecast? | We tested what Planning Analytics offers. No method clearly beat a seasonal yardstick on 36 months. The saving does not depend mostly on forecast accuracy |
| Why does AI lose in Downside? | It orders to a forecast that turned out 15% too high. Monthly forecast refresh would limit this; it is not modelled |
| Is working capital part of the saving? | No. It is reported beside it and never added |
| Can we see it by card? | Tab 6, and `results/phase6/summary.csv` for every card, strategy and scenario |
| Did Python forecast anything? | No demand forecast. Every forecast value is native Planning Analytics output. Python wrote the seasonal-naive yardstick (code 6), copied the chosen native forecasts into Approved Forecast, wrote the order and supplier-share decisions, and independently recalculated the costs to check the cubes |
| How were the numbers checked? | The cubes equal an independent Python calculation: 8,910 cells, maximum difference 0.000001 |
| Can we change an assumption live? | Yes, change an input cell (e.g. a price or the demand multiplier) in `CO_Supplier_Pricing` or `CO_Scenario_Assumptions`; but orders are decisions written by the planner, so re-run `plan_orders.py` for the cost to follow. State this before you try it live |

## If something goes wrong

- A tab is empty or a table fails to load: open the view directly in the cube (the names are in
  `docs/dashboard_guide.md`) and continue from there. The 24 `CO_Dash_` views are the same data.
- The book was edited and looks wrong: the layout is regenerated by `scripts/build_book.py --apply`,
  which backs up the book first. Do this before the demo, not during.
- The server is unreachable: the results are saved in `results/phase6/` (`summary.csv`,
  `yearly_savings.csv`, `sensitivity.csv`, `decomposition.csv`). Show them in a spreadsheet.
