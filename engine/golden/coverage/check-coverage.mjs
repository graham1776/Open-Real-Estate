#!/usr/bin/env node
// Independent hand calculations for the coverage fixtures in this folder.
//   node engine/golden/coverage/check-coverage.mjs
//
// The locked goldens (*.golden.json, written by `npm run golden:update`) pin whatever the
// engine prints. This script is what says those numbers are right: each case below works
// the expected figures out here from the fixture's stated inputs, with closed arithmetic
// and no engine code, then compares them with the engine to the whole dollar.
//
// Paths covered (no file under examples/ reaches them):
//   mg-stop-and-base-year      reimbursement.expenseStopPerSF; reimbursement.baseYear without
//                              baseYearExpenseAmount (the engine deflates current expenses)
//   expense-cap-*              expenseCap.basis non_cumulative and cumulative (and
//                              cumulative_compounded, whose only example never binds)
//   dcf-timing-*               discountTiming "annual", periodConvention "mid", on both timings
//   tax-reassessment-direct-   taxReassessment.expenseId with a stated rate, and the tax bill
//     charges                  split into a reassessed ad valorem line and direct charges that
//                              are not (the Prop 13 pattern in the data dictionary)
//   mg-base-year-tax-reassessment  an estimated MG base year with valuation.taxReassessment on (#120)
//   mg-percent-fee             MG leases recovering a percent-of-EGR management fee (#121)

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { computeAll } from "../../dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const load = (name) => computeAll(JSON.parse(readFileSync(join(here, name + ".ore"), "utf8")));

let failures = 0;
function check(label, got, want) {
  if (Math.abs(got - want) <= 1) { console.log(`PASS  ${label}: ${got} (hand ${Math.round(want)})`); return; }
  failures++;
  console.error(`FAIL  ${label}: engine ${got}, hand calculation ${Math.round(want)}`);
}

// ---- 1. MG expense stop and estimated base year ---------------------------------------
// Building 10,000 SF. Recoverable expenses E(y) = 100,000 x 1.05^(y-1) (CAM 60,000 + taxes 40,000, both +5%/yr).
//  A: 4,000 SF = 40% share, stop $5.00/SF on its own 4,000 SF = $20,000, restated at building level
//     as 20,000 / 0.40 = $50,000/yr. Recovery = 0.40 x max(0, E - 50,000).
//  B: 4,000 SF = 40% share, baseYear 2028, analysis start 2030, so the base is today's
//     expenses deflated two years at 5%: 100,000 / 1.05^2 = 90,702.95. Recovery = 0.40 x max(0, E - base).
//  C: 2,000 SF gross, no recovery. Rent is $10,000/month = $120,000/yr, no vacancy, no growth.
//  NOI = 120,000 + recoveries - E.
{
  const r = load("mg-stop-and-base-year");
  const baseB = 100000 / 1.05 ** 2;
  for (let y = 1; y <= 5; y++) {
    const E = 100000 * 1.05 ** (y - 1);
    const rec = 0.4 * Math.max(0, E - 50000) + 0.4 * Math.max(0, E - baseB);
    const row = r.cashFlows.annual[y - 1];
    check(`mg year ${y} recoveries`, row.expenseRecoveries, rec);
    check(`mg year ${y} NOI`, row.noi, 120000 + rec - E);
  }
  check("mg direct cap (year-1 NOI / 6%)", r.directCap.indicatedValue, (120000 + 0.4 * 50000 + 0.4 * (100000 - baseB) - 100000) / 0.06);
}

// ---- 2. Expense-cap bases -----------------------------------------------------------------
// One NNN tenant, 100% share, rent $120,000/yr. Controllable CAM: 100,000 in year 1, then x1.10, x1.00, x1.10, x1.10
// into years 2..5 (growth curve steps 10, 0, 10 from year 1, 2, 3; a step applies on the
// next anniversary). Taxes 30,000 x 1.02^(y-1) are non-controllable and never capped. Cap 5%.
// The tenant is billed CAM up to the ceiling; the excess stays with the landlord, so
// recoveries = CAM + taxes - excess and NOI = 120,000 - excess (opex equals CAM + taxes).
//   cumulative:             ceiling(y) = 100,000 x (1 + 0.05 x (y-1))
//   cumulative_compounded:  ceiling(y) = 100,000 x 1.05^(y-1)
//   non_cumulative:         ceiling(y) = billed(y-1) x 1.05, billed(y) = min(CAM(y), ceiling(y)); ceiling(1) = 100,000
{
  const cam = [100000];
  for (const g of [10, 0, 10, 10]) cam.push(cam.at(-1) * (1 + g / 100));
  const hand = {
    cumulative: cam.map((_, i) => 100000 * (1 + 0.05 * i)),
    cumulative_compounded: cam.map((_, i) => 100000 * 1.05 ** i),
    non_cumulative: (() => {
      const ceil = []; let billed = 100000;
      cam.forEach((c, i) => { ceil.push(i === 0 ? 100000 : billed * 1.05); billed = Math.min(c, ceil[i]); });
      return ceil;
    })(),
  };
  for (const basis of Object.keys(hand)) {
    const r = load("expense-cap-" + basis.replaceAll("_", "-"));
    for (let y = 1; y <= 5; y++) {
      const tax = 30000 * 1.02 ** (y - 1);
      const excess = Math.max(0, cam[y - 1] - hand[basis][y - 1]);
      const row = r.cashFlows.annual[y - 1];
      check(`${basis} year ${y} recoveries`, row.expenseRecoveries, cam[y - 1] + tax - excess);
      check(`${basis} year ${y} NOI`, row.noi, 120000 - excess);
    }
  }
}

