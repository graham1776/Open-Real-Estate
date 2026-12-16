#!/usr/bin/env node
// Warning-versus-behaviour pairing: a warning is a contract.
//   node engine/golden/warnings/run-warning-pairs.mjs            run and check
//   node engine/golden/warnings/run-warning-pairs.mjs --table    also print the result table
//
// For every engine warning code, cases.mjs builds a minimal pair from a shipped example:
//   (a) the file where the warning fires, and
//   (b) the same file with the triggering field removed or changed so it no longer fires.
// The runner asserts, for each pair:
//   1. the warning code is present in (a) and absent in (b) (it fires if and only if triggered);
//   2. the numbers behave as the warning text claims. Each case states which kind of claim
//      the text makes and which output sections it concerns:
//        expect "moves"  the text says a default, cap or fallback was applied, so changing or
//                        removing the input must move the named outputs;
//        expect "same"   the text says the engine simplified or ignored something, so the
//                        named outputs must equal those of the file where the simplified
//                        thing is stated plainly;
//        expect "none"   the text makes no numeric claim (a disclosure); only 1 is asserted.
//   3. optionally an "equiv" file that states the engine's default explicitly: its outputs
//      must equal (a), proving the default the text names is the one actually used.
// A case that fails on purpose carries an `allow` entry (reason + issue file) and is reported
// as ALLOWED; if an allowed failure starts passing, the runner fails so the entry is removed.
// The runner also scans engine/src/index.ts for warning codes and fails if any code has
// neither a case nor an UNPAIRED entry, so a new warning cannot ship unpaired.
// Outputs compared are the numeric fields of the engine output (warnings excluded).

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { computeAll, computePortfolio, lint } from "../../dist/index.js";
import { CASES, UNPAIRED } from "./cases.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const showTable = process.argv.includes("--table");

// ---- schema validity: every fixture must be a valid .ore file
const ajv = new Ajv2020({ allErrors: true, strict: false });
addFormats(ajv);
import { readdirSync } from "node:fs";
const schemaDir = join(root, "spec", "schema");
for (const f of readdirSync(schemaDir).filter((f) => f.endsWith(".schema.json"))) {
  ajv.addSchema(JSON.parse(readFileSync(join(schemaDir, f), "utf8")));
}
const validateSchema = ajv.getSchema("https://oreformat.org/schema/0.1.0/ore.schema.json");

function loadExample(name) {
  return JSON.parse(readFileSync(join(root, "examples", name + ".ore"), "utf8"));
}
const clone = (x) => JSON.parse(JSON.stringify(x));

// ---- numeric fingerprints
function leaves(x, path, out) {
  if (typeof x === "number") out.set(path, x);
  else if (x === null) out.set(path, null);
  else if (Array.isArray(x)) x.forEach((v, i) => leaves(v, `${path}[${i}]`, out));
  else if (x && typeof x === "object") for (const [k, v] of Object.entries(x)) leaves(v, path ? `${path}.${k}` : k, out);
  return out;
}
function fingerprint(output, sections) {
  const o = { ...output };
  delete o.warnings;
  const out = new Map();
  for (const [k, v] of Object.entries(o)) {
    if (sections && !sections.includes(k)) continue;
    leaves(v, k, out);
  }
  return out;
}
function differences(fa, fb) {
  const diffs = [];
  for (const k of new Set([...fa.keys(), ...fb.keys()])) {
    const x = fa.get(k), y = fb.get(k);
    if (x === undefined || y === undefined) { if (x !== y) diffs.push(`${k}: ${x} -> ${y}`); continue; }
    if (x === null || y === null) { if (x !== y) diffs.push(`${k}: ${x} -> ${y}`); continue; }
    if (Math.abs(x - y) > 1e-6 * Math.max(1, Math.abs(x), Math.abs(y))) diffs.push(`${k}: ${x} -> ${y}`);
  }
  return diffs;
}

function run(kind, deal) {
  if (kind === "portfolio") return computePortfolio(deal);
  return computeAll(deal);
}
function codesOf(out) { return new Set(out.warnings.map((w) => w.code)); }

function build(c) {
  if (c.kind === "portfolio") {
    const a = c.trigger();
    const b = clone(a);
    c.clean(b);
    let eq = null;
    if (c.equiv) { eq = clone(a); c.equiv(eq); }
    return { a, b, eq };
  }
  const orig = loadExample(c.base);
  const a = clone(orig);
  c.trigger?.(a, orig);
  const b = clone(a);
  c.clean(b, orig);
  let eq = null;
  if (c.equiv) { eq = clone(a); c.equiv(eq, orig); }
  return { a, b, eq };
}

function schemaProblems(deal, kind, allowLint) {
  const deals = kind === "portfolio" ? deal.map((e) => e.deal) : [deal];
  const msgs = [];
  for (const d of deals) {
    if (!validateSchema(d)) msgs.push(...validateSchema.errors.map((e) => `schema ${e.instancePath || "/"} ${e.message}`));
    for (const p of lint(d)) if (p.severity === "error" && p.code !== allowLint) msgs.push(`lint ${p.code} ${p.path ?? ""}`);
  }
  return msgs;
}

