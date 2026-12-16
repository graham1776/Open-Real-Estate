#!/usr/bin/env node
// Mutation harness for the golden suite (report-only).
//
// Applies ONE small deliberate bug at a time to a TEMP copy of engine/src/index.ts,
// recompiles the copy, and runs the golden checks against it. A mutation is
//   KILLED    when at least one check fails (the suite noticed the bug),
//   TIMEOUT   when a check or the compile timed out or could not be spawned (null
//             exit status, a signal, or an exit code >= 0xC0000000) and no other check failed; not counted as killed, not in the score,
//   SURVIVED  when every check still passes (the suite cannot see that bug),
//   INVALID   when the `find` text does not occur exactly once, the replacement
//             is a no-op, or the mutated source does not compile.
// The repo checkout is never modified: everything happens under os.tmpdir().
//
//   node tools/mutation/run-mutations.mjs                  run every mutation
//   node tools/mutation/run-mutations.mjs --only id1,id2   run chosen ids
//   node tools/mutation/run-mutations.mjs --limit 5       run the first 5
//   node tools/mutation/run-mutations.mjs --report reports/mutation-harness.md
//   node tools/mutation/run-mutations.mjs --strict         exit 1 if anything survived
//   node tools/mutation/run-mutations.mjs --check          only verify every `find` is a unique, non-empty text that differs from `replace`
//
// Exit code is 0 unless --strict is given and a mutation survived (or the
// unmutated baseline fails, which is always an error).

import { readFileSync, writeFileSync, mkdirSync, mkdtempSync, cpSync, rmSync, symlinkSync, unlinkSync, lstatSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "..", "..");

// ---- arguments -------------------------------------------------------------
const argv = process.argv.slice(2);
const flag = (n) => argv.includes(n);
const opt = (n) => { const i = argv.indexOf(n); return i >= 0 ? argv[i + 1] : undefined; };
const only = opt("--only") ? opt("--only").split(",").map((s) => s.trim()).filter(Boolean) : null;
const limit = opt("--limit") ? Number(opt("--limit")) : null;
const strict = flag("--strict");
const checkOnly = flag("--check");
const reportPath = opt("--report");
const keep = flag("--keep");

// ---- load and select mutations --------------------------------------------
const all = JSON.parse(readFileSync(join(here, "mutations.json"), "utf8"));
const ids = new Set();
for (const m of all) {
  if (ids.has(m.id)) { console.error(`duplicate mutation id: ${m.id}`); process.exit(2); }
  ids.add(m.id);
}
let selected = all;
if (only) {
  const unknown = only.filter((i) => !ids.has(i));
  if (unknown.length) { console.error(`unknown mutation id(s): ${unknown.join(", ")}`); process.exit(2); }
  selected = all.filter((m) => only.includes(m.id));
}
if (limit != null) selected = selected.slice(0, limit);

// ---- helpers ---------------------------------------------------------------
const localDate = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const count = (text, needle) => { let n = 0, i = 0; while ((i = text.indexOf(needle, i)) !== -1) { n++; i += needle.length; } return n; };
const sources = new Map();
const sourceOf = (rel) => {
  if (!sources.has(rel)) sources.set(rel, readFileSync(join(repo, rel), "utf8").replace(/\r\n/g, "\n")); // finds are LF; a CRLF checkout is normalized
  return sources.get(rel);
};
const validate = (m) => {
  if (m.file !== "engine/src/index.ts") return `file must be engine/src/index.ts (got ${m.file})`;
  if (typeof m.find !== "string" || m.find === "") return "empty find";
  if (m.find === m.replace) return "replace equals find";
  const n = count(sourceOf(m.file), m.find);
  if (n !== 1) return `find occurs ${n} times (must be exactly 1)`;
  return null;
};

if (checkOnly) {
  let bad = 0;
  for (const m of all) { const v = validate(m); if (v) { bad++; console.log(`INVALID ${m.id}: ${v}`); } }
  console.log(`${all.length - bad}/${all.length} mutations have a unique, non-empty find that differs from replace`);
  process.exit(bad ? 1 : 0);
}

