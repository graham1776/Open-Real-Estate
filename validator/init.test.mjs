import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const cli = fileURLToPath(new URL("./cli.mjs", import.meta.url));

test("ore init creates a valid, computable deal and protects the output path", (t) => {
  const cwd = mkdtempSync(join(tmpdir(), "ore-init-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));

  const run = (...args) => spawnSync(process.execPath, [cli, ...args], { cwd, encoding: "utf8" });
  const name = "starter deal.ore";
  const path = join(cwd, name);

  const created = run("init", name);
  assert.equal(created.status, 0, created.stderr);
  const original = readFileSync(path, "utf8");
  assert.match(JSON.parse(original).provenance.notes, /placeholder/i);

  const validated = run("validate", name);
  assert.equal(validated.status, 0, validated.stderr);
  const computed = run("compute", name);
  assert.equal(computed.status, 0, computed.stderr);
  assert.ok(Number.isFinite(JSON.parse(computed.stdout).noi.year1NOI));

  const repeated = run("init", name);
  assert.equal(repeated.status, 2);
  assert.match(repeated.stderr, /already exists/i);
  assert.equal(readFileSync(path, "utf8"), original);

  const alternate = run("init", "starter.ore.json");
  assert.equal(alternate.status, 0, alternate.stderr);

  for (const args of [[], ["starter.json"], ["--force", name], [name, "another.ore"]]) {
    assert.equal(run("init", ...args).status, 2);
  }
});
