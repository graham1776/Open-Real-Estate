# Format versioning policy

Status: proposed for review by the maintainer. Nothing here changes the schema or the engine.

## How a file declares its version

Every `.ore` file carries a required top-level `formatVersion`. The schema
(`spec/schema/ore.schema.json`) constrains it with this pattern:

```
^0\.1\.\d+$
```

So today the schema accepts exactly the 0.1.x line, and the lint rule `version`
reports any other value as an error. The pattern is deliberately narrow: a
schema validates one minor line, and a new line ships with a new pattern.

`ENGINE_VERSION` (engine) and the CLI package version are tool versions, not
format versions. A tool states which format line it supports (the CLI keeps it in
`SUPPORTED_FORMAT`); the numbers are independent.

## What counts as which kind of change (0.x semver)

Before 1.0, the minor number plays the role of "major".

| Change | Version bump | Examples |
|---|---|---|
| Documentation, clarified descriptions, new examples, new lint rules that only warn | none | wording fixes |
| Patch (0.1.x to 0.1.y) | patch | new optional field with a default that leaves every existing output unchanged; a stricter description that matches existing behavior. Older tools reject a patch-line file that uses the new optional field, because the schema sets `additionalProperties: false`; the field is safe for new tools only |
| Minor (0.1 to 0.2) | minor | a rename or removal of a field; a changed meaning or unit; a new required field; a tightened enum or pattern that rejects previously valid files; a deliberate methodology change that alters engine output for an unchanged file (a plain bug fix that corrects a wrong number is not a format change) |
| Major (1.0, 2.0) | major | the same kinds of breaks after 1.0 |

Rules of thumb: if an old file still validates and computes the same numbers,
it is a patch. If an old file fails validation, or validates but computes
different numbers, it is a minor (pre-1.0) or major (post-1.0) change and ships
with a migration step.

## Deprecation window

A renamed field first ships as a deprecated alias: both spellings validate, the
engine reads the new one, and a lint warning names the replacement. The alias
is removed at the next minor line at the earliest, and never before the
migration step that rewrites it exists. The maintainer sets the exact window
(for example "removed at 1.0"); this document records whatever is decided.

## How engines treat files of other versions

- Same line (0.1.x): accept. Unknown patch numbers are fine.
- Older line: do not guess. Validate against that line's schema if available,
  otherwise report that the file needs `ore migrate`.
- Newer line than the tool supports: do not compute. Report "file is newer than
  this tool" and the version needed. Never silently ignore unknown fields in a
  newer line and compute anyway.
- Extension fields under `x-` never affect computation, in any version.

## What a migration step is

A migration step upgrades a file by exactly one minor line (for example 0.1 to
0.2). It is a pure function: it takes a parsed deal and returns a new deal plus
a list of declared changes. It never mutates its input, never reads anything
else, and never drops data it does not declare. Steps are chained to cross
several lines. Each step ships with a golden pair (input file, expected output
file) as a test. See [design/migration.md](design/migration.md).

## Copies that move with a version line

A change of format line is not only the schema pattern. These copies of the same
pattern must change in the same pull request: the standalone validator
(`validator/ore-validate-standalone.mjs`, generated), the generated `llms.txt`
and `reference.html`, the built engine in `engine/dist`, the example files, and
the `SUPPORTED_FORMAT` constant in `validator/migrate.mjs`.