// ---- temp copy -------------------------------------------------------------
const work = mkdtempSync(join(tmpdir(), "ore-mutation-"));
let cleaned = false;
const cleanup = () => {
  if (keep || cleaned) return;
  cleaned = true;
  // Unlink the node_modules junction first so the shared install is never followed or deleted.
  const link = join(work, "node_modules");
  try { unlinkSync(link); } catch { /* not created yet, or already gone */ }
  let stillThere = false;
  try { lstatSync(link); stillThere = true; } catch { /* gone, good */ }
  if (stillThere) {
    console.error(`warning: could not remove the node_modules link in ${work}; temp folder left in place. Remove the link first (Windows: rmdir "${link}"), then delete the folder.`);
    return;
  }
  try { rmSync(work, { recursive: true, force: true }); } catch { /* ignore */ }
};
process.on("exit", cleanup);
// No signal handlers: the run is synchronous, so a handler would never fire. An interrupted run leaves its temp folder behind (see docs/testing-mutation.md).
mkdirSync(join(work, "spec"), { recursive: true });
cpSync(join(repo, "engine", "src"), join(work, "engine", "src"), { recursive: true });
cpSync(join(repo, "engine", "golden"), join(work, "engine", "golden"), { recursive: true });
cpSync(join(repo, "engine", "tsconfig.json"), join(work, "engine", "tsconfig.json"));
cpSync(join(repo, "examples"), join(work, "examples"), { recursive: true });
cpSync(join(repo, "spec", "schema"), join(work, "spec", "schema"), { recursive: true });
cpSync(join(repo, "package.json"), join(work, "package.json"));
// node_modules is shared read-only through a junction (no copy, no install).
symlinkSync(join(repo, "node_modules"), join(work, "node_modules"), "junction");
const tsc = join(repo, "node_modules", "typescript", "bin", "tsc");
const srcFile = join(work, "engine", "src", "index.ts");
const pristine = readFileSync(join(repo, "engine", "src", "index.ts"), "utf8").replace(/\r\n/g, "\n");

const CHECKS = [
  { name: "golden", args: ["engine/golden/run-golden.mjs"] },
  { name: "golden:fee-basis", args: ["engine/golden/fee-basis/run-fee-basis.mjs"] },
  { name: "lint:fixtures", args: ["engine/golden/run-lint.mjs"] },
];

// No verdict: timeout, spawn failure, killed by a signal, or a Windows NTSTATUS-style exit code (>= 0xC0000000, e.g. Ctrl+C).
const noVerdict = (r) => r.status === null || r.signal != null || (r.status >>> 0) >= 0xC0000000;

function build() {
  const r = spawnSync(process.execPath, [tsc, "-p", "engine"], { cwd: work, encoding: "utf8", timeout: 180000 });
  return { ok: r.status === 0, timedOut: noVerdict(r), out: (r.stdout || "") + (r.stderr || "") };
}

function runChecks() {
  const failed = [];
  const timedOut = [];
  let detail = "";
  for (const c of CHECKS) {
    const r = spawnSync(process.execPath, c.args, { cwd: work, encoding: "utf8", timeout: 120000 });
    if (noVerdict(r)) {
      // timeout, spawn failure, signal or NTSTATUS exit: no verdict from this check
      timedOut.push(c.name + (r.error && r.error.code ? ` (${r.error.code})` : r.signal ? ` (${r.signal})` : ""));
    } else if (r.status !== 0) {
      failed.push(c.name);
      if (!detail) {
        const line = ((r.stdout || "") + (r.stderr || "")).split(/\r?\n/).find((l) => /FAIL|Error|mismatch/i.test(l));
        detail = (line || "").trim().slice(0, 140);
      }
    }
  }
  return { failed, timedOut, detail };
}

// ---- baseline --------------------------------------------------------------
writeFileSync(srcFile, pristine);
const t0 = Date.now();
const b = build();
if (!b.ok) { console.error("baseline does not compile:\n" + b.out); process.exit(2); }
const base = runChecks();
const baseSecs = (Date.now() - t0) / 1000;
if (base.failed.length || base.timedOut.length) { console.error(`baseline FAILS (${base.failed.concat(base.timedOut).join(", ")}); fix the tree before mutating.`); process.exit(2); }
console.log(`baseline ok (${baseSecs.toFixed(1)}s). running ${selected.length} mutation(s) sequentially in ${work}`);

