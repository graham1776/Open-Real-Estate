// Every lint rule the engine can emit must be triggered by at least one
// fixture in engine/golden/invalid/. Rule codes are read from the lint
// section of engine/src/index.ts (each lintIssue call names its code as a
// string literal), so a new rule without a fixture fails this test.
//   node --test engine/golden/lint-coverage.test.mjs

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, "..", "src", "index.ts"), "utf8");
const invalidDir = join(here, "invalid");

const engineCodes = new Set(
  [...source.matchAll(/lintIssue\(\s*"(?:error|warning)",\s*"([A-Za-z0-9_]+)"/g)].map((m) => m[1]),
);

const fixtureCodes = new Map();
for (const f of readdirSync(invalidDir).filter((f) => f.endsWith(".lint.json"))) {
  const { issues } = JSON.parse(readFileSync(join(invalidDir, f), "utf8"));
  for (const { code } of issues) {
    if (!fixtureCodes.has(code)) fixtureCodes.set(code, []);
    fixtureCodes.get(code).push(f);
  }
}

test("the scan finds the engine's lint rule codes", () => {
  // Guards the regex: if lintIssue is renamed the scan must not pass vacuously.
  const spec = readFileSync(join(here, "..", "..", "spec", "validation.md"), "utf8");
  const specCodes = [...spec.matchAll(/`([a-z_]+)`/g)].map((m) => m[1]);
  const missing = [...engineCodes].filter((c) => !specCodes.includes(c));
  assert.ok(engineCodes.size >= 16, `found only ${[...engineCodes].join(", ")}`);
  assert.deepEqual(missing, [], `engine codes not documented in spec/validation.md`);
});

test("every lint rule code is triggered by at least one fixture", () => {
  const untriggered = [...engineCodes].filter((c) => !fixtureCodes.has(c)).sort();
  assert.deepEqual(untriggered, [], `no fixture in engine/golden/invalid triggers: ${untriggered.join(", ")}`);
});

test("every code a fixture expects is a rule the engine emits", () => {
  const stale = [...fixtureCodes.keys()].filter((c) => !engineCodes.has(c)).sort();
  assert.deepEqual(stale, [], `fixtures expect codes the engine never emits: ${stale.join(", ")}`);
});