let failures = 0;
const rows = [];
const fail = (msg) => { failures++; console.error("FAIL  " + msg); };

for (const c of CASES) {
  const label = `${c.code} [${c.id ?? c.base ?? "portfolio"}]`;
  const { a, b, eq } = build(c);
  const kind = c.kind ?? "deal";
  const problems = [a, b, eq].filter(Boolean).flatMap((d) => schemaProblems(d, kind, c.lintInvalid));
  if (problems.length) { fail(`${label}: fixture is not a valid file: ${problems.slice(0, 3).join("; ")}`); continue; }

  const oa = run(kind, a), ob = run(kind, b);
  const checks = []; // { name, ok, detail }
  checks.push({ name: "fires in (a)", ok: codesOf(oa).has(c.code), detail: `codes in (a): ${[...codesOf(oa)].join(",") || "none"}` });
  checks.push({ name: "absent in (b)", ok: !codesOf(ob).has(c.code), detail: `codes in (b): ${[...codesOf(ob)].join(",") || "none"}` });

  const fa = fingerprint(oa, c.sections), fb = fingerprint(ob, c.sections);
  const d = differences(fa, fb);
  const moved = d.length > 0;
  if (c.expect === "moves") checks.push({ name: "numbers move (a) vs (b)", ok: moved, detail: moved ? "" : `claim: ${c.claim}; nothing moved in ${c.sections?.join(",") ?? "all outputs"}` });
  else if (c.expect === "same") checks.push({ name: "numbers equal (a) vs (b)", ok: !moved, detail: `claim: ${c.claim}; moved: ${d.slice(0, 3).join(" | ")}` });
  if (eq) {
    const oe = run(kind, eq);
    const de = differences(fa, fingerprint(oe, c.sections));
    checks.push({ name: "explicit default equals (a)", ok: de.length === 0, detail: `claim: ${c.claim}; moved: ${de.slice(0, 3).join(" | ")}` });
  }

  const bad = checks.filter((k) => !k.ok);
  let status = "PASS";
  if (bad.length && c.allow) {
    status = "ALLOWED";
    const allowedNames = c.allow.checks ?? bad.map((k) => k.name);
    const unexpected = bad.filter((k) => !allowedNames.includes(k.name));
    const stale = allowedNames.filter((n) => !bad.some((k) => k.name === n));
    if (unexpected.length) { status = "FAIL"; for (const k of unexpected) fail(`${label}: ${k.name} - ${k.detail}`); }
    if (stale.length) { status = "FAIL"; fail(`${label}: allow-listed check now passes (${stale.join(", ")}); remove the allow entry (${c.allow.issue})`); }
  } else if (bad.length) {
    status = "FAIL";
    for (const k of bad) fail(`${label}: ${k.name} - ${k.detail}`);
  } else if (c.allow) {
    status = "FAIL";
    fail(`${label}: allow-listed case now passes entirely; remove the allow entry (${c.allow.issue})`);
  }
  if (status === "PASS") console.log(`PASS  ${label} (${c.expect}${eq ? " + default" : ""})`);
  else if (status === "ALLOWED") console.log(`ALLOWED  ${label}: ${c.allow.reason} [${c.allow.issue}]`);
  rows.push({ code: c.code, id: (c.id ?? c.base ?? "portfolio") + (c.lintInvalid ? ` (lint error ${c.lintInvalid} in the fixture)` : ""), trigger: c.triggerText, expect: c.expect, moved: c.expect === "none" ? "n/a" : moved ? "yes" : "no", truthful: status === "PASS" ? "y" : status === "ALLOWED" ? "n (allow-listed)" : "n" });
}

// ---- coverage: every code in the engine source has a case or an UNPAIRED reason
const src = readFileSync(join(root, "engine", "src", "index.ts"), "utf8");
const found = new Set([...src.matchAll(/arnings\.add\(\s*"([a-z_]+)"/g)].map((m) => m[1]));
const covered = new Set(CASES.map((c) => c.code));
for (const code of found) {
  if (!covered.has(code) && !(code in UNPAIRED)) fail(`warning code "${code}" is emitted by the engine but has no pairing case and no UNPAIRED reason`);
}
for (const code of Object.keys(UNPAIRED)) {
  if (!found.has(code)) fail(`UNPAIRED lists "${code}" but the engine no longer emits it`);
  if (covered.has(code)) fail(`"${code}" is listed UNPAIRED but has a case`);
}
for (const code of covered) if (!found.has(code)) fail(`case for "${code}" but the engine does not emit it`);

if (showTable) {
  console.log("\ncode | pair | claim | numbers moved | truthful");
  for (const r of rows) console.log(`${r.code} | ${r.id} | ${r.expect} | ${r.moved} | ${r.truthful}`);
  for (const [code, why] of Object.entries(UNPAIRED)) console.log(`${code} | unpaired | - | - | ${why}`);
}
console.log(`\n${rows.length} pairs over ${covered.size} codes, ${Object.keys(UNPAIRED).length} unpaired, ${failures} failure(s)`);
process.exit(failures ? 1 : 0);
