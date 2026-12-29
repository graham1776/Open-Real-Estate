// Inputs the engine refuses or warns about (issue #141), specified in
// spec/validation.md under "Whole-month counts" and "Input size".
//   node --test engine/golden/input-checks.test.mjs

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import {
  computeAll, lint, OreInputError, WHOLE_MONTH_FIELDS, rolloverWorkUnits, INPUT_SIZE_WARNING_UNITS,
} from "../dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const examplesDir = join(root, "examples");
const load = (name) => JSON.parse(readFileSync(join(examplesDir, name + ".ore"), "utf8"));

const ajv = new Ajv2020({ allErrors: true });
addFormats(ajv);
const schemaDir = join(root, "spec", "schema");
const schemas = {};
for (const f of readdirSync(schemaDir).filter((f) => f.endsWith(".schema.json"))) {
  schemas[f] = JSON.parse(readFileSync(join(schemaDir, f), "utf8"));
  ajv.addSchema(schemas[f]);
}
const validateSchema = ajv.getSchema("https://oreformat.org/schema/0.1.0/ore.schema.json");

const codes = (deal) => lint(deal).map((p) => `${p.code} ${p.path ?? ""}`);

// ---------------------------------------------------------------- whole months

// Place a value at a WHOLE_MONTH_FIELDS path in a copy of the multi-tenant
// infill example, creating what the path needs. Returns the deal and the
// JSON Pointer the value lands at.
function withValueAt(path, value) {
  const d = load("multi-tenant-infill");
  // lease 2 (the one with a renewal option), its option 0, profile small_bay
  const concrete = path.map((seg, i) => (seg === "*" ? (path[i - 1] === "leases" ? 2 : 0) : seg === "{}" ? "small_bay" : seg));
  if (path[0] === "debt") d.debt = { loanAmount: 12000000, interestRatePercent: 6, termMonths: 120 };
  if (path.at(-1) === "holdPeriodMonths") delete d.valuation.dcf.holdPeriodYears;
  if (path.at(-1) === "frequencyMonths" && path[0] === "rentRoll") d.rentRoll.leases[2].escalation ??= { type: "fixed_percent", rate: 3 };
  let node = d;
  for (const seg of concrete.slice(0, -1)) node = node[seg] ??= {};
  node[concrete.at(-1)] = value;
  return { deal: d, pointer: "/" + concrete.join("/") };
}

test("the multi-tenant infill example computes and lints clean, so each case below changes one field", () => {
  const d = load("multi-tenant-infill");
  assert.deepEqual(lint(d).filter((p) => p.severity === "error"), []);
  assert.ok(computeAll(d).dcf.indicatedValue > 0);
});

for (const path of WHOLE_MONTH_FIELDS) {
  const name = path.join(".");
  test(`fractional ${name}: lint error at its pointer, engine refuses, schema rejects`, () => {
    const { deal, pointer } = withValueAt(path, 12.5);
    const issues = lint(deal).filter((p) => p.code === "month_count_not_integer");
    assert.deepEqual(issues.map((p) => [p.severity, p.path]), [["error", pointer]]);
    assert.match(issues[0].message, /12 or 13/);
    assert.throws(() => computeAll(deal), (err) => {
      assert.ok(err instanceof OreInputError, `threw ${err?.name}: ${err?.message}`);
      assert.deepEqual(err.problems.map((p) => p.path), [pointer]);
      assert.match(err.message, /whole number/);
      return true;
    });
    assert.equal(validateSchema(deal), false, "schema should type this field integer");
  });
  test(`whole ${name}: no lint issue, engine computes, schema accepts`, () => {
    const { deal } = withValueAt(path, 12);
    assert.deepEqual(lint(deal).filter((p) => p.code === "month_count_not_integer"), []);
    assert.doesNotThrow(() => computeAll(deal));
    assert.equal(validateSchema(deal), true, JSON.stringify(validateSchema.errors));
  });
}

test("downtimeMonths 4.5 no longer computes a value with the new-tenant lease dropped (#93)", () => {
  const d4 = load("multi-tenant-infill");
  d4.marketAssumptions.leasingProfiles.small_bay.downtimeMonths = 4;
  assert.equal(computeAll(d4).dcf.indicatedValue, 23266422); // 23261380 before L-200 (MG) recovered its share of the fee (#121)
  const d45 = load("multi-tenant-infill");
  d45.marketAssumptions.leasingProfiles.small_bay.downtimeMonths = 4.5;
  assert.deepEqual(codes(d45).filter((c) => c.startsWith("month_count")), [
    "month_count_not_integer /marketAssumptions/leasingProfiles/small_bay/downtimeMonths",
  ]);
  assert.throws(() => computeAll(d45), OreInputError);
});

test("descriptive month fields may hold a fraction", () => {
  const d = load("multi-tenant-infill");
  d.rentRoll.leases[2].options[0].noticeMonths = 4.5;
  assert.deepEqual(lint(d).filter((p) => p.severity === "error"), []);
  assert.doesNotThrow(() => computeAll(d));
  assert.equal(validateSchema(d), true);
});

