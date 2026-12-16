import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { migrate, STEPS } from "./migrate.mjs";

const cli = fileURLToPath(new URL("./cli.mjs", import.meta.url));
const deal = (v, extra = {}) => ({ formatVersion: v, property: { name: "A" }, provenance: { notes: "n" }, ...extra });
const fake = {
  from: "0.1", to: "0.2", name: "rename-old",
  apply(d) {
    const out = structuredClone(d);
    out.property.title = out.property.name;
    delete out.property.name;
    return { deal: out, changes: [{ op: "rename", path: "/property/name", to: "/property/title" }] };
  },
};

test("registry ships with no real steps", () => assert.equal(STEPS.length, 0));

test("current, newer, invalid and no-path are reported plainly", () => {
  assert.equal(migrate(deal("0.1.0"), { current: "0.1.0", steps: [] }).status, "current");
  assert.equal(migrate(deal("0.3.0"), { current: "0.1.0", steps: [] }).status, "newer");
  assert.equal(migrate(deal("v1"), { current: "0.1.0", steps: [] }).status, "invalid");
  assert.equal(migrate({}, { current: "0.1.0", steps: [] }).status, "invalid");
  const r = migrate(deal("0.1.2"), { to: "0.2", current: "0.1.0", steps: [] });
  assert.equal(r.status, "no-path");
  assert.match(r.message, /0\.1 to 0\.2/);
});

test("a fake step chains, leaves the input untouched and records provenance", () => {
  const input = deal("0.1.3");
  const snapshot = JSON.stringify(input);
  const r = migrate(input, { to: "0.2", current: "0.1.0", steps: [fake] });
  assert.equal(r.status, "migrated");
  assert.equal(JSON.stringify(input), snapshot);
  assert.equal(r.deal.formatVersion, "0.2.0");
  assert.equal(r.deal.property.title, "A");
  assert.match(r.deal.provenance.notes, /^n\nMigrated from format 0\.1\.3 to 0\.2\.0/);
  assert.deepEqual(r.changes.map((c) => c.op), ["set", "rename"]);
});

test("two steps chain in order; a step that drops undeclared data throws", () => {
  const second = {
    from: "0.2", to: "0.3", name: "rename-owner",
    apply(d) {
      const out = structuredClone(d);
      out.property.owner = out.property.title;
      delete out.property.title;
      return { deal: out, changes: [{ op: "rename", path: "/property/title", to: "/property/owner" }] };
    },
  };
  const r = migrate(deal("0.1.0"), { to: "0.3", current: "0.1.0", steps: [fake, second] });
  assert.equal(r.deal.formatVersion, "0.3.0");
  assert.equal(r.deal.property.owner, "A");
  assert.equal("title" in r.deal.property, false);
  assert.equal("name" in r.deal.property, false);
  assert.deepEqual(r.changes.map((c) => `${c.op} ${c.path}`), ["set /formatVersion", "rename /property/name", "rename /property/title"]);
  assert.deepEqual(r.applied, ["rename-old", "rename-owner"]);
  assert.match(r.deal.provenance.notes, /\(rename-old, rename-owner\)/);
  const lossy = { from: "0.1", to: "0.2", name: "lossy", apply: (d) => ({ deal: { formatVersion: d.formatVersion }, changes: [] }) };
  assert.throws(() => migrate(deal("0.1.0"), { to: "0.2", current: "0.1.0", steps: [lossy] }), /dropped undeclared data/);
});

test("a rename whose target is absent, and a step with from === to, throw", () => {
  const liar = { from: "0.1", to: "0.2", name: "liar", apply: (d) => ({ deal: structuredClone(d), changes: [{ op: "rename", path: "/property/name", to: "/property/nowhere" }] }) };
  assert.throws(() => migrate(deal("0.1.0"), { to: "0.2", current: "0.1.0", steps: [liar] }), /dropped undeclared data/);
  const loop = { from: "0.1", to: "0.1", name: "loop", apply: (d) => ({ deal: d, changes: [] }) };
  assert.throws(() => migrate(deal("0.1.0"), { to: "0.2", current: "0.1.0", steps: [loop] }), /from === to/);
});

test("ore migrate CLI: current file, no path, usage, write protection", (t) => {
  const cwd = mkdtempSync(join(tmpdir(), "ore-migrate-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const run = (...a) => spawnSync(process.execPath, [cli, ...a], { cwd, encoding: "utf8" });
  writeFileSync(join(cwd, "d.ore"), JSON.stringify(deal("0.1.0")));
  const cur = run("migrate", "d.ore");
  assert.equal(cur.status, 0, cur.stderr);
  assert.match(cur.stdout, /already current/i);
  const np = run("migrate", "d.ore", "--to", "0.2", "--write", "out.ore");
  assert.equal(np.status, 1);
  assert.match(np.stdout + np.stderr, /no migration path/i);
  assert.equal(existsSync(join(cwd, "out.ore")), false);
  assert.equal(run("migrate").status, 2);
  assert.equal(run("migrate", "d.ore", "--write", "d.ore").status, 2);
  assert.equal(run("migrate", "missing.ore").status, 2);
  writeFileSync(join(cwd, "bad.ore"), "{ not json");
  const bad = run("migrate", "bad.ore");
  assert.equal(bad.status, 2);
  assert.match(bad.stderr, /could not read/i);
  writeFileSync(join(cwd, "exists.ore"), "x");
  assert.equal(run("migrate", "d.ore", "--write", "exists.ore").status, 2);
  assert.equal(readFileSync(join(cwd, "exists.ore"), "utf8"), "x");
});
