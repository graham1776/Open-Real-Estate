import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { readSuites } from "./run-tests.mjs";

// The suites `npm test` ran on main (00e40d997, after the #139 merge train) when the
// list file was introduced, in order. The multi-file `node --test a b c d` call is
// one line per file here.
// Later suites may be added around them; none may be dropped or reordered.
const MAIN_SUITES = [
  "npm run build",
  "npm run validate",
  "npm run golden",
  "npm run golden:fee-basis",
  "npm run lint:fixtures",
  "node --test validator/init.test.mjs",
  "node --test engine/golden/debt.test.mjs",
  "node --test engine/golden/lint-coverage.test.mjs",
  "node --test conformance/runner.test.mjs",
  "npm run test:standalone",
  "npm run invariants",
  "npm run warning-pairs",
  "npm run oracle",
  "npm run golden:coverage",
  "npm run golden:dates",
  "npm run conformance",
];

test("the suite list still contains every suite main runs, in order", () => {
  const suites = readSuites();
  let from = 0;
  for (const want of MAIN_SUITES) {
    const at = suites.indexOf(want, from);
    assert.notEqual(at, -1, `missing or out of order in tools/test-suites.txt: ${want}`);
    from = at + 1;
  }
});

test("the list has no duplicate commands", () => {
  const suites = readSuites();
  assert.equal(new Set(suites).size, suites.length);
});

test("npm test is one call to the runner and the list file merges as a union", () => {
  const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  assert.equal(pkg.scripts.test, "node tools/run-tests.mjs");
  const attrs = readFileSync(new URL("../.gitattributes", import.meta.url), "utf8");
  assert.match(attrs, /^tools\/test-suites\.txt\s+merge=union\s*$/m);
});

test("every `npm run <script>` line names a script that exists in package.json", () => {
  const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  for (const cmd of readSuites()) {
    const m = /^npm run (\S+)/.exec(cmd);
    if (m) assert.ok(pkg.scripts[m[1]], `tools/test-suites.txt runs a missing npm script: ${m[1]}`);
  }
});

test("the mutation run stays out of the default test list", () => {
  assert.ok(!readSuites().some((c) => /mutation/.test(c)));
});

test("the runner runs commands in order and stops at the first failure with its exit code", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "ore-runner-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const list = join(dir, "list.txt");
  writeFileSync(list, [
    "# comment",
    "",
    'node -e "console.log(\'RAN-FIRST\')"',
    'node -e "process.exit(3)"',
    'node -e "console.log(\'RAN-THIRD\')"',
  ].join("\n"));
  const runner = fileURLToPath(new URL("./run-tests.mjs", import.meta.url));
  const r = spawnSync(process.execPath, [runner, "--file", list], { encoding: "utf8" });
  assert.equal(r.status, 3);
  assert.match(r.stdout, /RAN-FIRST/);
  assert.doesNotMatch(r.stdout, /RAN-THIRD/);
  assert.match(r.stderr, /FAILED/);
});

test("the runner exits 2 on a missing --file value and on a list with no commands", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "ore-runner-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const runner = fileURLToPath(new URL("./run-tests.mjs", import.meta.url));
  const run = (...args) => spawnSync(process.execPath, [runner, ...args], { encoding: "utf8" });
  assert.equal(run("--file").status, 2);
  const empty = join(dir, "empty.txt");
  writeFileSync(empty, "# only a comment\n\n");
  const r = run("--file", empty);
  assert.equal(r.status, 2);
  assert.doesNotMatch(r.stdout, /passed/);
});