test("every whole-month field is typed integer in the schema", () => {
  // Resolve each path through the schema files, following $ref, and check the leaf type.
  const resolveRef = (ref, file) => {
    const [f, frag] = ref.split("#");
    const target = f ? f : file;
    let node = schemas[target];
    for (const seg of (frag ?? "").split("/").filter(Boolean)) node = node[seg];
    return { node, file: target };
  };
  const deref = (node, file) => {
    while (node?.$ref) ({ node, file } = resolveRef(node.$ref, file));
    return { node, file };
  };
  const rootFiles = { rentRoll: "rentRoll.schema.json", marketAssumptions: "marketAssumptions.schema.json", valuation: "valuation.schema.json", debt: "debt.schema.json" };
  for (const path of WHOLE_MONTH_FIELDS) {
    let file = rootFiles[path[0]];
    let node = schemas[file];
    for (const seg of path.slice(1)) {
      ({ node, file } = deref(node, file));
      if (seg === "*") node = node.items;
      else if (seg === "{}") node = node.additionalProperties;
      else node = node.properties[seg];
      assert.ok(node, `${path.join(".")}: no schema node at ${seg}`);
    }
    ({ node } = deref(node, file));
    assert.equal(node.type, "integer", path.join("."));
  }
});

test("no shipped example has a fractional month count", () => {
  for (const f of readdirSync(examplesDir).filter((f) => f.endsWith(".ore"))) {
    const deal = JSON.parse(readFileSync(join(examplesDir, f), "utf8"));
    assert.deepEqual(codes(deal).filter((c) => c.startsWith("month_count")), [], f);
  }
});

// ---------------------------------------------------------------- input size

test("rolloverWorkUnits follows the formula in spec/validation.md", () => {
  const d = load("multi-tenant-infill"); // 3 leases, 1 vacant suite, 48-month term, 7-year hold
  // horizon 84 + 36 = 120; ceil(120 / 48)^2 = 9
  assert.equal(rolloverWorkUnits(d), 4 * 120 * 9);
  d.marketAssumptions.leasingProfiles.small_bay.termMonths = 12; // ceil(120/12)^2 = 100
  assert.equal(rolloverWorkUnits(d), 4 * 120 * 100);
  d.marketAssumptions.leasingProfiles.small_bay.termMonths = 6; // ceil(120/6)^2 = 400, capped at the horizon
  assert.equal(rolloverWorkUnits(d), 4 * 120 * 120);
  d.marketAssumptions.leasingProfiles.small_bay.termMonths = 12;
  delete d.valuation.dcf.holdPeriodYears;
  d.valuation.dcf.holdPeriodMonths = 6; // horizon floor 48; ceil(48/12)^2 = 16
  assert.equal(rolloverWorkUnits(d), 4 * 48 * 16);
  delete d.marketAssumptions; // no profiles: no rollover tree
  assert.equal(rolloverWorkUnits(d), 4 * 48);
  delete d.valuation.dcf; // no DCF: a 12-month hold, horizon 48
  assert.equal(rolloverWorkUnits(d), 4 * 48);
  for (const junk of [null, 7, "x", [], {}, { rentRoll: { leases: "no" } }]) assert.equal(rolloverWorkUnits(junk), 0);
});

// n spaces, a 12-month market term and a 30-year hold: n x 396 x 396 units.
function sized(n, renewalProbabilityPercent = 100) {
  const d = load("single-tenant-nnn");
  const p = d.marketAssumptions.leasingProfiles.warehouse;
  p.termMonths = 12;
  p.renewalProbabilityPercent = renewalProbabilityPercent;
  d.valuation.dcf.holdPeriodYears = 30;
  d.rentRoll.vacantSuites = Array.from({ length: n - 1 }, (_, i) => ({ suite: `V-${i + 1}`, sf: 100 }));
  d.property.physical.buildingSF += (n - 1) * 100;
  return d;
}

test("lint warns above the line, not at or below it", () => {
  const per = 396 * 396;
  const above = Math.floor(INPUT_SIZE_WARNING_UNITS / per) + 1;
  assert.ok(rolloverWorkUnits(sized(above)) > INPUT_SIZE_WARNING_UNITS);
  assert.ok(rolloverWorkUnits(sized(above - 1)) <= INPUT_SIZE_WARNING_UNITS);
  assert.deepEqual(lint(sized(above)).filter((p) => p.code === "input_size_large").map((p) => [p.severity, p.path]), [["warning", "/rentRoll/leases"]]);
  assert.deepEqual(lint(sized(above - 1)).filter((p) => p.code === "input_size_large"), []);
  assert.deepEqual(lint(sized(above)).filter((p) => p.severity === "error"), [], "a large file stays valid");
});

test("the engine still computes a large file and carries the same warning", () => {
  const out = computeAll(sized(100));
  assert.ok(out.warnings.some((w) => w.code === "input_size_large"));
  assert.ok(Number.isFinite(out.dcf.indicatedValue));
  assert.ok(!computeAll(load("single-tenant-nnn")).warnings.some((w) => w.code === "input_size_large"));
});

test("no shipped example is near the warning line", () => {
  for (const f of readdirSync(examplesDir).filter((f) => f.endsWith(".ore"))) {
    const deal = JSON.parse(readFileSync(join(examplesDir, f), "utf8"));
    assert.ok(rolloverWorkUnits(deal) < INPUT_SIZE_WARNING_UNITS / 10, f);
  }
});

test("the browser demo refuses above its limit before running the engine", () => {
  const html = readFileSync(join(root, "demo", "index.html"), "utf8");
  const m = html.match(/const DEMO_SIZE_LIMIT_UNITS = ([\d_]+);/);
  assert.ok(m, "demo/index.html defines DEMO_SIZE_LIMIT_UNITS");
  assert.equal(Number(m[1].replace(/_/g, "")), 40_000_000, "spec/validation.md documents 40 million");
  const guard = html.indexOf("units > DEMO_SIZE_LIMIT_UNITS");
  const compute = html.indexOf("computeAll(entry.deal)");
  assert.ok(guard > 0 && guard < compute, "the size guard runs before computeAll");
});
