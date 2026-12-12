#!/usr/bin/env node
// Runs the TypeScript and Python engines on seeded variations of every example
// and branch file, and requires the same output text and the same lint results.
//
//   node python/tests/differential.mjs [--cases 600] [--seed 1] [--keep DIR]
//
// Only schema-valid variations are compared. A variation the reference engine
// throws on is skipped, since there is no output to match.

import { readFileSync, readdirSync, writeFileSync, mkdtempSync, rmSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import { spawnSync } from "node:child_process";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { computeAll, lint } from "../../engine/dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const arg = (name, fallback) => {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : fallback;
};
const wanted = Number(arg("--cases", 600));
let state = Number(arg("--seed", 1)) >>> 0;
const rand = () => { // mulberry32
  state = (state + 0x6d2b79f5) >>> 0;
  let t = state;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const int = (a, b) => a + Math.floor(rand() * (b - a + 1));
const pick = (list) => list[Math.floor(rand() * list.length)];
const chance = (p) => rand() < p;

const ajv = new Ajv2020({ allErrors: false });
addFormats(ajv);
const schemaDir = join(root, "spec", "schema");
for (const f of readdirSync(schemaDir)) ajv.addSchema(JSON.parse(readFileSync(join(schemaDir, f), "utf8")));
const valid = ajv.getSchema("https://oreformat.org/schema/0.1.0/ore.schema.json");

const bases = ["examples", "excel/fixtures", "engine/golden/branches"].flatMap((dir) =>
  readdirSync(join(root, dir)).filter((f) => f.endsWith(".ore")).sort()
    .map((f) => JSON.parse(readFileSync(join(root, dir, f), "utf8"))));

const date = () => `${int(2024, 2038)}-${String(int(1, 12)).padStart(2, "0")}-${pick(["01", "15", "28"])}`;
const percent = () => pick([0, 0.5, 1, 2.5, 3, 5, 6.25, 7, 12.5, 33.3, 50, 99, 100]);
const escalation = () => pick([
  undefined,
  { type: "none" },
  { type: "fixed_percent", rate: percent() / 10, frequencyMonths: pick([6, 12, 24, 60]) },
  { type: "fixed_amount", amount: pick([0.02, 0.1, 500]), frequencyMonths: pick([12, 30]) },
  { type: "cpi", cpiFloorPercent: pick([1, 2]), cpiCapPercent: pick([3, 5]) },
]);
const growth = () => pick([0, 2, 3.25, -1.5, [{ fromYear: 1, annualPercent: 4 }, { fromYear: 3, annualPercent: 2.5 }]]);
const set = (o, k, v) => { if (v === undefined) delete o[k]; else o[k] = v; };

// Each mutation edits one part of the deal. Invalid results are filtered by the schema.
const mutations = [
  (d) => { const l = pick(d.rentRoll.leases); if (l) l.expirationDate = date(); },
  (d) => { const l = pick(d.rentRoll.leases); if (l) l.commencementDate = date(); },
  (d) => { const l = pick(d.rentRoll.leases); if (l) set(l, "escalation", escalation()); },
  (d) => {
    const l = pick(d.rentRoll.leases);
    if (!l) return;
    l.reimbursement = { structure: pick(["nnn", "nn", "mg", "gross"]) };
    const r = l.reimbursement;
    const ids = (d.expenses?.items ?? []).map((i) => i.expenseId);
    if (chance(0.3)) r.proRataSharePercent = pick([1, 25, 62.5, 100]);
    if (chance(0.3)) r.adminFeePercent = percent();
    if (chance(0.3) && ids.length) r.excludedExpenses = [pick(ids)];
    if (chance(0.4)) r.expenseCap = { capPercent: percent(), basis: pick(["non_cumulative", "cumulative", "cumulative_compounded"]) };
    if (r.structure === "mg") set(r, pick(["baseYear", "expenseStopPerSF", "baseYearExpenseAmount"]), pick([2023, 2026, 4, 25000]));
  },
  (d) => { const l = pick(d.rentRoll.leases); if (l) set(l, "options", pick([undefined, [{ type: "renewal", rentBasis: pick(["market", "fixed", "percent_of_market"]), fixedRent: pick([0.5, 9, 4000]), percentOfMarket: pick([80, 95, 110]), renewalTermMonths: int(1, 120), renewalCount: int(1, 3) }]])); },
  (d) => { const l = pick(d.rentRoll.leases); if (l) set(l, "freeRent", pick([undefined, [{ startDate: date(), endDate: date(), percentAbated: percent(), abatesReimbursements: chance(0.5) }]])); },
  (d) => { const l = pick(d.rentRoll.leases); if (l) { set(l, "tenantImprovements", pick([undefined, { totalAmount: 50000 }, { amountPerSF: 7.5, fundingDate: date() }])); set(l, "leasingCommissions", pick([undefined, { totalAmount: 20000 }, { amountPerSF: 1.25 }, { percentOfTotalRent: percent() }])); } },
  (d) => { const l = pick(d.rentRoll.leases); if (l) l.leasedSF = int(1, 400) * 250; },
  (d) => { for (const p of Object.values(d.marketAssumptions?.leasingProfiles ?? {})) { if (chance(0.5)) continue; p.termMonths = pick([1, 6, 12, 37, 60, 120]); p.downtimeMonths = int(0, 18); p.renewalProbabilityPercent = percent(); set(p, "escalation", escalation()); set(p, "reimbursementStructure", pick([undefined, "nnn", "nn", "mg", "gross"])); } },
  (d) => { const m = d.marketAssumptions; if (!m) return; m.generalVacancyPercent = percent(); m.creditLossPercent = percent() / 10; },
  (d) => { const g = d.marketAssumptions?.growth; if (!g) return; g.marketRent = growth(); g.expenses = growth(); set(g, "cpi", pick([undefined, 3, growth()])); },
  (d) => { const i = pick(d.expenses?.items ?? []); if (!i) return; i.recoverable = chance(0.6); set(i, "belowTheLine", pick([undefined, true])); set(i, "controllable", pick([undefined, true, false])); if (i.amountUnit === "percent_of_egr") set(i, "percentOf", pick([undefined, "egr", "scheduled_rent", "scheduled_total"])); else set(i, "growthOverridePercent", pick([undefined, 0, 6])); },
  (d) => { d.valuation && set(d.valuation, "taxReassessment", pick([undefined, {}, { effectiveTaxRatePercent: 1.12, reassessAtReversion: chance(0.5), reassessOnAcquisition: chance(0.5) }])); },
  (d) => { d.valuation && set(d.valuation, "interestAppraised", pick([undefined, "fee_simple", "leased_fee"])); },
  (d) => { const dcf = d.valuation?.dcf; if (!dcf) return; delete dcf.holdPeriodYears; dcf.holdPeriodMonths = pick([1, 7, 12, 30, 60, 121, 180, 360]); set(dcf, "discountTiming", pick([undefined, "monthly", "annual"])); set(dcf, "periodConvention", pick([undefined, "end", "mid"])); dcf.discountRatePercent = pick([0.25, 1, 6.5, 8, 14]); set(dcf, "reversionDiscountRatePercent", pick([undefined, 7.75])); },
  (d) => { const dcf = d.valuation?.dcf; if (!dcf) return; const method = pick(["direct_cap", "exit_price_psf", "fixed_value", "grown_purchase_price"]); dcf.terminalValue = { method, ...({ direct_cap: { capRatePercent: pick([0.5, 5.25, 7]), noiBasis: pick(["forward_year", "trailing_year", "stabilized_at_market"]), deductBelowTheLineItems: chance(0.5) }, exit_price_psf: { exitPricePerSF: 215 }, fixed_value: { fixedValue: 9000000 }, grown_purchase_price: { annualAppreciationPercent: 3 } })[method], sellingCostsPercent: percent() / 10, deductUnfundedObligations: chance(0.5) }; },
  (d) => { if (!d.valuation) return; const ids = (d.expenses?.items ?? []).map((i) => i.expenseId); const dc = { capRatePercent: pick([4.5, 6, 8.25]), noiBasis: pick(["year1", "in_place", "stabilized_at_market", "trailing12", "custom"]), customNOI: 450000 }; if (chance(0.4)) dc.applyGeneralVacancy = false; if (chance(0.4)) dc.deductBelowTheLineItems = true; if (chance(0.3) && ids.length) dc.excludeExpenseIds = [pick(ids)]; if (chance(0.3)) dc.markToMarket = { discountRatePercent: percent() }; if (chance(0.4)) dc.nearTermAdjustments = { periodMonths: int(1, 36), ...(chance(0.5) ? { discountRatePercent: 7 } : {}), includeTI: chance(0.7) }; if (chance(0.3)) dc.adjustments = [{ name: "Roof", type: pick(["deduction", "addition"]), amount: 125000 }]; d.valuation.directCap = dc; },
  (d) => { set(d, "debt", pick([undefined, { loanAmount: 4000000, interestRatePercent: pick([0, 0.001, 5.85, 9]), termMonths: pick([12, 60, 120]), amortizationMonths: pick([1, 120, 360]), interestOnlyMonths: int(0, 36), originationFeePercent: 1, fundingDate: date() }, { ltvPercent: 60, interestRatePercent: 6.5, termMonths: 84 }])); },
  (d) => { d.valuation && set(d.valuation, "purchasePrice", pick([undefined, 1000, 5400000, 25000000])); },
  (d) => { const keys = Object.keys(d.marketAssumptions?.leasingProfiles ?? {}); const sp = pick([...d.rentRoll.leases, ...(d.rentRoll.vacantSuites ?? [])]); if (sp) set(sp, "spaceType", pick([undefined, "unmapped", ...keys])); },
  (d) => { set(d, pick(["marketAssumptions", "valuation", "expenses"]), undefined); },
];

const cases = [];
let tried = 0;
while (cases.length < wanted && tried < wanted * 20) {
  tried++;
  const deal = structuredClone(pick(bases));
  for (let i = int(1, 6); i > 0; i--) {
    // the last mutation removes a whole module: keep it rare
    const m = chance(0.03) ? mutations[mutations.length - 1] : pick(mutations.slice(0, -1));
    m(deal);
  }
  const clean = JSON.parse(JSON.stringify(deal));
  if (!valid(clean)) continue;
  let out;
  try {
    out = JSON.stringify(computeAll(clean), null, 2);
  } catch {
    continue;
  }
  const issues = lint(clean).map((p) => [p.code, p.severity, p.path ?? null]);
  cases.push({ deal: clean, out, issues });
}

const keep = arg("--keep", null);
const work = keep ?? mkdtempSync(join(tmpdir(), "ore-diff-"));
mkdirSync(work, { recursive: true });
const casesPath = join(work, "cases.json");
writeFileSync(casesPath, JSON.stringify(cases));

const runner = `
import json, sys
sys.path.insert(0, sys.argv[2])
from ore_format import compute_all, lint, to_json
cases = json.load(open(sys.argv[1], encoding="utf-8"))
bad = []
for n, case in enumerate(cases):
    try:
        got = to_json(compute_all(case["deal"]))
        issues = [[p["code"], p["severity"], p.get("path")] for p in lint(case["deal"])]
    except Exception as error:
        bad.append((n, f"raised {type(error).__name__}: {error}"))
        continue
    if got != case["out"]:
        a, b = got.split("\\n"), case["out"].split("\\n")
        i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        bad.append((n, f"line {i + 1}: python {a[i:i+1]} reference {b[i:i+1]}"))
    elif issues != case["issues"]:
        bad.append((n, f"lint: python {issues} reference {case['issues']}"))
for n, why in bad[:15]:
    print(f"case {n}: {why}")
print(f"{len(cases) - len(bad)} of {len(cases)} cases match")
sys.exit(1 if bad else 0)
`;
const python = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const run = spawnSync(python, ["-c", runner, casesPath, join(root, "python", "src")], { stdio: "inherit" });
if (!keep) rmSync(work, { recursive: true, force: true });
console.log(`seed ${arg("--seed", 1)}, ${tried} variations tried`);
if (cases.length < wanted) console.error(`only ${cases.length} valid cases of ${wanted} requested`);
process.exit(run.status === 0 && cases.length === wanted ? 0 : 1);
