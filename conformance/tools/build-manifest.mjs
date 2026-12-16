#!/usr/bin/env node
// Maintainer tool: (re)generates the conformance kit's derived files and manifest.json.
//   node conformance/tools/build-manifest.mjs
//
// Writes:
//   conformance/manifest.json
//   conformance/cases/fee-basis/*.ore          the fee-basis cases, one file each
//   conformance/expected/excel-stress/*.json   engine output locked for each workbook stress fixture
//
// The example goldens, the portfolio golden and the invalid lint fixtures are NOT copied;
// the manifest points at them where they already live. Each entry carries a sha256 of
// its input and expected output (canonical JSON text without engineVersion; see README, "Hashes").
//
// Run this after a consciously re-locked golden, a new example or fixture, or a methodology
// change. The runner refuses to run an entry whose file no longer matches its hash, so a
// stale manifest fails loudly rather than comparing the wrong thing.
//
// Fee-basis expectations are computed here by an independent closed-form / fixed-point
// calculation (the same one engine/golden/fee-basis/run-fee-basis.mjs uses), not by the engine.
// Excel-stress expectations ARE engine output (the workbook is held to the engine by
// `npm run excel:test`); that is a lock, not an independent derivation.

import { readFileSync, writeFileSync, readdirSync, mkdirSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, join, basename, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { computeAll } from "../../engine/dist/index.js";

const here = join(dirname(fileURLToPath(import.meta.url)), "..");
const root = join(here, "..");
const rel = (p) => relative(here, p).split("\\").join("/");
// engineVersion is informational and dropped (any depth) before hashing, same as the runner.
const strip = (v) => {
  if (Array.isArray(v)) return v.map(strip);
  if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).filter(([k]) => k !== "engineVersion").map(([k, x]) => [k, strip(x)]));
  return v;
};
const canon = (text) => JSON.stringify(strip(JSON.parse(text)));
const sha = (text) => createHash("sha256").update(canon(text)).digest("hex");
const shaFile = (p) => sha(readFileSync(p, "utf8"));
const list = (dir, ext) => readdirSync(dir).filter((f) => f.endsWith(ext)).sort();
const writeJson = (p, v) => { mkdirSync(dirname(p), { recursive: true }); writeFileSync(p, JSON.stringify(v, null, 2) + "\n"); };

const goldenDir = join(root, "engine", "golden");
const examplesDir = join(root, "examples");

// 1. example goldens (engine, exact)
const examples = list(examplesDir, ".ore").map((f) => {
  const id = basename(f, ".ore");
  const input = join(examplesDir, f);
  const expected = join(goldenDir, `${id}.golden.json`);
  return { id, input: rel(input), inputSha256: shaFile(input), expected: rel(expected), expectedSha256: shaFile(expected) };
});

// 2. portfolio golden: every example, in filename order
const portfolio = [{
  id: "portfolio-all-examples",
  inputs: examples.map((e) => ({ label: e.id, path: e.input, sha256: e.inputSha256 })),
  expected: rel(join(goldenDir, "portfolio.golden.json")),
  expectedSha256: shaFile(join(goldenDir, "portfolio.golden.json")),
}];

// 3. invalid lint fixtures
const invalidDir = join(goldenDir, "invalid");
const lintInvalid = list(invalidDir, ".ore").map((f) => {
  const id = basename(f, ".ore");
  const input = join(invalidDir, f);
  const expected = join(invalidDir, `${id}.lint.json`);
  return { id, input: rel(input), inputSha256: shaFile(input), expected: rel(expected), expectedSha256: shaFile(expected) };
});

// 4. every example must lint with no error-severity issue
const lintExamples = examples.map((e) => ({ id: e.id, input: e.input, inputSha256: e.inputSha256 }));

