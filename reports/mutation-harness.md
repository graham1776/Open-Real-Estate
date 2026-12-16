# Mutation harness report

Run: 2026-12-15, 70 mutation(s), sequential, golden checks only (golden, golden:fee-basis, lint:fixtures).

| | count |
|---|---|
| Killed (a check failed) | 49 |
| Survived (every check still passed) | 21 |
| Invalid (not applicable) | 0 |
| Timeout (no verdict, excluded from the score) | 0 |
| Mutation score (killed / valid) | 70.0% |
| Total time | 82s (1.2s per mutation; baseline 1.1s) |

A survivor is information, not a failure: it marks behaviour that none of the three checks the harness runs (golden, fee-basis, lint fixtures) exercises. `npm test` also runs other tests that the harness skips.

## Survivors

| id | location | what changed | what would catch it |
|---|---|---|---|
| tax-rate-percent | engine/src/index.ts:163 | Implied effective tax rate off by a factor of 10 | A golden with valuation.taxReassessment and no effectiveTaxRatePercent (the derived-rate path, warning tax_rate_derived). Every example that reassesses states the rate. |
| profile-blend-guard | engine/src/index.ts:257 | Zero-weight blend guard den <= 0 changed to den < 0 | Probably equivalent: only differs when the blend weights sum to exactly zero. A fixture with a zero-weight profile mix would pin it. |
| rollover-horizon-guard | engine/src/index.ts:275 | Rollover horizon guard t >= h changed to t > h | Probably equivalent: a rollover that starts exactly at the horizon contributes nothing either way. A horizon-boundary golden would settle it. |
| option-rent-capped-at-market | engine/src/index.ts:351 | Renewal option rent no longer capped at market | A golden whose renewal option (fixed or percent_of_market) is ABOVE projected market at expiry, so the cap at market bites. Existing options are at or below market. |
| contract-escalation-after-last | engine/src/index.ts:448 | Escalation after the last schedule step begins a month late | Probably equivalent: at the month the last step starts the escalation count is zero, so the factor is 1 either way. |
| fixed-amount-step | engine/src/index.ts:453 | Fixed-amount escalation applies one extra step | A golden with a fixed_amount escalation on an in-place lease (no example uses fixed_amount at all). |
| abatement-percent | engine/src/index.ts:466 | Partial free rent always abates 100 percent | A golden with a partial rent abatement (percentAbated below 100). The only abatement in the examples is 100 percent. |
| cap-basis-default | engine/src/index.ts:540 | Default cap basis changed from compounded to cumulative | A golden with an expense cap that leaves basis out, run long enough (3+ years) for cumulative and compounded to differ. The example states the basis explicitly. |
| cap-non-cumulative-prev | engine/src/index.ts:549 | Non-cumulative cap ignores the prior year's billed amount | A golden with expenseCap.basis non_cumulative. No example uses that basis. |
| prorata-share | engine/src/index.ts:608 | Stated pro-rata share ignored in favor of SF share | A golden where proRataSharePercent differs from leasedSF over buildingSF. Every stated share (100) equals the SF share. |
| mg-stop-per-sf | engine/src/index.ts:616 | Expense stop not converted to a building-level base | A golden with a modified-gross lease using expenseStopPerSF (warning mg_stop_applied). None of the examples does. |
| mg-base-year-deflation | engine/src/index.ts:625 | Estimated base-year expenses not deflated | A golden with a modified-gross lease that states baseYear but not baseYearExpenseAmount (warning mg_base_year_estimated). The example states the exact amount, so the deflation path never runs. |
| ti-funding-month | engine/src/index.ts:684 | Unfunded in-place TI default funding month moved from month 1 to month 0 | A golden with an in-place lease that has unfunded tenantImprovements and no fundingDate. Every example funds with a date. |
| lc-percent-of-rent | engine/src/index.ts:693 | In-place leasing commission percent scaled by 10 | A golden with in-place leasingCommissions given as percentOfTotalRent. No example uses it. |
| recovery-fraction-cap | engine/src/index.ts:750 | NNN recovery fraction no longer capped at 100 percent of the building | A fixture where NNN leased square feet exceed the building (overlapping suites). A guard case; lint may already reject such files, in which case it is unreachable. |
| fee-den-guard | engine/src/index.ts:778 | Recoverable-fee solver loses its non-positive denominator guard | A fixture where recoverable percent fees are 100 percent or more of revenue, so the solver denominator is not positive. An extreme edge case. |
| pv-annual-period | engine/src/index.ts:845 | Annual end-of-period discounting uses year y instead of y + 1 | A golden with discountTiming annual and the end convention. Every example discounts monthly. |
| directcap-in-place | engine/src/index.ts:885 | In-place NOI annualized by 11 instead of 12 | A golden with directCap.noiBasis in_place. No example uses it. |
| directcap-below-line | engine/src/index.ts:896 | Below-the-line items added instead of deducted in direct cap | A golden with directCap.deductBelowTheLineItems true and non-zero below-the-line expenses. The flag is only exercised on the terminal value. |
| terminal-appreciation | engine/src/index.ts:990 | Grown-purchase-price terminal appreciates one year short | A golden with terminalValue.method grown_purchase_price. No example uses it. |
| debt-principal-cap | engine/src/index.ts:1050 | Principal repayment no longer capped at the balance | A golden where the loan fully amortizes inside the horizon (short amortizationMonths), so the final principal payment hits the balance cap. |

