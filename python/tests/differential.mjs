#!/usr/bin/env node
// Cross-engine parity. Runs the TypeScript and Python engines on
//   (a) every valid .ore file under examples/, excel/fixtures/ and engine/golden/
//       (invalid fixtures are skipped), plus two portfolios: the examples, and the
//       fixtures with the golden branch files; then
//   (b) seeded variations of the examples and branch files.
//
//   node python/tests/differential.mjs [--cases 600] [--seed 1] [--keep DIR]
//   npm run parity -- [--cases 600] [--seed 1]
//
// Strict: a case passes only when the Python output text is identical to the
// reference text and the lint results (code, severity, path and message) are
// identical. There is no numeric tolerance. A mismatch prints the case, the JSON
// path and both values. A case listed in python/tests/known_differences.json
// ([{ "case": "<label printed on a MISMATCH line>", "cause": "<named port gap>" }],
// empty today) is still compared, but is counted apart and never in the match figure.
//
// Only schema-valid variations are compared. A variation the reference engine
// throws on is skipped, since there is no output to match. The generator edits the
// scalars of every module and also adds, removes and clones leases, expense items,
// leasing profiles, vacant suites, debt, dcf, directCap and reconciliation, and varies
// buildingSF, dates, base rent, expense amounts, hold, debt terms, binding caps and
// free rent that ends at the horizon. Fractional downtimeMonths and freeRentMonths are
// left out: the port raises OreInputError on them (documented divergence, issue #93).

