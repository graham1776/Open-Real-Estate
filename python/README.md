# ore-format (Python)

A Python port of the ORE reference calculation engine, with a loader, a JSON
Schema validator, a command line and pandas tables. The package has no required
dependencies.

## What it is, and why

ORE (Open Real Estate) is an open JSON format for property-level underwriting
data, plus a reference engine that turns a file into NOI, cash flows, direct
cap, DCF, returns and sensitivity tables. The reference engine is the
TypeScript one in `engine/`. This package is the same calculation for Python
users, so an analyst can run a `.ore` file from a notebook or a script without
Node.

**What "same" means.** For every file in `examples/` and every golden branch
file, `compute_all()` plus `to_json()` writes the same text as the reference
engine, character for character, and a seeded differential check compares both
engines on varied inputs (see Conformance). The honest limits:

- Agreement is after the engine's own rounding, not bit parity of every
  intermediate. Python and V8 can differ by one unit in the last place in
  `pow()`; the port reproduces `Math.pow` as closely as it can, and the
  difference does not survive the engine's rounding on the checked inputs.
- The contract covers schema-valid files. A file the schema rejects is outside
  it: this port is stricter than the reference there and raises
  `OreInputError` with the path of the problem where the reference would
  produce output or fail with a bare exception. One deliberate case: a
  fractional `downtimeMonths` on a vacant suite is refused rather than
  mirrored (see upstream issue #93).
- `lint()` checks cross-field rules only. A clean lint does not mean the file is
  schema-valid; use `validate()` or `check()` for that.
- Output is a Python `dict`, and `to_json()` reproduces the reference text.
  Numbers inside the dict are Python `int` and `float`.

## Install

Not yet published. From a clone of the repository:

```bash
pip install ./python               # the engine, linter, loader and CLI: no dependencies
pip install "./python[validate]"   # adds validate()/check() schema validation (jsonschema)
pip install "./python[pandas]"     # adds ore_format.frames (pandas 2 or later)
pip install "./python[all]"        # both extras
```

Python 3.10 to 3.14. The JSON Schema files ship inside the package, so
`validate()` works from an installed copy.

## Quick start

With a file from the repository's `examples/` folder (or any `.ore` file of your own):

```python
from ore_format import check, compute_all, load, to_json

deal = load("examples/single-tenant-nnn.ore")   # a path, or JSON text
problems = [p for p in check(deal) if p["severity"] == "error"]
assert not problems, problems
out = compute_all(deal)
print(out["noi"]["year1NOI"])      # 783929
print(to_json(out)[:60])           # the same text the reference engine writes
```

A deal can also be a plain dict. This tiny one is schema-valid and runs as is:

```python
from ore_format import compute_all, validate

deal = {
    "formatVersion": "0.1.0",
    "property": {
        "name": "Tiny",
        "propertyType": "industrial",
        "address": {"street1": "1 Main St", "city": "Anytown", "state": "CA", "postalCode": "90001"},
        "physical": {"buildingSF": 10000},
    },
    "rentRoll": {"asOfDate": "2026-01-01", "leases": []},
}
assert validate(deal) == []          # needs: pip install "ore-format[validate]"
print(compute_all(deal)["occupancy"])
# {'buildingSF': 10000, 'occupiedSF': 0, 'vacantSF': 0, 'occupancyPercent': 0.0}
```

## Command line

`python -m ore_format` and the `ore-py` script do the same thing.

```bash
ore-py lint examples/*.ore                    # cross-field rules
ore-py validate examples/*.ore                # JSON Schema (needs the validate extra)
ore-py check examples/single-tenant-nnn.ore   # validate, then lint
ore-py compute examples/single-tenant-nnn.ore # every output, as the reference engine's JSON text
ore-py frames examples/single-tenant-nnn.ore --annual    # CSV; --monthly for the monthly model
```

Exit status: 0 when clean, 1 when any error-severity issue is reported (warnings
alone are 0), 2 when a file or option cannot be used (unreadable file, invalid
JSON, a missing optional package, bad usage). Those problems print one line to
stderr, never a traceback.

## API

| Name | Signature | Returns |
|---|---|---|
| `load` | `(source: str \| bytes \| PathLike) -> Deal` | the deal dict, from a `.ore` / `.ore.json` path (UTF-8) or from JSON text; raises `OreInputError` if unreadable, invalid or not an object |
| `validate` | `(deal) -> list[Issue]` | JSON Schema problems, code `schema`, severity `error`; empty means schema-valid. Needs the `validate` extra |
| `lint` | `(deal) -> list[Issue]` | cross-field problems, in file order, same rule ids as the reference |
| `check` | `(deal) -> list[Issue]` | `validate` then `lint`; without `jsonschema`, lint only plus a `schema_skipped` warning |
| `compute_all` | `(deal) -> Output` | every output for one deal |
| `compute_portfolio` | `(entries: Sequence[PortfolioEntry]) -> Output` | roll-up of several deals; each entry is `{"label": str, "deal": dict}` |
| `build_model` | `(deal, horizon: int, warnings=None) -> dict[str, list[float]]` | the unrounded monthly model, `horizon` months |
| `to_json` | `(value, indent=2) -> str` | the text of `JSON.stringify(value, null, 2)` |
| `OreInputError` | `ValueError` subclass | has `.path`, a JSON-Pointer-style location (`rentRoll.leases[0].leaseId`) |
| `ENGINE_VERSION`, `__version__` | `str` | the reference engine's version (the `engineVersion` in every output), and this package's release |

Types live in `ore_format.types` and the package ships `py.typed`. `Issue`
(`severity`, `code`, `message`, `path`), `Warning` (`code`, `message`) and
`PortfolioEntry` are `TypedDict`s for type checkers; at runtime every result is
a plain `dict` or `list`. `path` in an issue is a JSON Pointer such as
`/rentRoll/leases/0/leasedSF`, or `/` for the file as a whole.

`ENGINE_VERSION` follows the reference engine's behaviour; `__version__`
follows this package's releases. They start equal and are free to move apart.

## What `compute_all` returns

Keys of the result, in order (the shapes are the reference engine's
`computeAll()`; `spec/` has the field definitions):

| Key | Contents |
|---|---|
| `engineVersion` | the engine version that produced it |
| `property` | name, city and state, market, submarket, building SF, year built, clear height |
| `occupancy` | building, occupied and vacant SF; occupancy percent |
| `leaseMetrics` | WALT by rent and by SF (years); share of rent and SF rolling in the next 12 months |
| `rent` | in-place annual base rent, in-place and market rent per SF per month, in-place versus market percent |
| `expenses` | above-the-line operating expenses excluding the management fee, below-the-line, management fee percent of EGR |
| `noi` | `year1NOI`, `stabilizedAtMarketNOI` |
| `noiBridgeYear1` | the year-1 row of the annual table, from scheduled rent down to cash flow |
| `cashFlows.annual` | one row per analysis year (see the pandas section for the columns) |
| `directCap`, `dcf`, `debt` | the valuation methods and the loan; `null` when the file does not ask for them |
| `returns` | `unlevered`, `levered`, `yieldOnCost` |
| `sensitivity` | `discountRatesPercent`, `exitCapRatesPercent` (`null` when the terminal value uses no exit cap), `values` (rows are discount rates) |
| `concluded` | `value` and `source` of the concluded value |
| `warnings` | `[{"code", "message"}]`: methodology notes, for example conventions the engine does not model for the property type |

Units follow the key names. `...Percent` is a percentage number (6.5 means 6.5
percent). `...SF` is square feet. `...PerSF` and `perSF` are dollars per square
foot. Money in the annual table is whole dollars per analysis year, with
deductions (`freeRent`, `creditLoss`, `operatingExpenses`, ...) negative.

## pandas

Needs the `pandas` extra. Column names are the engine's output keys (camelCase),
so a frame lines up with the JSON.

```python
from ore_format import load
from ore_format.frames import annual_frame, monthly_frame, rent_roll_frame, sensitivity_frame

deal = load("examples/value-add-rollover.ore")

annual = annual_frame(deal)               # index: year; int64 dollars, float64 ...Percent columns
print(annual[["noi", "cashFlow"]])

monthly = monthly_frame(deal)             # index: month (1...); float64 dollars, unrounded
year1 = monthly.loc[1:12, "noi"].sum()    # about annual.loc[1, "noi"], before rounding

print(rent_roll_frame(deal)[["tenant", "leasedSF", "currentRent"]])   # one row per lease, from the file
print(sensitivity_frame(deal))            # rows: discountRatePercent; columns: exitCapRatePercent
```

Frames and units:

| Function | Index | Columns and dtypes |
|---|---|---|
| `annual_frame(deal)` | `year` | `months`, the money columns of `cashFlows.annual` as `int64` dollars per year, `yieldOnCostPercent` and `marketYieldOnCostPercent` as `float64` |
| `monthly_frame(deal, horizon=None)` | `month` | the same money names as float64 dollars per month, plus `potentialBaseRent` (rent if fully leased) and `occupiedSF`; same signs as the annual frame, so twelve months sum to the year before rounding; default horizon is the hold plus 36 months, at least 48 |
| `rent_roll_frame(deal)` | `leaseId` | `tenant`, `suite`, `leasedSF` (float64), `commencementDate`, `expirationDate` (ISO strings), `rentUnit`, `currentRent` (the rent step in force on `asOfDate`, in `rentUnit`) |
| `sensitivity_frame(deal)` | `discountRatePercent` | one column per `exitCapRatePercent` (a single `indicatedValue` column when the terminal value uses no exit cap, where `sensitivity.exitCapRatesPercent` is `null`); `int64` indicated values; raises `OreInputError` if the file has no DCF |

## Conformance and development

From a clone, with the repository's npm dev dependencies installed (the
differential check imports the built TypeScript engine, so it needs `npm ci`
first, and `npm run build` after any engine change):