// 5. fee-basis cases
const base = JSON.parse(readFileSync(join(goldenDir, "fee-basis", "fee-basis.ore"), "utf8"));
const RENT = 240000, TAX = 24000, G = 0.05;
function build({ basis, recoverable = false, credit = 0, net = false } = {}) {
  const d = JSON.parse(JSON.stringify(base));
  d.marketAssumptions.creditLossPercent = credit;
  const fee = d.expenses.items[0];
  fee.recoverable = recoverable;
  if (basis) fee.percentOf = basis;
  if (net) {
    for (const l of d.rentRoll.leases) l.reimbursement = { structure: "nnn" };
    d.expenses.items.push({ expenseId: "E-TAX", name: "Taxes", category: "real_estate_taxes", amount: TAX, amountUnit: "total_per_year", recoverable: true });
  }
  return d;
}
function expected({ basis = "egr", recoverable = false, credit = 0, net = false }) {
  const c = credit / 100;
  const fixedRec = net ? TAX : 0;
  let fee = 0, out;
  for (let i = 0; i < 200; i++) {
    const rec = fixedRec + (recoverable ? fee : 0);
    const gross = RENT + rec;
    const gv = G * (RENT + rec);
    const cl = c * (gross - gv);
    const egr = gross - gv - cl;
    const b = basis === "scheduled_rent" ? RENT : basis === "scheduled_total" ? gross : egr;
    fee = 0.04 * b;
    out = { recoveries: rec, egr, fee };
  }
  return out;
}
const feeCases = [
  ["egr-default-5pct-vacancy", "egr (default), 5% vacancy", {}],
  ["egr-1pct-credit-loss", "egr, 1% credit loss", { credit: 1 }],
  ["egr-stated", "percentOf egr stated", { basis: "egr" }],
  ["scheduled-rent-ignores-vacancy", "scheduled_rent ignores vacancy and credit loss", { basis: "scheduled_rent", credit: 1 }],
  ["scheduled-total-gross-lease", "scheduled_total on a gross lease equals scheduled rent", { basis: "scheduled_total" }],
  ["net-lease-egr", "net lease, egr", { net: true, credit: 1 }],
  ["net-lease-scheduled-rent", "net lease, scheduled_rent", { net: true, credit: 1, basis: "scheduled_rent" }],
  ["net-lease-scheduled-total", "net lease, scheduled_total includes recoveries", { net: true, credit: 1, basis: "scheduled_total" }],
  ["net-lease-recoverable-egr", "net lease, recoverable fee on egr", { net: true, credit: 1, recoverable: true }],
  ["net-lease-recoverable-scheduled-rent", "net lease, recoverable fee on scheduled_rent", { net: true, credit: 1, recoverable: true, basis: "scheduled_rent" }],
  ["net-lease-recoverable-scheduled-total", "net lease, recoverable fee on scheduled_total", { net: true, credit: 1, recoverable: true, basis: "scheduled_total" }],
].map(([id, description, args]) => {
  const p = join(here, "cases", "fee-basis", `${id}.ore`);
  mkdirSync(dirname(p), { recursive: true });
  writeFileSync(p, JSON.stringify(build(args), null, 2) + "\n");
  const e = expected(args);
  return {
    id, description, input: rel(p), inputSha256: shaFile(p),
    assertions: [
      { path: "noiBridgeYear1.managementFee", expected: -Math.round(e.fee), tolerance: 1 },
      { path: "noiBridgeYear1.effectiveGrossRevenue", expected: Math.round(e.egr), tolerance: 1 },
      { path: "noiBridgeYear1.expenseRecoveries", expected: Math.round(e.recoveries), tolerance: 1 },
    ],
  };
});
// stabilized-at-market view: credit loss is taken after general vacancy
const stab = [
  ["stabilized-5pct-vacancy-1pct-credit", "stabilized: 5% vacancy, 1% credit loss, egr fee", 1, 216691.2],
  ["stabilized-5pct-vacancy-no-credit", "stabilized: 5% vacancy, no credit loss", 0, 218880],
].map(([id, description, credit, noi]) => {
  const d = build({ credit });
  d.valuation.directCap.noiBasis = "stabilized_at_market";
  const p = join(here, "cases", "fee-basis", `${id}.ore`);
  writeFileSync(p, JSON.stringify(d, null, 2) + "\n");
  return { id, description, input: rel(p), inputSha256: shaFile(p), assertions: [{ path: "directCap.basisNOI", expected: noi, tolerance: 1 }] };
});

// 6. workbook stress fixtures: engine output locked as expected
const fixturesDir = join(root, "excel", "fixtures");
const excel = list(fixturesDir, ".ore").map((f) => {
  const id = basename(f, ".ore");
  const input = join(fixturesDir, f);
  const expectedPath = join(here, "expected", "excel-stress", `${id}.expected.json`);
  writeJson(expectedPath, computeAll(JSON.parse(readFileSync(input, "utf8"))));
  return { id, input: rel(input), inputSha256: shaFile(input), expected: rel(expectedPath), expectedSha256: shaFile(expectedPath) };
});

const manifest = {
  kit: "ore-conformance",
  manifestVersion: 1,
  oreFormatVersion: "0.1.0",
  comparison: {
    rule: "exact",
    detail: "Output is parsed as JSON, re-serialized with 2-space indentation and the key order the file gives, and compared as text, with the informational engineVersion field removed from both sides; this is how the repository's own goldens are checked today. Assertion entries compare one number with the stated absolute tolerance.",
    normative: true,
  },
  suites: {
    examples: { kind: "engine-exact", mode: "engine", description: "Every published example: full engine output equals the locked golden.", entries: examples },
    portfolio: { kind: "portfolio-exact", mode: "portfolio", description: "All examples combined, in filename order.", entries: portfolio },
    "lint-invalid": { kind: "lint-exact", mode: "lint", description: "Invalid fixtures: lint issues (code, severity, path, in order) and schemaValid match. Message text is not compared.", entries: lintInvalid },
    "lint-examples-clean": { kind: "lint-no-errors", mode: "lint", description: "Every published example lints with no error-severity issue.", entries: lintExamples },
    "fee-basis": { kind: "engine-assertions", mode: "engine", description: "Percent fees are charged on the base they name. Expected values come from an independent calculation, not the engine.", entries: [...feeCases, ...stab] },
    "excel-stress": { kind: "engine-exact", mode: "engine", description: "Synthetic stress fixtures built to reach every branch the workbook mirrors. Expected output is the reference engine's own output, locked (not independently derived).", entries: excel },
  },
};
writeJson(join(here, "manifest.json"), manifest);
const count = Object.values(manifest.suites).reduce((n, s) => n + s.entries.length, 0);
console.log(`WROTE conformance/manifest.json: ${Object.keys(manifest.suites).length} suites, ${count} entries`);
