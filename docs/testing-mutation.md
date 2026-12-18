# Mutation testing the golden suite

The golden files lock the engine's answers for the example deals. That tells us
the engine still gives the same numbers on those deals. It does not tell us
how much of the engine those deals actually exercise. A line of engine code
that no example reaches can be broken and every test will still pass.

The mutation harness measures that gap. It breaks the engine on purpose, one
small change at a time, and checks whether the golden checks notice.

## What it does

1. Copies `engine/`, `examples/` and the schema to a temporary folder outside
   the repo. Your checkout is never touched.
2. Compiles the untouched copy and runs the checks. If they fail, the harness
   stops: there is nothing meaningful to compare against.
3. For each mutation in `tools/mutation/mutations.json`, swaps one piece of
   text in the temporary copy of `engine/src/index.ts` (for example `<=`
   becomes `<`, a `/ 100` becomes `/ 10`, a `Math.floor` becomes `Math.ceil`),
   recompiles, and runs the golden checks:
   `npm run golden`, `npm run golden:fee-basis` and `npm run lint:fixtures`.
4. Records the result.

| Result | Meaning |
|---|---|
| KILLED | At least one check failed. The suite noticed the bug. |
| SURVIVED | Every check still passed. The suite cannot see this bug. |
| TIMEOUT | A check or the compile timed out, or could not be started, so there is no verdict. Not counted as killed, left out of the score, listed separately in the report. Re-run it. |
| INVALID | The text to change was not found exactly once, the replacement did nothing, or the changed source did not compile. Fix the mutation. |

Mutations run one after another (they are CPU bound), each takes about a second,
and the whole list runs in about a minute.

## How to run it

```
npm run mutation                              # every mutation, summary on screen
npm run mutation -- --only cap-skip,round0-floor   # chosen ids
npm run mutation -- --limit 5                 # the first five
npm run mutation -- --report reports/mutation-harness.md   # also write the report
npm run mutation -- --check                   # only verify each find is unique, non-empty and differs from replace
npm run mutation -- --strict                  # exit 1 if anything survived or is invalid
```

`--check` does not compile or run anything: it only confirms each `find` text
occurs exactly once, is not empty, and differs from `replace`. A mutation can
pass `--check` and still be INVALID at run time if the changed source does not
compile. The harness only runs those three checks; `npm test` also runs other
tests, so a survivor here may still be caught elsewhere.

It needs `npm ci` to have been run once. It is not part of `npm test`: a
survivor is information, not a failure, so by default the exit code is 0.

## How to read the result

The report in `reports/mutation-harness.md` lists the score (killed divided by
killed plus survived; INVALID and TIMEOUT are excluded) and every survivor with its location in `engine/src/index.ts`,
what was changed, and which kind of golden or fixture would catch it.

A survivor means one of two things:

- **A real gap.** Some behaviour is never exercised by the three checks the
  harness runs (golden, fee-basis and lint fixtures), for instance a feature no example file uses. The fix is a new golden or fixture
  that uses it. This is the useful outcome: it tells maintainers which test to
  add.
- **An equivalent mutation.** The change does not alter any output (for
  example a boundary where both sides give the same number). Nothing to fix;
  the report's `gap` text says "probably equivalent".

Do not chase a 100 percent score. The score is a guide to where the suite is
thin, not a target.

## Adding a mutation

Add an entry to `tools/mutation/mutations.json`:

```json
{
  "id": "short-unique-id",
  "file": "engine/src/index.ts",
  "find": "text that occurs exactly once in the file",
  "replace": "the buggy replacement",
  "note": "one line saying what the bug is",
  "gap": "optional: what test would catch it, filled in after a survivor"
}
```

Rules: `find` must occur exactly once (the harness reports `INVALID`
otherwise), may span lines (write line breaks as `\n`), and the file is always
`engine/src/index.ts`. Run `npm run mutation -- --check` to confirm. Prefer
small, realistic mistakes: an off-by-one, a wrong divisor, a dropped guard, an
inverted comparison.

When the engine source changes, a mutation whose `find` text moved will show
as `INVALID`; update its `find` text.

If you interrupt a run, delete the leftover temp folder (`ore-mutation-*` under your system temp directory). Remove its `node_modules` link with `rmdir` first, so the shared install is never touched.
