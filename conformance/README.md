# ORE Conformance Kit

A set of test cases and a runner that let anyone check whether a tool reads ORE
files and produces the same answers as the reference engine. The tool can be
written in any language. It only has to be an executable that follows a small
stdin/stdout contract.

The kit does not copy the repository's existing test data. The manifest points at
the example files, locked golden outputs, invalid-file fixtures and workbook stress
fixtures where they already live, and adds the few files that did not exist as
separate cases (the fee-basis cases and the stress-fixture outputs).

The kit works only inside a full checkout of this repository. The manifest points at
`../examples`, `../engine` and `../excel`, and the runner stops with a clear message if
those files are missing. Start the runner from the repository root: `--cmd` is run in
the directory you start the runner from, so a relative path in it is resolved there.

## Try it

```bash
npm run build
npm run conformance
```

That runs the TypeScript reference engine through the kit, through the
`conformance/ore-engine-stdio.mjs` wrapper. To test your own tool:

```bash
node conformance/run-conformance.mjs --cmd "python my_ore_engine.py"
node conformance/run-conformance.mjs --cmd "node my-engine.mjs" --out my-statement.json
node conformance/run-conformance.mjs --list
node conformance/run-conformance.mjs --cmd "..." --suite lint-invalid --suite examples
```

The runner appends one mode word to your command (`engine`, `lint`, `portfolio`
or `info`), so `--cmd "python my_ore_engine.py"` runs `python my_ore_engine.py engine`.
It prints a pass or fail line for every case, a summary per suite, and a
conformance statement (see below). The exit code is 0 only if every selected case
passes. It is 1 if any case fails or the engine identity is missing or wrong, and 2
for a usage error or an incomplete checkout. With `--suite` the statement's result is
`partial`, not `pass`, even when every selected case passes (exit code still 0).
If a case times out (`--timeout`, default 60000 ms) only the shell that started your
command is killed; a process it started may keep running.

## What is tested

| Suite | Cases | What it checks |
|---|---|---|
| `examples` | 8 | Every published example. The full engine output must equal the locked golden output. |
| `portfolio` | 1 | All examples combined, in filename order, must equal the locked portfolio output. |
| `lint-invalid` | 14 | Each invalid file must produce exactly the listed lint issues (rule code, severity, JSON Pointer path, in order) and the listed `schemaValid` answer. Message wording is not compared. |
| `lint-examples-clean` | 8 | Every published example must lint with no error-severity issue. |
| `fee-basis` | 13 | Percent fees are charged on the base they name. Expected figures come from an independent calculation, not from the engine. Each figure may differ by at most 1 dollar (whole-dollar outputs). |
| `excel-stress` | 8 | Synthetic stress files built to reach every branch the Excel workbook mirrors. The expected output is the reference engine's own output, locked. It is a regression lock, not an independent derivation. |

The counts above are the current ones; `--list` prints the live numbers.

## Runner contract

Your executable is started once per case with one argument, the mode.

| Mode | stdin | stdout |
|---|---|---|
| `info` | nothing | `{"name": "...", "version": "...", "formatVersion": "0.1.0"}`. All three must be non-empty strings, and `formatVersion` must equal the kit's `oreFormatVersion`, or the run fails (exit 1) before any case. |
| `engine` | one `.ore` file | the full engine output as one JSON document |
| `portfolio` | JSON array of `{"label": "...", "deal": { ...an .ore file... }}` | the full portfolio output as one JSON document |
| `lint` | one `.ore` file | `{"schemaValid": true or false, "issues": [{"code", "severity", "path", "message"}, ...]}` |

Rules:

- Write only the JSON result to stdout. Write diagnostics to stderr.
- Exit 0 when you produced a result. A file with lint issues is still exit 0; the issues are the result.
- Exit 2 if stdin is not valid JSON. Exit 3 for a mode you do not support. Exit 1 for any other failure.
- `schemaValid` is whether the file passes the published JSON Schema in `spec/schema/`. `issues` follows `spec/validation.md`; `path` is a JSON Pointer or `null`.
- A tool may support only some modes. The runner reports every case in an unsupported mode as a failure in that suite, so a partial claim is visible: `lint` only, or `engine` only. A tool that does not implement a mode should exit 3.

The file `conformance/ore-engine-stdio.mjs` is the reference implementation of this
contract and is about 60 lines long.

## Comparison rule

### Today (normative)