import { readFileSync, readdirSync, writeFileSync, mkdtempSync, rmSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import { spawnSync } from "node:child_process";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { computeAll, computePortfolio, lint } from "../../engine/dist/index.js";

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

const oreFiles = (dir) => readdirSync(join(root, dir), { withFileTypes: true })
  .sort((a, b) => (a.name < b.name ? -1 : 1))
  .flatMap((e) => e.isDirectory() ? oreFiles(`${dir}/${e.name}`)
    : e.name.endsWith(".ore") ? [`${dir}/${e.name}`] : []);
const allFiles = ["examples", "excel/fixtures", "engine/golden"].flatMap(oreFiles)
  .map((label) => ({ label, deal: JSON.parse(readFileSync(join(root, label), "utf8")) }));
const portfolioOf = (dirs) => allFiles
  .filter((b) => dirs.some((d) => b.label.startsWith(`${d}/`)) && !b.label.includes("/invalid/") && valid(structuredClone(b.deal)))
  .map((b) => ({ label: b.label.split("/").pop().replace(/\.ore$/, ""), deal: b.deal }));

// the variations start from these files (the order fixes the stream for a seed)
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

// ---- structure-level and value-level mutations -------------------------------------------
// These add, remove and clone whole parts of the deal and vary the values the scalar
// mutations above never touch. Fractional downtimeMonths and freeRentMonths stay out on
// purpose: the port raises OreInputError there (a documented divergence, upstream issue #93).
let serial = 0;
const fresh = (prefix) => `${prefix}-X${++serial}`;
const UNITS = ["per_sf_per_month", "per_sf_per_year", "total_per_month", "total_per_year"];
const ymd = (y, m, d) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
const startOf = (d) => d.valuation?.analysisStartDate ?? d.rentRoll.asOfDate;
const holdOf = (d) => {
  const dcf = d.valuation?.dcf;
  return dcf ? (dcf.holdPeriodMonths ?? dcf.holdPeriodYears * 12) : 12;
};
// the last day of the month that is `n` months after the analysis start month
const monthEnd = (d, n) => {
  const [y, m] = startOf(d).split("-").map(Number);
  const k = y * 12 + (m - 1) + n;
  const yy = Math.floor(k / 12), mm = (k % 12) + 1;
  return ymd(yy, mm, new Date(Date.UTC(yy, mm, 0)).getUTCDate());
};
const rescaleSF = (d, target) => {
  const old = d.property.physical.buildingSF;
  const f = target / old;
  d.property.physical.buildingSF = target;
  for (const l of d.rentRoll.leases) l.leasedSF = Math.max(1, Math.round(l.leasedSF * f));
  for (const v of d.rentRoll.vacantSuites ?? []) v.sf = Math.max(1, Math.round(v.sf * f));
};
const structureMutations = [
  (d) => { const l = pick(d.rentRoll.leases); if (!l) return; const c = structuredClone(l); c.leaseId = fresh("L"); c.suite = c.leaseId; c.leasedSF = Math.max(1, Math.round(l.leasedSF / 2)); d.rentRoll.leases.push(c); },
  (d) => { if (d.rentRoll.leases.length > 0) d.rentRoll.leases.splice(int(0, d.rentRoll.leases.length - 1), 1); },
  (d) => { const items = (d.expenses ??= { items: [] }).items; const unit = pick(["per_sf_per_year", "total_per_year", "percent_of_egr"]); items.push({ expenseId: fresh("E"), name: "Added expense", category: pick(["cam", "repairs_maintenance", "utilities", "other", "administrative", "insurance"]), amount: unit === "percent_of_egr" ? pick([0.5, 1.5, 4]) : unit === "per_sf_per_year" ? pick([0.05, 0.4, 1.25]) : pick([1000, 36000, 250000]), amountUnit: unit, recoverable: chance(0.5), ...(chance(0.3) ? { belowTheLine: true } : {}) }); },
  (d) => { const items = d.expenses?.items; if (items && items.length > 0) items.splice(int(0, items.length - 1), 1); },
  (d) => { // add a leasing profile and remap some space types to it
    const m = d.marketAssumptions; if (!m?.leasingProfiles) return;
    const src = pick(Object.values(m.leasingProfiles)); if (!src) return;
    const p = structuredClone(src); p.marketRent = { amount: pick([0.35, 0.8, 1.6, 9, 14]), unit: pick(["per_sf_per_month", "per_sf_per_year"]) }; p.termMonths = pick([12, 36, 84]);
    if (chance(0.3)) p.rolloverProfile = Object.keys(m.leasingProfiles)[0];
    m.leasingProfiles.added_profile = p;
    for (const sp of [...d.rentRoll.leases, ...(d.rentRoll.vacantSuites ?? [])]) if (chance(0.5)) sp.spaceType = "added_profile";
  },
  (d) => { // remove a leasing profile (never the last) and remap its users
    const m = d.marketAssumptions; const keys = Object.keys(m?.leasingProfiles ?? {}); if (keys.length < 2) return;
    const gone = pick(keys); delete m.leasingProfiles[gone];
    for (const p of Object.values(m.leasingProfiles)) if (p.rolloverProfile === gone) delete p.rolloverProfile;
    const rest = Object.keys(m.leasingProfiles);
    for (const sp of [...d.rentRoll.leases, ...(d.rentRoll.vacantSuites ?? [])]) if (sp.spaceType === gone) set(sp, "spaceType", pick([undefined, rest[0]]));
  },
  (d) => { const sf = d.property.physical.buildingSF; d.rentRoll.vacantSuites = pick([undefined, [], [{ suite: fresh("V"), sf: Math.max(1, Math.round(sf * pick([0.01, 0.1, 0.3]))), spaceType: pick(Object.keys(d.marketAssumptions?.leasingProfiles ?? { x: 1 })) }]]); if (d.rentRoll.vacantSuites === undefined) delete d.rentRoll.vacantSuites; },
  (d) => { if (!d.valuation) return; delete d.valuation.dcf; d.valuation.methods = (d.valuation.methods ?? []).filter((m) => m !== "dcf"); if (d.valuation.methods.length === 0) d.valuation.methods = ["direct_cap"]; if (!d.valuation.directCap) d.valuation.directCap = { capRatePercent: 6, noiBasis: "year1" }; },
  (d) => { if (!d.valuation) return; delete d.valuation.directCap; d.valuation.methods = (d.valuation.methods ?? []).filter((m) => m !== "direct_cap"); if (d.valuation.methods.length === 0) d.valuation.methods = ["dcf"]; },
  (d) => { if (d.valuation) set(d.valuation, "reconciliation", pick([undefined, { concludedValue: pick([5000000, 21000000]) }, { concludedValue: 12000000, primaryMethod: pick(["dcf", "direct_cap"]) }])); },
  (d) => { rescaleSF(d, pick([78400, 5e6, 100000])); },
  (d) => { // shift the dates together or apart
    const day = pick(["01", "15", "28"]); const a = `${int(2024, 2036)}-${String(int(1, 12)).padStart(2, "0")}-${day}`;
    if (d.valuation) d.valuation.analysisStartDate = a;
    d.rentRoll.asOfDate = chance(0.7) ? a : date();
    if (d.marketAssumptions) d.marketAssumptions.asOfDate = a;
  },
  (d) => { // base rent: unit, amount and steps
    const l = pick(d.rentRoll.leases); if (!l) return;
    const unit = pick(UNITS); const scale = { per_sf_per_month: 1, per_sf_per_year: 12, total_per_month: l.leasedSF, total_per_year: 12 * l.leasedSF }[unit];
    const steps = int(1, 4); const [y] = l.commencementDate.split("-").map(Number);
    l.baseRent = { unit, schedule: Array.from({ length: steps }, (_, i) => ({ startDate: ymd(Math.min(y + i, 2060), int(1, 12), pick(["01", "15"])), amount: Math.round(pick([0.4, 0.95, 1.3, 2.2]) * scale * 100) / 100 })).sort((a, b) => a.startDate.localeCompare(b.startDate)) };
  },
  (d) => { // expense amount and unit
    const i = pick(d.expenses?.items ?? []); if (!i) return;
    const unit = pick(["per_sf_per_year", "total_per_year", "percent_of_egr"]); i.amountUnit = unit;
    i.amount = unit === "percent_of_egr" ? pick([0.5, 2, 5]) : unit === "per_sf_per_year" ? pick([0.02, 0.45, 2]) : pick([500, 48000, 400000]);
    if (unit !== "percent_of_egr") delete i.percentOf;
  },
  (d) => { const dcf = d.valuation?.dcf; if (!dcf) return; delete dcf.holdPeriodYears; dcf.holdPeriodMonths = int(1, 360); },
  (d) => { // debt grid
    const term = pick([6, 12, 60, 84, 120, 360]); const debt = { interestRatePercent: pick([0, 0.5, 4.25, 7, 12]), termMonths: term };
    if (chance(0.5)) debt.loanAmount = pick([500000, 4000000, 40000000]); else debt.ltvPercent = pick([0, 30, 65, 100]);
    if (chance(0.7)) debt.amortizationMonths = pick([1, 60, 240, 360, 480]);
    if (chance(0.5)) debt.interestOnlyMonths = int(0, term + 6);
    if (chance(0.3)) debt.originationFeePercent = pick([0, 0.5, 2]);
    if (chance(0.3)) debt.fundingDate = date();
    d.debt = debt;
  },
  (d) => { delete d.debt; },
  (d) => { // caps that bind from year 2 on: fast-growing controllable costs against a low cap
    const growth = pick([6, 9, 14]);
    for (const i of d.expenses?.items ?? []) if (i.amountUnit !== "percent_of_egr" && chance(0.7)) { i.growthOverridePercent = growth; i.recoverable = true; i.controllable = true; }
    for (const l of d.rentRoll.leases) if (chance(0.7)) { l.reimbursement = { ...(l.reimbursement ?? {}), structure: pick(["nnn", "nn"]), expenseCap: { capPercent: pick([0, 0.5, 2]), basis: pick(["non_cumulative", "cumulative", "cumulative_compounded"]), ...(chance(0.3) ? { baseYearControllableAmount: pick([20000, 150000]) } : {}) } }; }
    if (d.valuation?.dcf) { delete d.valuation.dcf.holdPeriodMonths; d.valuation.dcf.holdPeriodYears = int(3, 10); }
  },
  (d) => { // free rent that ends at, just before and just after the horizon
    const l = pick(d.rentRoll.leases); if (!l) return;
    const h = Math.max(holdOf(d) + 36, 48); const end = monthEnd(d, h - 1 + pick([-1, 0, 0, 1]));
    l.freeRent = [{ startDate: monthEnd(d, h - 1 - int(1, 6)).slice(0, 8) + "01", endDate: end, percentAbated: pick([50, 100]), abatesReimbursements: chance(0.5) }];
    if (chance(0.5)) { l.expirationDate = monthEnd(d, h - 1 + pick([-2, 0, 1, 12])); if (l.expirationDate <= l.commencementDate) l.expirationDate = monthEnd(d, h + 6); }
  },
];
mutations.splice(mutations.length - 1, 0, ...structureMutations);
const removeModule = mutations[mutations.length - 1];

const cases = [];
const run = (label, kind, input, lintIt) => {
  const clean = JSON.parse(JSON.stringify(input));
  let out;
  try {
    out = JSON.stringify(kind === "portfolio" ? computePortfolio(clean) : computeAll(clean), null, 2);
  } catch {
    return false; // the reference has no output to match
  }
  const issues = lintIt ? lint(clean).map((p) => [p.code, p.severity, p.path ?? null, p.message]) : null;
  cases.push({ label, kind, deal: clean, out, issues });
  return true;
};
let files = 0;
for (const b of allFiles) {
  if (valid(structuredClone(b.deal)) && run(b.label, "deal", b.deal, true)) files++;
}
let portfolios = 0;
if (run("portfolio of examples/", "portfolio", portfolioOf(["examples"]), false)) portfolios++;
if (run("portfolio of excel/fixtures/ + engine/golden/branches/", "portfolio", portfolioOf(["excel/fixtures", "engine/golden/branches"]), false)) portfolios++;
const fixed = cases.length;
let tried = 0;
while (cases.length - fixed < wanted && tried < wanted * 20) {
  tried++;
  const deal = structuredClone(pick(bases));
  for (let i = int(1, 6); i > 0; i--) {
    // the last mutation removes a whole module: keep it rare
    const m = chance(0.03) ? removeModule : pick(mutations.slice(0, -1));
    m(deal);
  }
  const clean = JSON.parse(JSON.stringify(deal));
  if (!valid(clean)) continue;
  run(`generated #${cases.length - fixed}`, "deal", clean, true);
}

const keep = arg("--keep", null);
const work = keep ?? mkdtempSync(join(tmpdir(), "ore-diff-"));
mkdirSync(work, { recursive: true });
const casesPath = join(work, "cases.json");
writeFileSync(casesPath, JSON.stringify(cases));

const runner = `
import json, sys
sys.path.insert(0, sys.argv[2])
from ore_format import compute_all, compute_portfolio, lint, to_json
cases = json.load(open(sys.argv[1], encoding="utf-8"))
known = {k["case"]: k for k in json.load(open(sys.argv[3], encoding="utf-8"))}

def diff(a, b, path, out):
    """a = python, b = reference; exact. Appends (path, python value, reference value)."""
    if len(out) >= 5:
        return
    if isinstance(a, dict) and isinstance(b, dict):
        if list(a) != list(b):
            out.append((path + " (keys)", list(a), list(b)))
            return
        for k in a:
            diff(a[k], b[k], f"{path}.{k}" if path else k, out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append((path + " (length)", len(a), len(b)))
            return
        for n, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{n}]", out)
    elif type(a) is not type(b) or a != b:
        out.append((path, a, b))

bad, matches, allowlisted = [], 0, 0
for case in cases:
    label = case["label"]
    found = []
    try:
        if case["kind"] == "portfolio":
            got, issues = to_json(compute_portfolio(case["deal"])), None
        else:
            got = to_json(compute_all(case["deal"]))
            issues = [[p["code"], p["severity"], p.get("path"), p.get("message")] for p in lint(case["deal"])]
        if issues != case["issues"]:
            if isinstance(issues, list) and isinstance(case["issues"], list):
                for n in range(max(len(issues), len(case["issues"]))):
                    x = issues[n] if n < len(issues) else None
                    y = case["issues"][n] if n < len(case["issues"]) else None
                    if x != y:
                        found.append((f"lint[{n}] (code, severity, path, message)", x, y))
                        break
            else:
                found.append(("lint", issues, case["issues"]))
        if got != case["out"]:
            before = len(found)
            diff(json.loads(got), json.loads(case["out"]), "", found)
            if len(found) == before:
                found.append(("output text", "differs", "reference text (same values, different text)"))
    except Exception as error:
        found.append(("python raised", f"{type(error).__name__}: {error}", "no error"))
    if not found:
        matches += 1
    elif label in known:
        allowlisted += 1
    else:
        bad.append((label, found))
for label, found in bad[:15]:
    print(f"MISMATCH {label}")
    for path, a, b in found:
        print(f"    {path}: python {json.dumps(a)[:400]} | typescript {json.dumps(b)[:400]}")
print(f"{matches} of {len(cases)} cases match; {allowlisted} allowlisted (known differences, not counted as matches); {len(bad)} mismatches")
sys.exit(1 if bad else 0)
`;
const python = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const pySrc = arg("--python-src", join(root, "python", "src")); // a copy, to test that a planted bug fails
const result = spawnSync(python, ["-c", runner, casesPath, pySrc, join(here, "known_differences.json")], { stdio: "inherit" });
if (!keep) rmSync(work, { recursive: true, force: true });
const generated = cases.length - fixed;
console.log(`${files} files, ${portfolios} portfolios, ${generated} generated variations (seed ${arg("--seed", 1)}, ${tried} tried)`);
if (generated < wanted) console.error(`only ${generated} valid generated cases of ${wanted} requested`);
process.exit(result.status === 0 && generated === wanted ? 0 : 1);
