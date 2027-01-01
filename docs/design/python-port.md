# Design: Python port of the reference engine (#37)

Status: built and reworked after an independent review (six reviewers, 16 December
2026); the rework tracks are in review. Researched against `main` at `0962c7e`; built
on the percent-fee change (#76) and the 0% loan fix (#78). The research findings below
describe the engine before this change added its branch goldens.

## Goal

A second implementation of the calculation methodology, in Python, that produces
the same output as the TypeScript engine for the same file. The TypeScript engine
stays the reference.

## What the research found

**The goldens alone do not pin the engine down.** Running all eight examples and
the portfolio leaves 60 blocks of the calculation code never executed. The five
Excel stress files reduce that to 26. Paths no example reaches include MG
base-year and expense-stop recoveries, the `non_cumulative` and `cumulative`
expense caps, annual discount timing, `fee_simple`, fixed-amount escalations, the
`in_place` and `custom` direct-cap bases, and the exit-price and
grown-purchase-price terminal methods. A port could pass every golden and be wrong
in all of them.

**Floating point is not the obstacle.** 3,773 `pow` calls of the shapes the engine
uses gave bit-identical results in Node 26 and Python 3.14 on Windows. Linux with
Node 20 (the CI setup) is not yet checked.

**Language semantics are the obstacle.** Each of these changes output silently or
raises:

| JavaScript behaviour | What the port does |
|---|---|
| `Math.round` rounds halves up; Python `round` rounds halves to even | One `js_round` helper |
| Python 3.12+ `sum()` compensates float error; the engine adds left to right | Explicit loops, never `sum()` or `math.fsum` on floats |
| Warning text interpolates numbers (`3`, not `3.0`; `-0` prints `0`) | One `js_number` formatter, used by warnings and JSON output |
| `{}` is truthy; `??` tests only null | Presence is always `is not None`; port `!x` tests (price `0`) case by case |
| Integer-like object keys sort first, so a profile named `"2"` is "first" | One `js_keys` helper wherever "first profile" or profile order matters |
| Division by zero gives `Infinity` or `NaN`, serialised as `null` | Guard at the sites that can reach it |
| A write at a negative array index is ignored; Python wraps to the end | Guard rollover events before month 0 (a lease already expired at the start) |
| The rollover memo is keyed by profile object identity | Key by `id(profile)`, and store the entry before recursing |

**Two defects in the TypeScript engine**, both reproduced on schema-valid files
that lint clean:

1. An amortizing loan at `interestRatePercent: 0` computed `0 / 0`; year-1 debt
   service, DSCR and levered returns came out `null`, with no warning. **Fixed**
   upstream in #78 and locked by `engine/golden/debt.test.mjs`, which the Python
   suite mirrors (`DebtMirror` in `python/tests/test_engine_features.py`), and by
   the `debt-corners` branch fixture.
2. `directCap.excludeExpenseIds` is ignored unless `noiBasis` is `year1`, but the
   `exclusions_added_back` warning still says the expenses were added back.

## Design

### Layout

```
python/
  pyproject.toml          # distribution ore-format, import ore_format, Python >= 3.10
  src/ore_format/
    engine.py             # mirrors engine/src/index.ts, function for function
    lint.py               # mirrors lint() and COMPUTED_ENUMS
    jscompat.py           # JavaScript number and string rules: js_round, js_number, js_string, to_json
    errors.py             # OreInputError, with a JSON-Pointer-style path
    io.py                 # load() and validate() / check() (schema validation is an optional extra)
    cli.py, __main__.py   # `python -m ore_format` and the `ore-py` script
    types.py, py.typed    # TypedDicts for the plain-dict results; typing marker
    frames.py             # optional pandas tables
    schema/               # copies of spec/schema/*.json, kept in sync by a test
  tests/                  # goldens, lint fixtures, oracle comparisons, differential, installed-package check
```

### Function mapping

`engine.py` keeps the order of `engine/src/index.ts`. Every top-level TypeScript
function has a Python function of the same name in snake_case; a private TypeScript
function gets a leading underscore. `python/tests/test_structure.py` reads
`index.ts` and fails when a function has no Python counterpart, so a new TypeScript
function cannot be left unported. Where one differs, the table says how.

| TypeScript (`index.ts`) | Python (`engine.py`) |
|---|---|
| `monthIndex`, `yearOf`, `monthlyTotal`, `rateForYear`, `growthFactor`, `sum` | `_month_index`, `_year_of`, `_monthly_total`, `_rate_for_year`, `_growth_factor`, `_sum` (explicit left-to-right loop) |
| `emptyStreams`, `addInto` | `_empty_streams`, `_add_into` (mutates `dst` in place, as the TypeScript does) |
| `resolveTaxReassessment`, `itemGrowthCurve`, `escalationFactor` | `_resolve_tax_reassessment`, `_item_growth_curve`, `_escalation_factor` |
| `profileFor`, `rolloverProfileOf`, `marketRate`, `blendedMarketMonthlyRent` | `_profile_for`, `_rollover_profile_of`, `_market_rate`, `_blended_market_monthly_rent` |
| `rolloverStreams`, `resolveRenewalOption`, `rolloverWithRenewalOption` | `_rollover_streams` (memo keyed by `id(profile)`), `_resolve_renewal_option`, `_rollover_with_renewal_option` |
| `leaseSegment`, `termRentTotal`, `contractRate`, `abatement` | `_lease_segment`, `_term_rent_total`, `_contract_rate`, `_abatement` |
| `isControllable`, `expensesAt`, `leaseRecovBase`, `capCeilingsAnnual` | `_is_controllable`, `_expenses_at`, `_lease_recov_base`, `_cap_ceilings_annual` |
| `buildModel` | `build_model` |
| `stabilizedAnnualNOI`, `pvOf` | `_stabilized_annual_noi`, `_pv_of` |
| `computeDirectCap`, `computeDCF`, `buildDebt` | `compute_direct_cap`, `compute_dcf`, `build_debt` |
| `irrAnnual`, `computeReturns`, `computeSensitivity` | `_irr_annual` (carries the NaN guard), `compute_returns`, `compute_sensitivity` |
| `annualTable`, `withYieldOnCost`, `computeLeaseMetrics` | `annual_table`, `_with_yield_on_cost`, `_compute_lease_metrics` |
| `computeAll`, `computePortfolio` | `compute_all`, `compute_portfolio` |
| `lint` and its helpers | `lint.py`: `lint`, `_pointer`, `_issue`, `_enum_issues`, `_rollover_profile_issues`, `_unused_profile_issues`, `_space_type_issue`, `_snake_case` |

**Python-only helpers** in `engine.py` (the first eleven below stand in for a repeated
pattern in the TypeScript; the last five exist only in Python):

| Helper | Stands for |
|---|---|
| `_first` | `a ?? b ?? c`: the first value that is not `None` (Python `or` would skip `0`) |
| `_obj` | `x ?? {}` before an optional chain |
| `_start_of` | `deal.valuation?.analysisStartDate ?? deal.rentRoll.asOfDate` |
| `_growth_of` | `deal.marketAssumptions?.growth?.[key]` |
| `_profiles_of` | the leasing-profile table, or `{}` |
| `_expense_items` | `deal.expenses?.items ?? []` |
| `_tax_override` | the reassessed tax line, as `(expenseId, annual amount)` |
| `_is_nnn` | the inline "profile recovers like a net lease" test |
| `_hold_months` | the inline `holdPeriodMonths ?? holdPeriodYears * 12` |
| `_terminal_noi` | the inline terminal-NOI basis switch in `computeDCF` |
| `_total` | a left-to-right total used by returns |
| `_profile_path`, `_whole_months` | build a JSON path; refuse a fractional month count (see Known divergences) |
| `_horizon_for` | the monthly model length: hold plus 36 months, at least 48 (one place for a rule TypeScript repeats) |
| `_is_number`, `_check_deal` | the input checks that raise `OreInputError` |

`lint.py` also has a small `_list` helper, and `engine.py` has the `Warnings` and `_Ctx` classes.

**The lint split.** The TypeScript `lint` is one long function with its option and
rent-step checks inline. `lint.py` moves those into `_option_issues` and
`_rent_step_issues`, called from `lint` in the same order, so the issue list comes
out in the same order. Lint does no JSON Schema validation: a clean lint is not a
schema-valid file.

Helpers with no Python twin by name are listed, with reasons, in
`test_structure.py`: `leasingProfilesOf` and `expenseIdsOf` are inlined in `lint()`.

No runtime dependencies. `pip install ore-format[pandas]` adds the tables.

### API

```python
compute_all(deal: dict) -> dict
compute_portfolio(entries: list[dict]) -> dict   # {"label", "deal"}
lint(deal: object) -> list[dict]
to_json(output: dict) -> str                     # same text as JSON.stringify(x, null, 2)
load(source) -> dict                             # a .ore / .ore.json path, or JSON text
validate(deal) -> list[dict]                     # JSON Schema issues (needs the [validate] extra)
check(deal) -> list[dict]                        # validate, then lint
annual_frame / monthly_frame / rent_roll_frame / sensitivity_frame   # pandas, optional
```

`python/README.md` is the user-facing reference for these, the command line and the
pandas tables.

Output keys keep their JSON names (`indicatedValue`), so one data dictionary
serves both engines. Function names are snake_case.

### What "exact" means

`to_json(compute_all(deal))` equals the golden file's text. No tolerance, same key
order, same warning order and wording. Lint matches `code`, `severity` and `path`,
as `spec/validation.md` already says.

### Conformance beyond the examples

1. **Branch fixtures**, in `engine/golden/branches/`: small synthetic files that
   reach the paths no example reaches, each with a locked golden. They are
   language-neutral, so they tighten conformance for any implementation. They stay
   out of `examples/`, so `engine/golden/portfolio.golden.json` does not move
   (`engine/golden/branches/portfolio.golden.json` aggregates every branch file, so it
   does grow with them).
2. **Differential test** (`python/tests/differential.mjs`, needs the npm dev
   dependencies and a built `engine/dist`): a seeded script that varies the
   examples, branch files and Excel fixtures, keeps the schema-valid ones, runs both
   engines and compares the text and the lint results. It edits scalars (enums, nulls,
   zeros, dates, terms) and also whole parts: it clones and deletes leases, adds and
   removes expense items, leasing profiles, vacant suites, debt, `dcf`, `directCap`
   and `reconciliation`, and varies `buildingSF`, `analysisStartDate`, base rent,
   expense amounts and units, hold months (1 to 360), the debt grid, expense caps that
   bind from year 2 on, and free rent that ends at the horizon. It runs in CI with a
   fixed seed; `--cases 600` takes about 10 s. Fractional `downtimeMonths` and
   `freeRentMonths` are left out (see the divergences). With the rework, seeds 1, 2
   and 3 agree on all 600 cases each, and seed 7 on 3,000. Planted bugs (a cap
   formula off by one year, a TI funded at the horizon, a gross-up guard) are caught
   by seed 1.
3. **Reference oracle** (`python/tests/ts_oracle.mjs`, called by `oracle.py`): runs
   the TypeScript engine on a JSON request. The unit suite uses it for what has no
   golden file: lint message text on every invalid fixture, example and branch file;
   schema-invalid but computable deals (a stated conclusion left out, an option
   without its rent, an empty profile table, debt with neither amount); and
   one-deal and mixed-start portfolios, which reach the zero-denominator guards.
   Those tests skip, with a message, when node or `engine/dist` is missing.
4. **Structure test** (`test_structure.py`): every function in `index.ts` has a
   Python twin.

Target: no never-executed block in the TypeScript calculation code that a
schema-valid file can reach.

### Known divergences

Places where the port differs from the TypeScript engine, found in review. None is
reachable from the examples or the branch fixtures.

- **Fractional months raise an error instead of mirroring the reference.** A
  fractional `downtimeMonths` on a vacant suite (and the same class of input, such as
  a fractional `freeRentMonths`) makes the TypeScript engine silently drop the new
  tenant's lease, the defect reported upstream as issue #93. The port does not copy
  that: it raises `OreInputError` naming the field and the issue. This is a
  divergence on purpose; when #93 is fixed in the reference, the port should follow
  and the error go away.
- **Stricter on invalid input.** On a file the schema rejects, the TypeScript engine
  often returns output; the port raises `OreInputError` with a path where required
  structure is missing (`rentRoll`, `property.physical.buildingSF`, a lease's
  `leaseId` or `leasedSF`, a portfolio entry without a label, a deal that is not an
  object), instead of a bare `KeyError`. A rent unit outside the enum still differs:
  the reference carries `NaN` through the model and prints `null`; the port does not
  mirror that. Not every invalid shape is covered: a fractional value in a field the
  schema types as an integer (for example `renewalTermMonths`, `holdPeriodMonths`) can
  still raise a plain `TypeError`. Valid input stays text-exact.
- **Integers above 2^53.** JavaScript holds every number as a double; the port now
  converts a computed integer of that size to a float before printing, so the text
  is JavaScript's shortest form, not Python's exact digits. (Fixed in the rework;
  `power` always converted to doubles.)
- **Sign of zero.** `js_round` and `div` keep the sign of a zero result as JavaScript
  does (`-0` prints as `0` in output text either way). Fixed in the rework.
- **String sort order.** Portfolio deal labels are sorted by UTF-16 code unit, as
  `Array.sort` does, not by code point. Fixed in the rework.
- **Lone surrogates.** `to_json` writes a lone surrogate in a string as the lowercase
  escape, as `JSON.stringify` does. Fixed in the rework.
- **`frames.py`.** The optional pandas helpers are tested (the CI job installs the
  `[all]` extra), but they are a convenience layer with no TypeScript counterpart.
- **`Math.pow`.** Python's `math.pow` and V8's pow are both libm-quality but not
  guaranteed identical: about 3 in 10,000 random fractional pairs differ by one unit in
  the last place. V8's own pow is not correctly rounded either, so this cannot be
  closed from the Python side. Output rounding hides this and the differential agrees on every case
  tried, but it is agreement after rounding, not bit parity. This was checked on Windows
  (Node 26, Python 3.14) only; Linux with Node 20 is first checked by CI. `power` maps every case where Python
  raises (overflow, zero to a negative power, negative base with a fractional
  exponent) to the double JavaScript returns, pinned by a unit test and the
  `negative-appreciation` branch fixture.

### CI

A second job in `test.yml`: set up Python 3.10 and the newest release, install the
package with its extras (`pip install "./python[all]"`), check the installed copy
(`python/tests/check_installed.py`: schemas, `py.typed`, the console script, and
`compute` output equal to a golden file, run from a temporary directory), run the unit
tests and the differential test. The existing job is unchanged.

### Performance

Pure Python, in the same order of operations: three to five times slower than the
TypeScript engine, roughly linear in the number of leases, text identical. Measured
with Python 3.14 and Node 26 on Windows 11 (one laptop; absolute times vary by
machine, the ratio is the claim):

| Input | Python | Node |
|---|---|---|
| `examples/estate-mark-to-market.ore`, the largest example (mean of five warm runs) | 0.05 to 0.08 s | 0.014 to 0.022 s |
| 100 / 200 / 300 leases, one call each (the multi-tenant example's first lease repeated, 200 SF each, expiries spread over six years) | 0.12 to 0.17 / 0.22 to 0.33 / 0.32 to 0.49 s | 0.04 to 0.05 / 0.07 to 0.10 / 0.09 to 0.15 s |

Two measurement passes, one on a quiet machine and one on a loaded one, give the
ranges above. The ratio, about 3 to 4 times slower than Node, was steady, and the
Python output text was identical in every run. Caching pure results such as
`expenses_at` is allowed. Vectorising is not, unless the output text stays identical.

## Not in this change

The Excel workbook, and publishing to PyPI (`ore-format` returned no package there;
the maintainer should own the name).

Defects are not fixed inside the port. The port mirrors the TypeScript engine, and
a fix lands in both. The two deliberate exceptions are in the divergences above.

## What the review found

Six reviewers worked from the built port in December 2026. Output fidelity held:
3,598 of 3,600 schema-valid mutated deals matched the reference text exactly, and the
two that did not were the fractional-months crash and the integer-above-2^53 print.
Lint matched on every corpus file and every probe it was given. The weaknesses were
around the edges: a raw exception on invalid input, a thin test suite (70 planted
bugs, 13 survived, mostly in expense caps, the free-rent boundary and portfolio zero
guards), a differential generator that only varied scalars, no mapping from the
TypeScript functions to the Python ones, and a stale performance note. The rework
tracks address these; the tests described above are the track that closes the
test gaps, and it adds nine branch fixtures plus the oracle tests.

## Order of work

1. The 0% loan defect (#78), fixed in the engine and workbook. The exclusion
   defect (#79) waits on a choice of behaviour; the port copies today's.
2. Branch fixtures and goldens.
3. The package, the differential test and the CI job.

Build on the percent-fee change (#76), which moves seven goldens. Porting the
engine before it would mean porting the fee arithmetic twice.

## For the maintainer

1. **Same-PR rule.** Should an engine methodology change have to update Python in
   the same PR, as it already does the workbook? Proposed: yes. CI enforces it, and
   a port that lags is a second set of numbers. The cost is a third place to edit
   for every engine change.
2. **Location.** `python/` in this repository (proposed), so one CI run compares
   both engines, or a separate repository.