## Killed

| id | location | caught by | time |
|---|---|---|---|
| month-index-offset | engine/src/index.ts:31 | golden, golden:fee-basis | 1.0s |
| psf-year-divisor | engine/src/index.ts:41 | golden | 1.1s |
| growth-step-boundary | engine/src/index.ts:50 | golden | 1.1s |
| growth-first-year | engine/src/index.ts:58 | golden | 1.0s |
| sum-lower-bound | engine/src/index.ts:67 | golden, golden:fee-basis | 1.0s |
| round2-floor | engine/src/index.ts:63 | golden | 1.1s |
| round0-floor | engine/src/index.ts:62 | golden | 0.9s |
| escalation-step-ceil | engine/src/index.ts:184 | golden | 1.1s |
| escalation-k-zero | engine/src/index.ts:185 | golden | 1.0s |
| escalation-simple-interest | engine/src/index.ts:186 | golden | 1.1s |
| cpi-floor-min | engine/src/index.ts:193 | golden | 1.1s |
| cpi-cap-max | engine/src/index.ts:194 | golden | 1.1s |
| renewal-probability-percent | engine/src/index.ts:278 | golden | 0.9s |
| renewal-rent-percent | engine/src/index.ts:289 | golden | 1.1s |
| new-tenant-downtime-start | engine/src/index.ts:302 | golden | 1.1s |
| option-percent-of-market | engine/src/index.ts:342 | golden | 1.3s |
| option-fixed-escalation | engine/src/index.ts:377 | golden | 1.1s |
| free-rent-boundary | engine/src/index.ts:415 | golden | 1.2s |
| contract-step-boundary | engine/src/index.ts:438 | golden | 1.2s |
| abatement-end-boundary | engine/src/index.ts:465 | golden, golden:fee-basis | 1.2s |
| controllable-default | engine/src/index.ts:493 | golden | 1.3s |
| percent-fee-scale | engine/src/index.ts:502 | golden, golden:fee-basis | 1.2s |
| expense-per-sf | engine/src/index.ts:509 | golden | 1.4s |
| expense-below-line | engine/src/index.ts:513 | golden | 1.3s |
| cap-percent-scale | engine/src/index.ts:539 | golden | 1.1s |
| cap-skip | engine/src/index.ts:668 | golden | 1.3s |
| expiry-boundary | engine/src/index.ts:606 | golden | 1.0s |
| fee-egr-floor | engine/src/index.ts:790 | golden:fee-basis | 1.2s |
| gv-dedup | engine/src/index.ts:787 | golden | 1.1s |
| cashflow-lc | engine/src/index.ts:801 | golden | 1.1s |
| directcap-cap-rate | engine/src/index.ts:898 | golden | 1.2s |
| directcap-mtm-discount | engine/src/index.ts:906 | golden | 1.3s |
| terminal-cap-rate | engine/src/index.ts:984 | golden | 1.2s |
| terminal-reassessment-rate | engine/src/index.ts:981 | golden | 1.2s |
| terminal-unfunded | engine/src/index.ts:996 | golden | 1.2s |
| reversion-discount | engine/src/index.ts:1000 | golden | 1.4s |
| debt-ltv | engine/src/index.ts:1028 | golden | 1.4s |
| debt-io-boundary | engine/src/index.ts:1045 | golden | 1.1s |
| debt-amortization | engine/src/index.ts:1048 | golden | 1.1s |
| debt-dscr | engine/src/index.ts:1064 | golden | 1.3s |
| irr-bracket | engine/src/index.ts:1073 | golden | 1.1s |
| returns-terminal | engine/src/index.ts:1098 | golden | 1.3s |
| returns-levered-service | engine/src/index.ts:1111 | golden | 1.4s |
| sensitivity-selling-costs | engine/src/index.ts:1168 | golden | 1.1s |
| annual-rollup-months | engine/src/index.ts:1189 | golden, golden:fee-basis | 1.2s |
| yield-cost-base | engine/src/index.ts:1224 | golden | 1.3s |
| roll-rent-percent | engine/src/index.ts:1263 | golden | 1.2s |
| inplace-vs-market-gap | engine/src/index.ts:1303 | golden | 1.1s |
| portfolio-levered-debt | engine/src/index.ts:1473 | golden | 1.0s |
