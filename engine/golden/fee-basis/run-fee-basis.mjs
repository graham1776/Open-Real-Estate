#!/usr/bin/env node
// Fee-basis conformance (issue 71): a percent fee is charged on the base it names.
//   node engine/golden/fee-basis/run-fee-basis.mjs
//
// Base file: fee-basis.ore (synthetic: 10 units at $2,000/month = $240,000 scheduled
// rent, 5% general vacancy, a 4% percent_of_egr fee, gross leases, no growth).
// Each case edits the base, then compares the engine's year-1 NOI bridge with
// numbers worked out independently here (closed arithmetic, or a fixed-point loop
// where the fee is recoverable and so feeds back into recoveries). Whole dollars.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { computeAll } from "../../dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const base = JSON.parse(readFileSync(join(here, "fee-basis.ore"), "utf8"));

const RENT = 240000;
const TAX = 24000; // recoverable fixed expense used by the net-lease cases
const G = 0.05;

function build({ basis, recoverable = false, credit = 0, net = false }) {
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

// Independent expectation: iterate fee <-> recoveries to a fixed point.
function expected({ basis = "egr", recoverable = false, credit = 0, net = false }) {
  const c = credit / 100;
  const fixedRec = net ? TAX : 0;
  let fee = 0;
  let out;
  for (let i = 0; i < 200; i++) {
    const rec = fixedRec + (recoverable ? fee : 0);
    const gross = RENT + rec;
    const gv = G * (RENT + rec);
    const cl = c * (gross - gv);
    const egr = gross - gv - cl;
    const base = basis === "scheduled_rent" ? RENT : basis === "scheduled_total" ? gross : egr;
    fee = 0.04 * base;
    out = { recoveries: rec, egr, fee };
  }
  return out;
}

const cases = [
  { name: "egr (default), 5% vacancy: the repro", args: {}, want: { fee: 9120 } },
  { name: "egr, 1% credit loss", args: { credit: 1 }, want: { fee: 9028.8 } },
  { name: "percentOf egr stated", args: { basis: "egr" } },
  { name: "scheduled_rent ignores vacancy and credit loss", args: { basis: "scheduled_rent", credit: 1 }, want: { fee: 9600 } },
  { name: "scheduled_total on a gross lease equals scheduled rent", args: { basis: "scheduled_total" }, want: { fee: 9600 } },
  { name: "net lease, egr", args: { net: true, credit: 1 } },
  { name: "net lease, scheduled_rent", args: { net: true, credit: 1, basis: "scheduled_rent" }, want: { fee: 9600 } },
  { name: "net lease, scheduled_total includes recoveries", args: { net: true, credit: 1, basis: "scheduled_total" }, want: { fee: 10560 } },
  { name: "net lease, recoverable fee on egr (gross-up solved after vacancy)", args: { net: true, credit: 1, recoverable: true } },
  { name: "net lease, recoverable fee on scheduled_rent", args: { net: true, credit: 1, recoverable: true, basis: "scheduled_rent" } },
  { name: "net lease, recoverable fee on scheduled_total", args: { net: true, credit: 1, recoverable: true, basis: "scheduled_total" } },
];

let failures = 0;
for (const t of cases) {
  const exp = expected(t.args);
  if (t.want?.fee != null && Math.abs(exp.fee - t.want.fee) > 0.005) {
    failures++;
    console.error(`FAIL  ${t.name} — test's own expectation ${exp.fee} != stated ${t.want.fee}`);
    continue;
  }
  const got = computeAll(build(t.args)).noiBridgeYear1;
  const checks = [
    ["managementFee", -got.managementFee, Math.round(exp.fee)],
    ["effectiveGrossRevenue", got.effectiveGrossRevenue, Math.round(exp.egr)],
    ["expenseRecoveries", got.expenseRecoveries, Math.round(exp.recoveries)],
  ];
  const bad = checks.filter(([, a, w]) => Math.abs(a - w) > 1);
  if (bad.length === 0) console.log(`PASS  ${t.name} (fee ${-got.managementFee})`);
  else {
    failures++;
    console.error(`FAIL  ${t.name}`);
    for (const [k, a, w] of bad) console.error(`      ${k}: engine ${a}, expected ${w}`);
  }
}
process.exit(failures ? 1 : 0);
