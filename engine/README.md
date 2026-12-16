# ORE Reference Engine

TypeScript reference implementation of the ORE calculation methodology. Pure
functions, zero runtime dependencies; compiles to ESM that runs identically in
Node and the browser (the demo imports `dist/` directly).

```bash
npm run build    # tsc -p engine  ->  engine/dist/
npm test         # build + schema validation + golden reproduction + lint fixtures
```

## What it computes

- Monthly cash model: contractual rent steps and escalations (fixed %, fixed
  amount, CPI with collar), free rent (including reimbursement abatement),
  NNN/NN pro-rata recoveries, **MG base-year / expense-stop recoveries**
  (base year estimated by deflating current expenses when actuals are absent —
  disclosed via warning), per-lease expense exclusions
- Rollover: true two-branch renewal/new-tenant blending (memoized), with
  branch-correct downtime, free rent, and split TI/LC; vacant-suite lease-up
- General vacancy de-duplicated against explicit modeled downtime; credit loss
- Valuation: direct capitalization (five NOI bases, near-term deductions at
  face or PV, mark-to-market, lump-sum adjustments) and DCF (four terminal
  value methods, mid/end period, monthly/annual timing, unfunded free-rent
  obligations deducted at exit)
- Debt: amortization schedule with IO period, DSCR, levered cash flows
- Returns: unlevered/levered IRR, NPV vs price, equity multiples
- Yield on cost, every year of the annual table (needs `purchasePrice`):
  `yieldOnCostPercent` = that year's NOI ÷ total cost to date, and
  `marketYieldOnCostPercent` = NOI with all space at market (the
  `stabilized_at_market` calculation at the year's first month) ÷ the same
  cost. Cost to date = price × (1 + acquisition costs %) + TI + LC through the
  end of the year; recurring below-the-line reserves are excluded. A partial
  final year has no actual figure (null). `returns.yieldOnCost` repeats the
  year-1 pair as `year1Percent` / `year1MarketPercent`
- Annual cash flow table, year-1 NOI bridge, 5×5 sensitivity grid
  (discount rate × exit cap)
- **Warnings as a first-class output**: every estimate or simplification
  applied to the file at hand is named

## Conformance

Golden outputs for every example are locked in `golden/`:

```bash
npm run golden          # check examples against goldens
npm run golden:update   # consciously re-lock after a methodology change
```

A conforming third-party implementation reproduces the golden outputs exactly.
Cross-field validation (`lint()`) is locked the same way: each file in
`golden/invalid/` is paired with a `.lint.json` listing the rule id, severity,
and JSON Pointer `lint()` must produce. See [`spec/validation.md`](../spec/validation.md).
The [ORE Workbook](../excel/) is one: native Excel formulas, held to these outputs
by `npm run excel:test`.
Methodology changes must re-lock goldens with justification in the commit.

### Warning pairs

A warning is a contract: it fires if and only if the engine did what it says.
`golden/warnings/` builds, for every engine warning code, a pair of files from a
shipped example (one where the warning fires, one with the triggering field changed)
and asserts that the warning appears in the first and not the second, and that the
outputs the warning text speaks about move, stay equal to the plainly stated
equivalent, or are not claimed about, as the case declares. A default that the text
names (for example 0% CPI) is checked against a file that states it explicitly.

```bash
npm run warning-pairs           # part of npm test
node engine/golden/warnings/run-warning-pairs.mjs --table
```

The runner scans `engine/src/index.ts` for every `.add(` call on a Warnings-typed
receiver (any receiver name, including aliases of one). Each call must pass a plain string
literal code (single, double or backtick quotes; letters, digits, underscore) or be an
explicit entry in the runner's `DYNAMIC_SITES` list; any other form fails the run. A new
literal code fails the run until it has a case in `golden/warnings/cases.mjs` (or an entry
in `UNPAIRED` with the reason). The scanner is self-tested on every run. A known untruthful
warning is listed under `allow` with the reason and the specific checks it excuses (`checks`
is required); the run fails when an allowed failure starts passing, so the entry cannot go
stale.

Planned package: `@ore-format/engine`. Layout: `src/` TypeScript sources,
`dist/` committed build output (so the zero-build demo and static hosting
work), `golden/` locked outputs + harness.