// ---- run -------------------------------------------------------------------
const results = [];
for (const m of selected) {
  const started = Date.now();
  const invalid = validate(m);
  let status, killedBy = [], detail = "";
  if (invalid) {
    status = "INVALID"; detail = invalid;
  } else {
    writeFileSync(srcFile, pristine.replace(m.find, () => m.replace));
    const bd = build();
    if (bd.timedOut) {
      status = "TIMEOUT"; detail = "compile timed out or could not start";
    } else if (!bd.ok) {
      status = "INVALID"; detail = "does not compile: " + (bd.out.split(/\r?\n/)[0] || "").slice(0, 120);
    } else {
      const r = runChecks();
      killedBy = r.failed; detail = r.detail;
      if (r.failed.length) status = "KILLED";
      else if (r.timedOut.length) { status = "TIMEOUT"; detail = "no verdict: " + r.timedOut.join(", "); }
      else status = "SURVIVED";
    }
  }
  const secs = (Date.now() - started) / 1000;
  results.push({ ...m, status, killedBy, detail, secs });
  console.log(`${status.padEnd(8)} ${m.id.padEnd(34)} ${secs.toFixed(1).padStart(5)}s ${status === "KILLED" ? killedBy.join(",") : detail}`);
}
writeFileSync(srcFile, pristine);

const n = (s) => results.filter((r) => r.status === s).length;
const killed = n("KILLED"), survived = n("SURVIVED"), invalidN = n("INVALID"), timeoutN = n("TIMEOUT");
const valid = killed + survived;
const total = results.reduce((a, r) => a + r.secs, 0);
console.log(`\nkilled ${killed}, survived ${survived}, invalid ${invalidN}, timeout ${timeoutN} (of ${results.length}); ` +
  `score ${valid ? ((100 * killed) / valid).toFixed(1) : "n/a"}%; ${total.toFixed(0)}s total, ${(results.length ? total / results.length : 0).toFixed(1)}s per mutation`);

// ---- report ----------------------------------------------------------------
if (reportPath) {
  const lines = (src, needle) => {
    const i = src.indexOf(needle);
    return i < 0 ? "?" : src.slice(0, i).split("\n").length;
  };
  const src = pristine;
  const md = [];
  md.push("# Mutation harness report", "");
  md.push(`Run: ${localDate()}, ${results.length} mutation(s), sequential, golden checks only (golden, golden:fee-basis, lint:fixtures).`, "");
  md.push("| | count |", "|---|---|");
  md.push(`| Killed (a check failed) | ${killed} |`, `| Survived (every check still passed) | ${survived} |`, `| Invalid (not applicable) | ${invalidN} |`, `| Timeout (no verdict, excluded from the score) | ${timeoutN} |`);
  md.push(`| Mutation score (killed / valid) | ${valid ? ((100 * killed) / valid).toFixed(1) : "n/a"}% |`);
  md.push(`| Total time | ${total.toFixed(0)}s (${(results.length ? total / results.length : 0).toFixed(1)}s per mutation; baseline ${baseSecs.toFixed(1)}s) |`, "");
  md.push("A survivor is information, not a failure: it marks behaviour that none of the three checks the harness runs (golden, fee-basis, lint fixtures) exercises. `npm test` also runs other tests that the harness skips.", "");
  const surv = results.filter((r) => r.status === "SURVIVED");
  md.push("## Survivors", "");
  if (!surv.length) md.push("None.", "");
  else {
    md.push("| id | location | what changed | what would catch it |", "|---|---|---|---|");
    for (const r of surv) {
      md.push(`| ${r.id} | engine/src/index.ts:${lines(src, r.find)} | ${r.note} | ${r.gap || "not yet analysed"} |`);
    }
    md.push("");
  }
  const bad = results.filter((r) => r.status === "INVALID");
  if (bad.length) {
    md.push("## Invalid", "");
    for (const r of bad) md.push(`- ${r.id}: ${r.detail}`);
    md.push("");
  }
  const to = results.filter((r) => r.status === "TIMEOUT");
  if (to.length) {
    md.push("## Timeout (no verdict)", "");
    for (const r of to) md.push(`- ${r.id}: ${r.detail}`);
    md.push("");
  }
  md.push("## Killed", "", "| id | location | caught by | time |", "|---|---|---|---|");
  for (const r of results.filter((x) => x.status === "KILLED")) {
    md.push(`| ${r.id} | engine/src/index.ts:${lines(src, r.find)} | ${r.killedBy.join(", ")} | ${r.secs.toFixed(1)}s |`);
  }
  md.push("");
  const out = resolve(repo, reportPath);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, md.join("\n"));
  console.log(`report written to ${out}`);
}

process.exit(strict && (survived > 0 || invalidN > 0 || timeoutN > 0) ? 1 : 0);
