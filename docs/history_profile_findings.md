# History Profile Findings (Phase 2)

Source: `results/history_profile.json`, produced by [`scripts/profile_history.py`](../scripts/profile_history.py). The originals were not edited. Findings are reported for your decision; nothing was corrected or overlaid.

## 1. Probable clipping (needs your confirmation)

| Card | Finding |
|---|---|
| 13g Metal | **Resolved by the user.** Four months were exactly 400,000 (Nov-22, Dec-22, Nov-24, Dec-24), a probable ceiling. The user replaced them with 414,895, 402,887, 398,567 and 401,890. The matching issuance-reason rows were rescaled pro rata so they sum to the new volumes. The new maximum is 414,895 with no repeats. Pre-fix copies are in `data/historical/superseded/`. |
| 18g Titanium | **Resolved by the user.** Five months were exactly 1,300 (Dec-22, Feb-24, Sep-24, Nov-24, Dec-24), a probable ceiling. They were replaced with seeded values within about 3% of 1,300: 1,285, 1,321, 1,284, 1,307 and 1,296. The matching issuance-reason rows (20 rows) were rescaled pro rata so reasons sum to the new volumes. The new maximum is 1,321 with no repeats. Pre-fix copies are in `data/historical/superseded/`. |
| PVC Plastic | Exactly 350,000 in Jun-20, the series minimum, a round number. Single occurrence, so not a floor. Could be the pandemic dip or a clipped value. |
| 18g Metal | No clipping. |

**Why it mattered:** clipped peaks understate true peak demand, so native forecasts and the capacity and safety-stock logic would have been biased low. No card now has a repeated maximum. Outlier adjustment in PA does not recover a truncated peak.

## 2. Anomalies found by the robust outlier test

| Card | Month | Value | Note |
|---|---|---|---|
| 13g Metal | Jun-21 | 389,953 | +22% month on month, then -15% in Jul-21. Spike. |
| 18g Metal | Jun-22 | 354,236 | -21% then +34% in Jul-22. Dip. |
| 18g Titanium | Dec-23 | 772 | -40% then +67% in Jan-24. Dip. (After the overlay the series minimum is May-20, 729.) |
| PVC Plastic | Jun-20 | 350,000 | Pandemic window dip, see below. |

Each is a single-month excursion that reverts. These are candidates for the "outlier inside the detection window" test in Phase 4. Native PA outlier detection may only cover roughly the last 20% of history (to verify), and only Dec-23 falls in that window.

## 3. Required characteristics versus what the data shows

| Required | Finding |
|---|---|
| Long-term growth | Present: 13g Metal +20% (2019 to 2024), 18g Metal +41%, Titanium +26%. PVC is **declining** (-16%). |
| Seasonality | Present in every card: peak-to-trough 0.17 to 0.21 of the yearly level. Low in May to Jul, high in Oct to Dec. |
| Random variation | Present. |
| Pandemic anomaly | **Weak in the supplied data** (Mar to Jun 2020 versus the same months in 2019 and 2021): PVC -8.6%, 13g Metal -4.6%, 18g Metal -3.9%, Titanium **+4.4%**. **A labelled synthetic overlay was added at the user's request** (see section 6); with it the dip is PVC -29.1%, 13g Metal -24.1%, 18g Metal -21.2%, Titanium -12.2%. |
| Promotional spikes, launches, changing material mix | **Not evident.** Only the isolated one-month spikes above. |
| Replacement and expiration cycles | Reasons data shows stable shares (Renewal about 35%, Replacement about 20%, New Account about 40%, Other about 5%). |

## 4. Target leakage

The four issuance reasons sum exactly to card volume in all 288 card-months. Historical reasons can seed the drivers, but any driver value for 2025 onward must be forecast natively first. This is already the plan's decision.

## 5. Pricing coverage against 2024 volumes

If a card's entire 2024 volume went to one supplier, it would reach these shares of the top tier:

| Card | Supplier A | Supplier B |
|---|---|---|
| PVC Plastic | 33% | 33% |
| 13g Metal | 69% | 75% |
| 18g Metal | 75% | 85% |
| 18g Titanium | 68% | 75% |

The top tiers sit above current volumes, so tiers cover the range unless forecasts grow more than about 20 to 50% by 2032. PVC is the only card where the top tier looks unreachable (it needs about 3 times the current volume). **Confirm against the native forecast once it exists.**

## 6. Synthetic pandemic overlay (added at the user's request)

The supplied history is unchanged. The overlay is applied in code by [`src/co_pa/overlay.py`](../src/co_pa/overlay.py) from the `pandemic_overlay` block in [`config/synthetic.yaml`](../config/synthetic.yaml), and it can be switched off with `enabled: false`.

- **Where:** Mar-20 to Oct-20 only (shock, trough in Apr to May 2020, then recovery). 32 card-months and 128 issuance-reason rows change.
- **How:** each issuance reason is scaled by `1 - reason_sensitivity x card_sensitivity x (1 - curve level)`. Card volume is rebuilt as the sum of the reasons, so reasons still reconcile to volume in all 288 card-months.
- **Shape (assumptions to review):** demand level 90%, 72%, 70%, 78%, 86%, 92%, 96%, 98% for Mar to Oct 2020. New Account is the most sensitive reason (1.3) and Renewal the least (0.7). PVC is the most exposed card (1.0), then 13g Metal (0.9), 18g Metal (0.8) and 18g Titanium (0.7).
- **Never raises a volume.** No month outside the curve changes. No demand after 2024 is created.
- **Labels:** changed rows carry `Data Origin = synthetic_overlay` in `data/historical/history_normalised.csv` and `driver_history_normalised.csv`. Every change is in `data/synthetic/pandemic_overlay_audit.csv` (supplied volume, multiplier, overlaid volume, delta).
- **Raw files:** `Final CSV Files/` and the raw copies in `data/historical/` are untouched (checksums still match).
- **Side effect:** Apr-20 to Jun-20 now register as outliers in the profile. This is expected, and gives native PA outlier adjustment something to test. Most of the dip sits in 2020, which is early history and probably outside the roughly-last-20% outlier window (to verify in Phase 4).
- **Effect on forecasts:** the dip lowers 2020 levels and the 2020 annual totals, which slightly lowers the fitted trend for PVC. Report this in Phase 4 and compare forecasts with and without the overlay if needed.
