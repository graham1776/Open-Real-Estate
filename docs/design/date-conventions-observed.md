# Date conventions: what the engine does today

Status: observed, not prescriptive. This page records what the reference engine
does with dates at month boundaries so that another implementation (the Excel
workbook, a Python port, a third-party engine) can compare against it. It does
not say the behaviour is right. Where it looks wrong, a separate issue is open
or proposed; none of them is fixed here.

The fixtures are in `engine/golden/dates/` (22 valid files, 9 not-valid files),
the locked outputs beside them, and `npm run golden:dates` checks them. Every
fixture is one synthetic 1,000 SF gross lease at $2,000 a month, one flat
$600-a-year expense, no growth, no vacancy, analysis start 2030-01-01 unless a
row says otherwise. The market profile pays $2,500 a month, has 2 months of
downtime and renews 0% of the time, so a lease's last billed month shows as a
clean drop. Months below count from the analysis start (month 1 = January 2030).

## What the engine does today

A date is read as its calendar month. The day is dropped: `monthIndex` splits the
string on "-" and uses year and month only. Everything else follows from that.

- A lease is active from its commencement month through its expiration month,
  both whole months. No day is prorated.
- A rent step, free-rent window, funding date or market term moves on whole
  calendar months.
- Months, not days, are counted. The `leap-year-term-escalation` fixture only
  confirms there is no day-count effect on a 12-month step across February 29.

## Valid files

Scheduled base rent per month, from the locked outputs.

| Case (file in `valid/`) | Observed |
|---|---|
| `expire-on-1st` (2030-07-01) | Billed months 1 to 7, then 2 months of downtime. The 1st bills the whole month. |
| `expire-on-30th` (2030-06-30) | Billed months 1 to 6, then downtime. One day earlier than the 1st-of-July case, one month shorter. |
| `expire-on-31st` (2030-07-31) | Identical to `expire-on-1st`. |
| `expire-on-feb28-leap-year` / `expire-on-feb29` (2028) | Identical to each other: billed through February, then downtime. |
| `commence-on-1st`, `commence-mid-month`, `commence-on-31st` (2030-03) | Identical: nothing in months 1 and 2, full $2,000 from month 3. No proration of the first month. |
| `asof-mid-month-start-same-day`, `-start-first` | Identical outputs. A mid-month `asOfDate` or `analysisStartDate` is read as its month. |
| `asof-mid-month-start-next-first` | Same rent, a one-month-later timeline: weighted-average lease term to expiry is 1.92 years against 2.00, because the term is measured from the analysis start. |
| `step-on-last-day` (2030-06-30) | Rises to $2,200 in month 6 (June). |
| `step-on-mid-month` (2030-06-15) | Same as above: month 6. |
| `step-on-1st-of-next-month` (2030-07-01) | Rises in month 7 (July). A step dated the last day of June is one month earlier than one dated the 1st of July. |
| `leap-year-term-escalation` (2027-03 to 2029-02, 3% every 12 months) | Steps at month counts from the last enumerated step; no day-count effect from 2028 being a leap year. |
| `market-term-12-months`, `-13-`, `-18-` | After the lease expires (March) and 2 months of downtime the new tenant bills for exactly 12, 13 or 18 months, then downtime and the next tenant. |
| `free-rent-ends-month-end` (2030-03-31) | Months 1 to 3 abated, rent from month 4. |
| `free-rent-ends-mid-month` (2030-03-15) | Identical: March abated in full. |
| `free-rent-ends-1st-of-next-month` (2030-04-01) | Months 1 to 4 abated: one day into April abates all of April. |
| `free-rent-starts-mid-month` (2030-01-15) | Identical to a 2030-01-01 start: January abated in full. |

## Files that are not valid (`observed-invalid/`)

The schema rejects all of these (`format: date`, `integer`, required). What lint
and the engine do today:

| Case | Schema | Lint | Engine |
|---|---|---|---|
| `market-term-18-5-months` | rejects (integer) | `month_count_not_integer` at the profile's `termMonths` | Refuses (`OreInputError`). Before issue #141 it computed: after the 18-month second lease the unit sat empty for 22 months (rent months 6-24, none in 25-46) and the next tenant started in month 47 instead of 26. |
| `date-month-13` (expiration 2030-13-01) | rejects | no issue | Computes; month 13 is read as the 13th month, so the lease bills 13 months. |
| `date-month-unpadded` (2030-1) | rejects | no issue | Computes; read as January 2030. |
| `date-feb-30`, `date-feb-29-non-leap` | reject | no issue | Compute; read as February 2030. |
| `date-not-a-date` ("TBD") | rejects | no issue | Computes; the lease contributes nothing in any month, with no warning. |
| `start-date-month-13`, `start-date-feb-30` | reject | no issue | Compute; read as month 13 (a year later) and February. |
| `start-date-omitted` | rejects (required) | no issue | Computes using `rentRoll.asOfDate`. |

These records are locked so a future lint rule shows up as a changed record
(re-lock with `node engine/golden/dates/run-dates.mjs --update` and say so in
the commit), not as a silent difference.

## Where this looks wrong

Each is a proposed issue, not a change in this branch: the day ignored at
boundaries (a lease expiring on the 1st bills a month; a step dated the 30th is
a month earlier than one dated the 1st), lint accepting malformed dates and a
lease disappearing on `TBD`, and a missing `analysisStartDate` passing lint.
A fractional market term dropping the next rollover is fixed: lint and the
engine now refuse a fractional month count (#141).

## Other implementations

The Excel workbook and the Python port are not run against these fixtures in
this branch. To add them: copy `valid/*.ore` into `excel/fixtures/` (the Excel
tests read every file there) and run the Python port's golden comparison on
`golden/*.golden.json`. The monthly rows in each golden (`monthly`) are the
comparison target.
