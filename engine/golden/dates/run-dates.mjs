#!/usr/bin/env node
// Date-convention goldens: month-boundary cases, locked as observed.
//   node engine/golden/dates/run-dates.mjs            -> check
//   node engine/golden/dates/run-dates.mjs --update   -> re-lock
//
// valid/*.ore            files schema and lint accept. Locked: lint is clean, schema
//                        accepts, and the engine output (computeAll plus the first
//                        60 monthly rows) matches golden/<name>.golden.json.
// observed-invalid/*.ore files that are not valid. Locked: what the schema, lint and
//                        engine do with them today, in observed/<name>.observed.json.
//                        This records current behaviour; it is not a statement that
//                        the behaviour is right. When lint starts to reject one of
//                        these, re-lock with --update and say so in the commit.
// Narrative per case: docs/design/date-conventions-observed.md.
// Fixtures are written by make-date-fixtures.mjs.

import { readFileSync, writeFileSync, readdirSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join, basename } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { computeAll, lint, buildModel } from "../../dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const update = process.argv.includes("--update");
const MONTHS = 60;

const ajv = new Ajv2020({ allErrors: true });
addFormats(ajv);
const schemaDir = join(root, "spec", "schema");
for (const f of readdirSync(schemaDir).filter((f) => f.endsWith(".schema.json"))) {
  ajv.addSchema(JSON.parse(readFileSync(join(schemaDir, f), "utf8")));
}
const validateSchema = ajv.getSchema("https://oreformat.org/schema/0.1.0/ore.schema.json");

const r2 = (x) => (typeof x === "number" && Number.isFinite(x) ? Math.round(x * 100) / 100 : x);
const project = (issues) => issues.map((p) => ({ code: p.code, severity: p.severity, path: p.path ?? null }));
// Warning is an object with a code; the model is read through buildModel with a throwaway sink.
function monthly(deal) {
  const sink = { list: [], add() {} };
  const m = buildModel(deal, MONTHS, sink);
  const rows = (a) => a.slice(0, MONTHS).map(r2);
  return { scheduledBaseRent: rows(m.sched), freeRent: rows(m.free), occupiedSF: rows(m.occSF), noi: rows(m.noi) };
}

let failures = 0;
function check(label, goldenPath, actual) {
  const a = JSON.stringify(actual, null, 2);
  if (update) {
    mkdirSync(dirname(goldenPath), { recursive: true });
    writeFileSync(goldenPath, a + "\n");
    console.log(`WROTE ${basename(goldenPath)}`);
    return;
  }
  if (!existsSync(goldenPath)) {
    failures++;
    console.error(`MISSING golden for ${label} (run with --update)`);
    return;
  }
  const e = JSON.stringify(JSON.parse(readFileSync(goldenPath, "utf8")), null, 2);
  if (a === e) { console.log(`PASS  ${label}`); return; }
  failures++;
  console.error(`FAIL  ${label} — output differs from ${basename(goldenPath)}`);
  const al = a.split("\n"), el = e.split("\n");
  for (let i = 0; i < Math.max(al.length, el.length); i++) {
    if (al[i] !== el[i]) {
      console.error(`      first diff at line ${i + 1}: expected ${el[i] ?? "<eof>"} | actual ${al[i] ?? "<eof>"}`);
      break;
    }
  }
}

for (const f of readdirSync(join(here, "valid")).filter((f) => f.endsWith(".ore")).sort()) {
  const name = basename(f, ".ore");
  const deal = JSON.parse(readFileSync(join(here, "valid", f), "utf8"));
  const schemaOk = validateSchema(deal) === true;
  const errors = lint(deal).filter((p) => p.severity === "error");
  if (!schemaOk || errors.length) {
    failures++;
    console.error(`FAIL  valid/${f} — expected schema and lint clean: schema ${schemaOk}, lint errors ${JSON.stringify(project(errors))}`);
    continue;
  }
  check(`valid/${f}`, join(here, "golden", name + ".golden.json"), { computeAll: computeAll(deal), monthly: monthly(deal) });
}

for (const f of readdirSync(join(here, "observed-invalid")).filter((f) => f.endsWith(".ore")).sort()) {
  const name = basename(f, ".ore");
  const deal = JSON.parse(readFileSync(join(here, "observed-invalid", f), "utf8"));
  const observed = { schemaValid: validateSchema(deal) === true, lint: project(lint(deal)), engine: null };
  try {
    const out = computeAll(deal);
    observed.engine = { outcome: "computed", year1NOI: out.noi?.year1NOI ?? null, noiBridgeYear1: out.noiBridgeYear1, monthly: monthly(deal) };
  } catch (err) {
    observed.engine = { outcome: "threw", error: String(err?.message ?? err) };
  }
  check(`observed-invalid/${f}`, join(here, "observed", name + ".observed.json"), observed);
}

process.exit(failures ? 1 : 0);
