# Design: Python port of the reference engine (#37)

Status: built, awaiting review. Researched against `main` at `0962c7e`; built on
the percent-fee change (#76) and the 0% loan fix (#78). The findings below describe
the engine before this change added its branch goldens.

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

1. An amortizing loan at `interestRatePercent: 0` computes `0 / 0`. Year-1 debt
   service, DSCR and levered returns come out `null`, with no warning.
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
    jscompat.py           # js_round, js_number, js_keys, to_json
    frames.py             # optional pandas tables
  tests/                  # goldens, lint fixtures, extension policy
```

No runtime dependencies. `pip install ore-format[pandas]` adds the tables.

### API

```python
compute_all(deal: dict) -> dict
compute_portfolio(entries: list[dict]) -> dict   # {"label", "deal"}
lint(deal: object) -> list[dict]
to_json(output: dict) -> str                     # same text as JSON.stringify(x, null, 2)
```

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
   out of `examples/`, so `portfolio.golden.json` does not move.
2. **Differential test**: a seeded script that varies the examples (enums, nulls,
   zeros, dates, terms), keeps the schema-valid ones, runs both engines and
   compares the text. It runs in CI with a fixed seed.

Target: no never-executed block in the TypeScript calculation code that a
schema-valid file can reach.

### Known divergences

Places where the port is not bit-identical to JavaScript by construction, found in
review. None is reachable from the examples or the branch fixtures.

- **Integers above 2^53.** JavaScript holds every number as a double; Python ints
  stay exact. A schema-valid file with an integer that large can differ in its low
  digits. (`power` is the exception: it converts to doubles first.)
- **String sort order.** `sorted()` orders by code point, JavaScript by UTF-16 code
  unit. They differ only for characters outside the Basic Multilingual Plane.
- **Lone surrogates.** `to_json` writes a lone surrogate in a string as the raw character, which
  fails when the text is encoded to a file; `JSON.stringify` writes the escape.
- **`frames.py`.** The optional pandas helpers are not run in CI.
- **`Math.pow`.** Python's `math.pow` and V8's pow are both libm-quality but not
  guaranteed identical: about 3 in 10,000 random fractional pairs differ by one unit in
  the last place. Output rounding hides this and the differential agrees on every case
  tried, but it is agreement after rounding, not bit parity. This was checked on Windows
  (Node 26, Python 3.14) only; Linux with Node 20 is first checked by CI. `power` maps every case where Python
  raises (overflow, zero to a negative power, negative base with a fractional
  exponent) to the double JavaScript returns, pinned by a unit test and the
  `negative-appreciation` branch fixture.

### CI

A second job in `test.yml`: set up Python 3.10 and the newest release, install the
package, run its tests and the differential test. The existing job is unchanged.

### Performance

Pure Python, in the same order of operations. The TypeScript engine takes 0.6 s on
a 300-lease file with 12-month terms; the port will be much slower on such files
(not yet measured). Caching pure results such as `expenses_at` is allowed.
Vectorising is not, unless the output text stays identical.

## Not in this change

A Python CLI, JSON Schema validation, the Excel workbook, publishing to PyPI
(`ore-format` returned no package there; the maintainer should own the name).

Defects are not fixed inside the port. The port mirrors the TypeScript engine, and
a fix lands in both.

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
