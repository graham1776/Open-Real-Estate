#!/usr/bin/env node
// ORE conformance runner.
//   node conformance/run-conformance.mjs --cmd "<command>" [--suite <name>]... [--out <file>] [--timeout <ms>] [--list]
//
// <command> is any executable that honors the runner contract (conformance/README.md):
// the runner appends one mode word (info, engine, portfolio, lint), feeds the input on
// stdin and reads JSON from stdout. To test the TypeScript reference engine:
//   node conformance/run-conformance.mjs --cmd "node conformance/ore-engine-stdio.mjs"
//
// Prints a per-entry result, a per-suite summary and a conformance statement (JSON).
// --out writes the statement to a file. Exit code: 0 all selected entries pass,
// 1 any entry fails, 2 usage error or unreadable manifest.

import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (name) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
const optAll = (name) => args.flatMap((a, i) => (a === name ? [args[i + 1]] : []));
const cmd = opt("--cmd");
const outFile = opt("--out");
const timeout = Number(opt("--timeout") ?? 60000);
const only = optAll("--suite");

const manifestText = readFileSync(join(here, "manifest.json"), "utf8");
const manifest = JSON.parse(manifestText);
const sha = (text) => createHash("sha256").update(text).digest("hex");
const canon = (text) => JSON.stringify(JSON.parse(text));
const manifestSha256 = sha(canon(manifestText));

if (args.includes("--list")) {
  for (const [name, s] of Object.entries(manifest.suites)) console.log(`${name.padEnd(22)} ${String(s.entries.length).padStart(3)} entries  ${s.description}`);
  console.log(`manifest sha256 ${manifestSha256}`);
  process.exit(0);
}
if (!cmd) {
  console.error('usage: node conformance/run-conformance.mjs --cmd "<command>" [--suite <name>]... [--out <file>] [--timeout <ms>] [--list]');
  process.exit(2);
}
for (const n of only) if (!manifest.suites[n]) { console.error(`unknown suite: ${n}`); process.exit(2); }

const readRel = (p) => readFileSync(resolve(here, p), "utf8");

// Run the command in one mode. Returns { ok, json } or { ok:false, why }.
function call(mode, input) {
  const r = spawnSync(`${cmd} ${mode}`, { shell: true, input, encoding: "utf8", timeout, maxBuffer: 256 * 1024 * 1024 });
  if (r.error) return { ok: false, why: `could not run command: ${r.error.message}` };
  if (r.status !== 0) return { ok: false, why: `exit code ${r.status}${r.stderr ? `: ${r.stderr.trim().split("\n")[0]}` : ""}` };
  try {
    return { ok: true, json: JSON.parse(r.stdout) };
  } catch {
    return { ok: false, why: "stdout is not valid JSON" };
  }
}