// ---- 3. Discount timing ---------------------------------------------------------------------
// NOI is $100,000 every year ($120,000 rent less $20,000 expenses), cash flow equals NOI (no TI, LC or
// below-the-line), 3-year hold, 8% discount rate, exit $1,300,000 gross and net, always discounted
// 3 years at 8%.
//   annual, end : sum over y = 1..3 of 100,000 / 1.08^y
//   annual, mid : sum over y = 1..3 of 100,000 / 1.08^(y - 0.5)
//   monthly, mid: sum over m = 1..36 of (100,000/12) / 1.08^((m - 0.5)/12)
{
  const pvTerm = 1300000 / 1.08 ** 3;
  const cases = {
    "dcf-timing-annual-end": [1, 2, 3].reduce((s, y) => s + 100000 / 1.08 ** y, 0),
    "dcf-timing-annual-mid": [1, 2, 3].reduce((s, y) => s + 100000 / 1.08 ** (y - 0.5), 0),
    "dcf-timing-monthly-mid": Array.from({ length: 36 }, (_, i) => i + 1).reduce((s, m) => s + 100000 / 12 / 1.08 ** ((m - 0.5) / 12), 0),
  };
  for (const [name, pvOp] of Object.entries(cases)) {
    const r = load(name);
    check(`${name} PV of operations`, r.dcf.pvOperating, pvOp);
    check(`${name} PV of exit`, r.dcf.pvTerminal, pvTerm);
    check(`${name} indicated value`, r.dcf.indicatedValue, pvOp + pvTerm);
  }
  // sensitivity grid follows the same timing: the 7% cell (the grid steps 7, 7.5, 8, 8.5, 9)
  // recomputed by hand for the annual end-of-period case
  const s = load("dcf-timing-annual-end").sensitivity;
  const row7 = s.discountRatesPercent.indexOf(7);
  const hand7 = [1, 2, 3].reduce((x, y) => x + 100000 / 1.07 ** y, 0) + 1300000 / 1.07 ** 3;
  check("dcf-timing-annual-end sensitivity at 7%", s.values[row7][0], hand7);
}

// ---- 4. Property-tax reassessment with direct charges (Prop 13 pattern) ---------------------
// Gross lease, so taxes land in NOI. Rent 1,500,000 x 1.04^(y-1). Price 20,000,000, stated levy 1.1%.
// E-TAX (ad valorem, the line taxReassessment targets) resets from the seller's 60,000 to
// 20,000,000 x 1.1% = 220,000 and grows 2%. E-DIRECT 15,000 is not reassessed and grows 2%.
// Insurance 45,000 grows at the global 3%.
//   NOI(y) = rent(y) - (220,000 + 15,000) x 1.02^(y-1) - 45,000 x 1.03^(y-1)
// Exit after 5 years at a 5.5% cap on forward (year-6) NOI. With reassessAtReversion the cap is
// loaded by the levy: V = (NOI6 + seller's ad valorem tax in year 6) / (5.5% + 1.1%), which is the
// value at which the exit buyer, paying 1.1% of V, earns 5.5%. Without it, V = NOI6 / 5.5%.
{
  const base = JSON.parse(readFileSync(join(here, "tax-reassessment-direct-charges.ore"), "utf8"));
  const r = computeAll(base);
  const noi = (y) => 1500000 * 1.04 ** (y - 1) - 235000 * 1.02 ** (y - 1) - 45000 * 1.03 ** (y - 1);
  for (let y = 1; y <= 5; y++) check(`prop13 year ${y} NOI`, r.cashFlows.annual[y - 1].noi, noi(y));
  check("prop13 direct cap (year-1 NOI / 5.5%)", r.directCap.indicatedValue, noi(1) / 0.055);
  check("prop13 exit, reassessed at reversion", r.dcf.terminalGross, (noi(6) + 220000 * 1.02 ** 5) / 0.066);
  const off = structuredClone(base);
  off.valuation.taxReassessment.reassessAtReversion = false;
  check("prop13 exit, not reassessed at reversion", computeAll(off).dcf.terminalGross, noi(6) / 0.055);
  // the trap the entry warns about: no stated rate, so the engine derives 60,000 / 20,000,000 = 0.3%
  // and taxes barely move from the seller's bill
  const derived = structuredClone(base);
  delete derived.valuation.taxReassessment.effectiveTaxRatePercent;
  const rd = computeAll(derived);
  const rent = (y) => 1500000 * 1.04 ** (y - 1);
  const ins = (y) => 45000 * 1.03 ** (y - 1);
  const noiD = (y) => rent(y) - 75000 * 1.02 ** (y - 1) - ins(y);
  check("prop13 derived-rate year-1 NOI", rd.cashFlows.annual[0].noi, noiD(1));
  check("prop13 derived-rate exit", rd.dcf.terminalGross, (noiD(6) + 60000 * 1.02 ** 5) / (0.055 + 0.003));
  // the other trap: direct charges left in the ad valorem line are replaced along with it
  const lumped = structuredClone(base);
  lumped.expenses.items = lumped.expenses.items.filter((i) => i.expenseId !== "E-DIRECT");
  lumped.expenses.items[0].amount = 75000;
  const rl = computeAll(lumped);
  const noiL = (y) => rent(y) - 220000 * 1.02 ** (y - 1) - ins(y);
  check("prop13 combined-line year-1 NOI", rl.cashFlows.annual[0].noi, noiL(1));
  check("prop13 combined-line exit", rl.dcf.terminalGross, (noiL(6) + 220000 * 1.02 ** 5) / 0.066);
}