Conformance is exact. The runner parses your JSON, writes it back out with 2-space
indentation and the key order you gave, and compares that text with the same
treatment of the expected file. Every number must match to the last printed digit.
The `fee-basis` assertions are the exception: they name a tolerance of 1 dollar per
figure, in the manifest (an assertion without a numeric `tolerance` fails).

One field is excluded: `engineVersion` in the engine and portfolio outputs. It is
informational, so an engine may report its own version there, and the reference
engine's version can change without changing any locked output. The runner removes
that key, at any depth, from both sides before comparing (and before hashing).

This is what the repository's own golden check does. It is strict because the
reference engine rounds in a specific way (JavaScript's `Math.round` on a scaled
number), and a second implementation has to reproduce that.

### Proposal for third-party engines (NOT normative)

This section is a proposal for the maintainers to accept, change or reject. It is
not in force, and no tool is held to it.

The exact rule can fail a correct engine for reasons that are not methodology:
another language's rounding of a value that ends in exactly half a cent, a different
order of summation, or a different method of solving for IRR that lands on the
other side of the last printed digit. A relaxed rule could compare numbers by
absolute difference, with dollars checked more tightly than rates. It could also
accept any key order, since JSON objects are unordered.

No numeric tolerance is proposed here. Choosing one needs a look at how far a
second implementation really drifts on these cases (the Excel workbook and any port
are the evidence), and that has not been done. Until a number is chosen and written
into `spec/`, the exact rule above is the only rule.

## Hashes

Each manifest entry carries a SHA-256 of its input and, for most suites, its
expected output (the `fee-basis` and `lint-examples-clean` entries hash their input
only). The hash is taken over the canonical text of the JSON file: parsed, with
`engineVersion` removed, and re-written with no whitespace, keys in file order. This makes the hash
independent of line endings and indentation. The runner recomputes the hash before
running a case and fails the case if the file no longer matches. That catches a
re-locked golden or edited fixture whose manifest was not rebuilt.

The manifest itself is hashed the same way. That hash appears in every conformance
statement, so a statement says exactly which version of the cases it was run against.

## Conformance statement

The runner ends by printing, and with `--out` saving, a small JSON document:

```json
{
  "statementVersion": 1,
  "kit": { "name": "ore-conformance", "manifestVersion": 1, "manifestSha256": "..." },
  "engine": { "name": "...", "version": "...", "oreFormatVersion": "0.1.0" },
  "kitOreFormatVersion": "0.1.0",
  "comparison": "exact",
  "complete": true,
  "suites": { "examples": { "pass": 8, "fail": 0, "total": 8 }, "...": {} },
  "result": "pass"
}
```

`result` is `pass` (every suite ran and passed), `partial` (you selected only some
suites with `--suite` and all of them passed) or `fail`. `complete` is false for a
`--suite` run. If the engine's `info` answer is missing, malformed or reports another
format version, `engine` is null, `complete` is false, `result` is `fail` and
`failureReason` says why. A statement
is a claim a tool makes about itself; anyone can re-run the kit and compare. The
kit says nothing about who may use the word "conformant". That is a governance
decision for the maintainers (see `GOVERNANCE.md`), and until it is made, publish
the statement itself rather than a badge.

## Adding or changing cases

- New example or re-locked golden: update the example and its golden as usual, then
  run `node conformance/tools/build-manifest.mjs` and commit the changed manifest.
- New invalid-file fixture: add the `.ore` and `.lint.json` pair under
  `engine/golden/invalid/`, then rebuild the manifest.
- New workbook stress fixture: add it under `excel/fixtures/`, then rebuild the manifest.
  The builder writes its locked output to `conformance/expected/excel-stress/`.
- `npm test` runs the kit against the reference engine, so a forgotten rebuild fails.
  It also runs `conformance/runner.test.mjs`, which drives the runner with stub
  engines to check the exit-code rules, empty and non-JSON output, a bad `info`
  answer, `engineVersion` handling and the `partial` result.

## What the kit does not cover

- Warnings in the engine output are part of the compared JSON for the `examples`,
  `portfolio` and `excel-stress` suites, but their wording is not specified
  separately and there is no warning registry yet.
- The `x-` extension-key check (outputs must not move when extension keys are added)
  is a repository test only.
- The free-month fee cases in the repository's fee-basis test inspect the monthly
  model, which is not part of the output contract, so they are not in this kit.
- No property-based or randomized cases. Every case is a fixed file.
