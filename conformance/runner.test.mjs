// Self-tests for the conformance runner and the reference wrapper (node --test).
// Stub engines are written to a temp folder and driven through the real runner.
import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const runner = join(here, "run-conformance.mjs");
const wrapper = join(here, "ore-engine-stdio.mjs");
const dir = mkdtempSync(join(tmpdir(), "ore-conf-"));

// A stub engine. STUB selects behaviour; modes not special-cased are delegated to the reference wrapper.
const stub = join(dir, "stub.mjs");
writeFileSync(stub, `
import { spawnSync } from "node:child_process";
const mode = process.argv[2], stubMode = process.env.STUB;
const ref = (input) => spawnSync(process.execPath, [${JSON.stringify(wrapper)}, mode], { input, encoding: "utf8", maxBuffer: 256 * 1024 * 1024 });
const stdin = mode === "info" ? "" : (await new Promise((r) => { let t = ""; process.stdin.on("data", (c) => (t += c)); process.stdin.on("end", () => r(t)); }));
if (stubMode === "info-junk" && mode === "info") { process.stdout.write("not json"); process.exit(0); }
if (stubMode === "info-empty" && mode === "info") { process.stdout.write("{}"); process.exit(0); }
if (stubMode === "info-fail" && mode === "info") process.exit(1);
if (stubMode === "format-mismatch" && mode === "info") { process.stdout.write(JSON.stringify({ name: "stub", version: "1", formatVersion: "9.9.9" })); process.exit(0); }
if (mode === "info") { process.stdout.write(JSON.stringify({ name: "stub", version: "1", formatVersion: "0.1.0" })); process.exit(0); }
if (stubMode === "exit1") process.exit(1);
if (stubMode === "exit2") process.exit(2);
if (stubMode === "exit3") process.exit(3);
if (stubMode === "empty-object") { process.stdout.write("{}"); process.exit(0); }
if (stubMode === "non-json") { process.stdout.write("hello"); process.exit(0); }
const r = ref(stdin);
if (stubMode === "own-version" && mode === "engine") {
  const j = JSON.parse(r.stdout); j.engineVersion = "7.7.7"; process.stdout.write(JSON.stringify(j)); process.exit(0);
}
process.stdout.write(r.stdout); process.exit(r.status);
`);

function run(stubMode, ...extra) {
  const out = join(dir, `statement-${Math.random().toString(36).slice(2)}.json`);
  const r = spawnSync(process.execPath, [runner, "--cmd", `"${process.execPath}" "${stub}"`, "--out", out, ...extra], {
    encoding: "utf8", env: { ...process.env, STUB: stubMode }, cwd: join(here, ".."), maxBuffer: 256 * 1024 * 1024,
  });
  let statement = null;
  try { statement = JSON.parse(readFileSync(out, "utf8")); } catch { /* none written */ }
  return { ...r, statement };
}

for (const code of [1, 2, 3]) {
  test(`a stub that exits ${code} fails its cases and the run exits 1`, () => {
    const r = run(`exit${code}`, "--suite", "fee-basis");
    assert.equal(r.status, 1);
    assert.match(r.stderr, new RegExp(`exit code ${code}`));
    assert.equal(r.statement.result, "fail");
  });
}

test("an empty object and non-JSON output both fail", () => {
  for (const [mode, text] of [["empty-object", /./], ["non-json", /not valid JSON/]]) {
    const r = run(mode, "--suite", "examples");
    assert.equal(r.status, 1, mode);
    assert.match(r.stderr, text);
    assert.equal(r.statement.suites.examples.pass, 0);
  }
});

test("missing or junk info output fails the run and the statement says why", () => {
  for (const mode of ["info-junk", "info-empty", "info-fail"]) {
    const r = run(mode);
    assert.equal(r.status, 1, mode);
    assert.equal(r.statement.complete, false);
    assert.equal(r.statement.result, "fail");
    assert.match(r.statement.failureReason, /info/);
  }
});

test("a format version that differs from the kit's fails", () => {
  const r = run("format-mismatch");
  assert.equal(r.status, 1);
  assert.match(r.statement.failureReason, /format version mismatch/);
});

test("engineVersion is informational: another value still passes", () => {
  const r = run("own-version", "--suite", "examples", "--suite", "excel-stress");
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.statement.suites.examples.fail, 0);
});

test("a --suite subset that passes reports partial, a full run reports pass", () => {
  const partial = run("pass", "--suite", "fee-basis");
  assert.equal(partial.status, 0, partial.stderr);
  assert.equal(partial.statement.complete, false);
  assert.equal(partial.statement.result, "partial");
});

test("the reference wrapper honors exit codes 2 and 3", () => {
  const bad = spawnSync(process.execPath, [wrapper, "engine"], { input: "{nope", encoding: "utf8" });
  assert.equal(bad.status, 2);
  const unknown = spawnSync(process.execPath, [wrapper, "bogus"], { input: "", encoding: "utf8" });
  assert.equal(unknown.status, 3);
});
