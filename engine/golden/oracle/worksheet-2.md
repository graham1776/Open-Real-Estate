# Worksheet 2: one NNN lease, 3% annual step, fully recovered expenses

File: `deal-2.ore`.

## Inputs
- 20,000 SF at $1.00/SF/month starting 2026-01-01, rent steps up 3% every 12 months. Expires 2040.
- NNN, 100% pro rata share. One expense: 60,000/year, recoverable, no growth. Recoveries equal expenses, so NOI equals base rent.
- Direct cap 6.00%. DCF: 5-year hold, 7.00% discount rate, monthly, end-of-period, terminal forward-year NOI at a 6.50% cap, no selling costs. Price 4,000,000.

## Rent by year
Monthly rent in year k = 20,000 x 1.03^(k-1). Annual NOI: 240,000; 247,200; 254,616; 262,254.48; 270,122.11; year 6 (forward year) = 240,000 x 1.03^5 = 240,000 x 1.1592741 = 278,225.78.

## Direct cap
Year-1 NOI = 12 x 20,000 = 240,000. Value = 240,000 / 0.06 = **4,000,000**.

## DCF
Monthly rate i = 1.07^(1/12) - 1 = 0.00565415.

Within one year the rent is level, so each year is a 12-payment annuity discounted back to the start of that year:

- 12-month annuity factor a12 = (1 - 1/1.07) / i = 0.06542056 / 0.00565415 = 11.570371
- Year k is worth 20,000 x 1.03^(k-1) x a12 x 1.07^-(k-1) = 20,000 x a12 x q^(k-1) with q = 1.03/1.07 = 0.9626168
- Sum of q^0..q^4 = (1 - q^5) / (1 - q) = (1 - 0.8265464) / 0.0373832 = 4.639884

| Step | Arithmetic | Result |
|---|---|---|
| PV of operating cash flow | 20,000 x 11.570371 x 4.639884 | **1,073,704** |
| Terminal value | 278,225.78 / 0.065 | **4,280,397** |
| PV of terminal | 4,280,397 x 1.07^-5 = 4,280,397 x 0.71298618 | **3,051,864** |
| DCF value | 1,073,704 + 3,051,864 | **4,125,567** (full precision 4,125,567.2; the two rounded parts add to 4,125,568) |
| NPV at 7% against price | 4,125,567 - 4,000,000 | **125,567** |

## Unlevered IRR
Flows: -4,000,000 at month 0, the rent above monthly, 4,280,397 added at month 60. No closed form; solve NPV(i) = 0 for the monthly rate i. The oracle script bisects on the monthly rate (200 halvings) and annualizes as (1 + i)^12 - 1. Annual IRR **7.77%** (computed by the script, not derived by hand; pins the engine IRR convention). It must sit above 7% because the DCF value (4,125,567) exceeds the price.