const pretty = (v) => JSON.stringify(v, null, 2);
function firstDiff(a, e) {
  const al = a.split("\n"), el = e.split("\n");
  for (let i = 0; i < Math.max(al.length, el.length); i++) {
    if (al[i] !== el[i]) return `first diff at line ${i + 1}: expected ${(el[i] ?? "<end>").trim()} | actual ${(al[i] ?? "<end>").trim()}`;
  }
  return "";
}
const getPath = (obj, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
const project = (issues) => issues.map((p) => ({ code: p.code, severity: p.severity, path: p.path ?? null }));

// Integrity: the file on disk must match the manifest's hash, or the entry is not run.
function integrity(path, want) {
  const got = sha(canon(readRel(path)));
  return got === want ? null : `integrity: ${path} does not match the manifest hash (kit files changed; rebuild the manifest)`;
}

// Each handler returns null on pass, or a failure string.
const handlers = {
  "engine-exact": (e) => {
    const bad = integrity(e.input, e.inputSha256) ?? integrity(e.expected, e.expectedSha256);
    if (bad) return bad;
    const r = call("engine", readRel(e.input));
    if (!r.ok) return r.why;
    const a = pretty(r.json), x = pretty(JSON.parse(readRel(e.expected)));
    return a === x ? null : firstDiff(a, x);
  },
  "portfolio-exact": (e) => {
    const bad = e.inputs.map((i) => integrity(i.path, i.sha256)).find(Boolean) ?? integrity(e.expected, e.expectedSha256);
    if (bad) return bad;
    const entries = e.inputs.map((i) => ({ label: i.label, deal: JSON.parse(readRel(i.path)) }));
    const r = call("portfolio", JSON.stringify(entries));
    if (!r.ok) return r.why;
    const a = pretty(r.json), x = pretty(JSON.parse(readRel(e.expected)));
    return a === x ? null : firstDiff(a, x);
  },
  "lint-exact": (e) => {
    const bad = integrity(e.input, e.inputSha256) ?? integrity(e.expected, e.expectedSha256);
    if (bad) return bad;
    const r = call("lint", readRel(e.input));
    if (!r.ok) return r.why;
    const want = JSON.parse(readRel(e.expected));
    if (!Array.isArray(r.json.issues)) return "lint output has no issues array";
    if (r.json.issues.some((p) => typeof p.message !== "string" || p.message.length === 0)) return "a lint issue is missing its message";
    const got = JSON.stringify(project(r.json.issues)), exp = JSON.stringify(want.issues);
    if (got !== exp) return `issues differ: got ${got} | expected ${exp}`;
    if (r.json.schemaValid !== want.schemaValid) return `schemaValid: got ${r.json.schemaValid}, expected ${want.schemaValid}`;
    return null;
  },
  "lint-no-errors": (e) => {
    const bad = integrity(e.input, e.inputSha256);
    if (bad) return bad;
    const r = call("lint", readRel(e.input));
    if (!r.ok) return r.why;
    if (!Array.isArray(r.json.issues)) return "lint output has no issues array";
    const errs = r.json.issues.filter((p) => p.severity === "error");
    return errs.length === 0 ? null : `error-severity issues: ${errs.map((p) => `${p.code} ${p.path ?? ""}`).join("; ")}`;
  },
  "engine-assertions": (e) => {
    const bad = integrity(e.input, e.inputSha256);
    if (bad) return bad;
    const r = call("engine", readRel(e.input));
    if (!r.ok) return r.why;
    const fails = [];
    for (const a of e.assertions) {
      const got = getPath(r.json, a.path);
      if (typeof got !== "number" || Math.abs(got - a.expected) > a.tolerance) fails.push(`${a.path}: got ${got}, expected ${a.expected} (tolerance ${a.tolerance})`);
    }
    return fails.length ? fails.join("; ") : null;
  },
};

const info = (() => {
  const r = call("info", "");
  return r.ok && r.json && typeof r.json === "object" ? r.json : { name: "unknown", version: "unknown", formatVersion: "unknown" };
})();

console.log(`ORE conformance: ${info.name} ${info.version} (manifest ${manifestSha256.slice(0, 12)})`);
const suites = {};
let failed = 0;
for (const [name, suite] of Object.entries(manifest.suites)) {
  if (only.length && !only.includes(name)) continue;
  const handler = handlers[suite.kind];
  const tally = { pass: 0, fail: 0, total: suite.entries.length };
  for (const e of suite.entries) {
    let why;
    try { why = handler(e); } catch (err) { why = `runner error: ${err.message}`; }
    if (why === null) { tally.pass++; console.log(`PASS  ${name}/${e.id}`); }
    else { tally.fail++; failed++; console.error(`FAIL  ${name}/${e.id}\n      ${why}`); }
  }
  suites[name] = tally;
}

console.log("\nSummary");
for (const [name, t] of Object.entries(suites)) console.log(`  ${name.padEnd(22)} ${t.pass}/${t.total} pass${t.fail ? `, ${t.fail} FAIL` : ""}`);

const statement = {
  statementVersion: 1,
  kit: { name: manifest.kit, manifestVersion: manifest.manifestVersion, manifestSha256 },
  engine: { name: info.name, version: info.version, oreFormatVersion: info.formatVersion },
  kitOreFormatVersion: manifest.oreFormatVersion,
  comparison: manifest.comparison.rule,
  complete: Object.keys(suites).length === Object.keys(manifest.suites).length,
  suites,
  result: failed === 0 ? "pass" : "fail",
};
console.log("\nConformance statement");
console.log(pretty(statement));
if (outFile) writeFileSync(outFile, pretty(statement) + "\n");
process.exit(failed ? 1 : 0);