```bash
pip install -e "./python[all]"
python -m unittest discover -s python/tests               # goldens, lint fixtures, API, CLI, frames
npm ci && npm run build
npm run parity                                            # both engines: every .ore file, then 600 seeded variations
```

`npm run parity` compares the two engines strictly (identical output text and
lint results, no tolerance), first on every schema-valid `.ore` file under
`examples/`, `excel/fixtures/` and `engine/golden/` and on two portfolios, then
on the seeded variations. `compute_all` expects schema-valid input; invalid
input raises `OreInputError` and is outside the parity run, which skips files
the schema rejects. Known port gaps go in `python/tests/known_differences.json`
(empty today); they are counted apart from matches.

Without pandas or jsonschema installed, their tests are skipped, not failed.
`spec/schema/*.json` is copied into `python/src/ore_format/schema/` so the
package works when installed; `test_schema_sync.py` fails if the copies drift,
so after changing a schema file, copy it over (LF line endings).

The TypeScript engine is the reference. Proposed, not yet settled: an engine
change also updates `engine.py` in the same pull request (see
`docs/design/python-port.md`, "For the maintainer").

## Supported versions

Python 3.10 to 3.14, tested in CI on 3.10 and the latest 3.x. pandas 2 or later
for `ore_format.frames`; `jsonschema` 4.18 or later for `validate()`. Apache 2.0.
