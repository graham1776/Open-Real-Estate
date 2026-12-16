# Worksheet 3: free rent, then a 50% renewal blend

File: `deal-3.ore`.

## Inputs
- 10,000 SF at $1.00/SF/month, gross. Lease expires 2027-12-31 (month 24). 100% free rent in months 1-2.
- Rollover profile: market rent $1.00/SF/month, flat (0% growth), 50% renewal probability. Renewal at 100% of market, no downtime, no TI/LC. New tenant: 6 months downtime, then 2 months free rent. Term 60 months, so no second expiry in or just after the hold.
- Direct cap 6.00%. DCF: 5-year hold, 8.00%, monthly, end-of-period, terminal forward-year NOI at 6.00%, no selling costs. Price 1,800,000.

## Monthly cash flow (R = 10,000)
| Months | Reason | Cash flow |
|---|---|---|
| 1-2 | free rent | 0 |
| 3-24 | in-place rent | 10,000 |
| 25-30 | 50% renewed at R, 50% new tenant in downtime: 0.5 x 10,000 + 0.5 x 0 | 5,000 |
| 31-32 | 50% renewed at R, 50% new tenant in free rent | 5,000 |
| 33-60 | both branches paying R | 10,000 |
| 61-72 (forward year) | R | 10,000 |

Check: 22 x 10,000 + 8 x 5,000 + 28 x 10,000 = 540,000 over the hold.

## Direct cap
Year-1 NOI = 10 x 10,000 = 100,000. Value = 100,000 / 0.06 = **1,666,667**.

## DCF
i = 1.08^(1/12) - 1 = 0.00643403, v = 1/(1 + i). Sum of v^m for m = a..b is (v^(a-1) - v^b) / i.

| Step | Arithmetic | Result |
|---|---|---|
| PV of R over months 3-60 | 10,000 x (v^2 - v^60) / i = 10,000 x (0.98725507 - 0.68058320) / 0.00643403 = 10,000 x 47.664041 | 476,640 |
| Less half-rent gap, months 25-32 | 5,000 x (v^24 - v^32) / i = 5,000 x (0.85733882 - 0.81446042) / 0.00643403 = 5,000 x 6.664314 | 33,321.57 |
| PV of operating cash flow | 476,640.41 - 33,321.57 = 443,318.84 | **443,319** |
| Terminal value | forward-year NOI 120,000 / 0.06 | **2,000,000** |
| PV of terminal | 2,000,000 x 0.68058320 | **1,361,166** |
| DCF value | 443,319 + 1,361,166 | **1,804,485** |
| NPV at 8% against price | 1,804,485 - 1,800,000 | **4,485** |

## Unlevered IRR
Total inflows 540,000 + 2,000,000 against 1,800,000 out. Not closed form; solve NPV(i) = 0. Since NPV at 8% is a small positive 4,485, the IRR is a little above 8%: **8.06%** (computed by the script, not derived by hand).