// ---- 5. MG base year under a tax reassessment (#120) ---------------------------------------
// Building 10,000 SF. The file states CAM 60,000 and property tax 40,000 (both +5%/yr); the
// reassessment resets the tax to 1.1% x $10,000,000 = 110,000 from the analysis start, so the
// operating expenses are E(y) = 170,000 x 1.05^(y-1).
//  A: 6,000 SF = 60% share, MG, baseYear 2028, no amount, analysis start 2030. The base year
//     predates the sale, so it is the STATED expenses deflated two years at 5%:
//     100,000 / 1.05^2 = 90,702.95 (not 170,000 / 1.05^2). Recovery = 0.60 x max(0, E - base).
//  C: 4,000 SF gross. Rent $12,000 + $8,000 a month = $240,000/yr, no vacancy, no growth.
//  NOI = 240,000 + recoveries - E.
{
  const r = load("mg-base-year-tax-reassessment");
  const base = 100000 / 1.05 ** 2;
  for (let y = 1; y <= 5; y++) {
    const E = 170000 * 1.05 ** (y - 1);
    const rec = 0.6 * Math.max(0, E - base);
    const row = r.cashFlows.annual[y - 1];
    check(`mg reassessed year ${y} recoveries`, row.expenseRecoveries, rec);
    check(`mg reassessed year ${y} NOI`, row.noi, 240000 + rec - E);
  }
}

// ---- 6. MG leases recovering a percent fee (#121) -----------------------------------------
// Building 10,000 SF, rent R = 120,000/yr (every tenant $1.00/SF/month), no vacancy or credit
// loss, so EGR = R + Rc. Fixed recoverable expenses E(y) = 100,000 x 1.05^(y-1); a recoverable
// management fee F = 4% x EGR. Shares: N 40% (NNN), M1 30% (MG over a stated 90,000),
// M2 20% (MG, 2028 base year estimated: D = 1.05^2), G 10% gross.
//   Rc = 0.4(E + F) + 0.3(E + F - 90,000) + 0.2(E + F - baseM2),   F = 0.04(R + Rc)
// M2's estimated base is year 1's expenses, fee included, deflated: baseM2 = (E1 + F1)/D, so in
// year 1 its term is 0.2(E1 + F1)(1 - 1/D), and from year 2 on baseM2 is fixed (MG bases do not
// grow). Writing k for the weight on E + F and c for the constants:
//   Rc = (k E - c + k p R) / (1 - k p)
// Every excess is positive here, so no max(0, ...) binds. NOI = R + Rc - E - F.
{
  const r = load("mg-percent-fee");
  const p = 0.04, R = 120000, D = 1.05 ** 2;
  const solve = (k, c, E) => (k * E - c + k * p * R) / (1 - k * p);
  const k1 = 0.4 + 0.3 + 0.2 * (1 - 1 / D);
  const rc1 = solve(k1, 0.3 * 90000, 100000);
  const baseM2 = (100000 + p * (R + rc1)) / D;
  for (let y = 1; y <= 5; y++) {
    const E = 100000 * 1.05 ** (y - 1);
    const rc = y === 1 ? rc1 : solve(0.9, 0.3 * 90000 + 0.2 * baseM2, E);
    const fee = p * (R + rc);
    const row = r.cashFlows.annual[y - 1];
    check(`mg fee year ${y} recoveries`, row.expenseRecoveries, rc);
    check(`mg fee year ${y} management fee`, -row.managementFee, fee);
    check(`mg fee year ${y} NOI`, row.noi, R + rc - E - fee);
  }
}

if (failures) { console.error(`${failures} hand-calculation check(s) failed`); process.exit(1); }
console.log("all hand-calculation checks passed");
