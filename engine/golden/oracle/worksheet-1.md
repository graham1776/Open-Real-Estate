# Worksheet 1: one gross lease, flat rent, no expenses

File: `deal-1.ore`. A first-year analyst can check every line with a calculator.

## Inputs
- 10,000 SF at $1.00/SF/month, flat, gross, expires 2040 (past the 5-year hold). No expenses, no vacancy, no credit loss.
- Direct cap rate 6.00%. DCF: 5-year hold, 8.00% discount rate, monthly timing, end-of-period, terminal = forward-year NOI at a 6.00% cap, no selling costs.
- Purchase price 2,000,000.

## Direct cap
| Step | Arithmetic | Result |
|---|---|---|
| Monthly rent | 10,000 x 1.00 | 10,000 |
| Year-1 NOI | 12 x 10,000 | 120,000 |
| Value | 120,000 / 0.06 | **2,000,000** |

## DCF
Monthly rate i = 1.08^(1/12) - 1 = 0.00643403.

| Step | Arithmetic | Result |
|---|---|---|
| Annuity of 60 monthly payments | (1 - 1.08^-5) / i = (1 - 0.68058320) / 0.00643403 | 49.644903 |
| PV of operating cash flow | 10,000 x 49.644903 | **496,449** |
| Terminal value | forward-year NOI 120,000 / 0.06 | **2,000,000** |
| PV of terminal | 2,000,000 x 1.08^-5 = 2,000,000 x 0.68058320 | **1,361,166** |
| DCF value | 496,449 + 1,361,166 | **1,857,615** |
| NPV at 8% against price | 1,857,615 - 2,000,000 | **-142,385** |

## Unlevered IRR (par-bond shortcut)
Cash flows: -2,000,000 at month 0, +10,000 every month, +2,000,000 at month 60. The coupon is 10,000 / 2,000,000 = 0.5% per month and the principal comes back at par, so the monthly IRR is exactly 0.5%. Annualized as (1.005)^12 - 1 = 1.06167781 - 1 = **6.17%**. (Total profit 600,000, equity multiple 1.30x. The annualization convention is not stated in the spec; this figure pins the engine convention and is raised as an upstream issue.)

## Mid-period variant (`periodConvention: "mid"`)
Each operating flow is received half a month earlier, so the operating PV is the end-of-period PV times (1 + i)^0.5 = 1.08^(1/24) = 1.0032124. 496,449 x 1.0032124 = **498,044**. The reversion still discounts from the end of month 60, so it stays 1,361,166. DCF value = 498,044 + 1,361,166 = **1,859,210**.
