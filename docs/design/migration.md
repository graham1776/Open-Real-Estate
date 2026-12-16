# Design: `ore migrate`

Status: skeleton shipped (`validator/migrate.mjs`), with no real steps yet.
Policy: [../versioning-policy.md](../versioning-policy.md).

## Goal

A file written for an older format line should be upgradable by one command,
with the result reviewable before it is saved, so files survive format changes
and users are never stranded.

## Command

```
ore migrate <file.ore> [--to X.Y] [--write out.ore]
```

- `--to` defaults to the format line the tool supports (`SUPPORTED_FORMAT` in
  `validator/migrate.mjs`, independent of the engine and CLI package versions).
- Without `--write` it is a dry run: it prints the declared changes and writes nothing.
- With `--write` it writes a new file and refuses to overwrite an existing one,
  including the input. The original is never modified.

Outcomes, each stated plainly:

| Outcome | Exit | Meaning |
|---|---|---|
| already current | 0 | file is on the target line; nothing to do |
| migrated | 0 | steps applied; changes listed |
| no path | 1 | no registered chain from the file's line to the target |
| newer than target | 1 | file is ahead of the target; downgrades are not supported |
| invalid | 2 | `formatVersion` missing or not `MAJOR.MINOR.PATCH`, unreadable file, bad usage |

## Steps

```
{ from: "0.1", to: "0.2", name, apply(deal) -> { deal, changes } }
changes: [{ op: "rename" | "remove" | "set", path, to? }]
```

- Steps are pure and one minor line each. The runner finds the step whose
  `from` matches the current line and repeats until the target.
- The runner works on a deep copy and sets `formatVersion` itself.
- Never silently drop data: the runner compares the leaf paths before and
  after each step. A path that disappeared must be covered by a declared
  `rename` or `remove`; otherwise the run aborts with an error naming the paths.
- Provenance: if the file has a `provenance` object, one line is appended to
  `provenance.notes` stating the old version, the new version and the steps used.
- Diff output: the declared changes are the diff, one per line. A fuller
  value-level diff belongs to a future `ore diff`.

The registry is currently empty. The tests prove the chaining mechanism with
fake steps defined inside the test file.

## Version pattern

The runner reads `formatVersion` against the general `MAJOR.MINOR.PATCH` form,
not the schema pattern (`^0\.1\.\d+$`), because a file from another line would
otherwise be rejected before it could be migrated. The upgraded file is then
checked against the target line's schema.

## Interaction with lint and validate

- `ore validate` and the lint rule `version` keep rejecting files outside the
  supported line. Their message should eventually point at `ore migrate`.
- Recommended flow: `ore migrate old.ore --write new.ore`, then
  `ore validate new.ore`. A later step could run validate automatically on the
  written file and fail the command if it does not pass.
- A relaxed pattern that warns on "newer than this tool" instead of failing is
  a schema change and is out of scope here.

## Registration in the CLI

`validator/cli.mjs` dispatches `init` and `migrate` before the shared
path-collecting parser, since neither takes a list of files. The logic lives in
`validator/migrate.mjs`, which has no dependencies and no engine imports.

## Open questions for the maintainer

- The deprecation window for renamed fields.
- Whether a migrated file should also get a refreshed `$schema` URL.
- Whether steps should be allowed to need user input (this design says no).
