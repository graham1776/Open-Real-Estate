// Hand-calculation oracle for the three canonical deals (independent of the engine code;
// the IRR annualization is the one convention the spec does not define, see below).
// Written from the spec conventions (spec/data-dictionary.md: valuation.dcf,
// valuation.directCap, lease.baseRent, lease.escalation, leasingProfiles). It does
// not import or read the engine. Plain JS doubles; every dollar figure has two routes:
// (a) a closed form (annuity / geometric series / par bond) and (b) an explicit
// month-by-month cash-flow list discounted one month at a time. They must agree.
//
// Conventions used (all from the spec, except IRR):
//  * month 1 starts at analysisStartDate; cash flows are received at month END
//    ("end" convention, "monthly" timing): v = (1+r)^(-1/12) per month.
//  * annual rent steps apply from each anniversary; monthly rent = annual / 12.
//  * reversion = forward-year NOI (months hold+1..hold+12) / cap rate, discounted
//    from the end of the final month at the same annual rate.
//  * direct cap year1: NOI of the first 12 months / cap rate.
//  * IRR (the spec does not define annualization; this pins the engine's convention, and
//    the gap should be raised upstream): the monthly
//    internal rate on the monthly flows, expressed as (1+i)^12 - 1.

export const DEALS = {
  1: { price: 2_000_000, rate: 0.08, cap: 0.06, termCap: 0.06, hold: 60,
       monthly: (m) => 10_000 },                       // 10,000 SF x $1.00/SF/mo
  2: { price: 4_000_000, rate: 0.07, cap: 0.06, termCap: 0.065, hold: 60,
       monthly: (m) => 20_000 * 1.03 ** Math.floor((m - 1) / 12) }, // NNN: recoveries == expenses
  3: { price: 1_800_000, rate: 0.08, cap: 0.06, termCap: 0.06, hold: 60,
       monthly: (m) => m <= 2 ? 0                      // free rent, months 1-2
                     : m <= 24 ? 10_000                // in-place lease
                     : m <= 32 ? 5_000                 // 50% renew at 100% market, 50% new: 6 mo downtime + 2 mo free
                     : 10_000 },
};

const sum = (a) => a.reduce((x, y) => x + y, 0);

export function oracle(id, { mid = false } = {}) {
  const d = DEALS[id];
  const i = (1 + d.rate) ** (1 / 12) - 1;            // equivalent monthly rate
  const v = 1 / (1 + i);
  const flows = Array.from({ length: d.hold + 12 }, (_, k) => d.monthly(k + 1));
  const noiYear1 = sum(flows.slice(0, 12));
  const fwdNOI = sum(flows.slice(d.hold, d.hold + 12));
  // route (b): explicit discounting (mid-period: flows at m - 0.5 months)
  const pvOp = sum(flows.slice(0, d.hold).map((c, k) => c * v ** (k + 1 - (mid ? 0.5 : 0))));
  const terminal = fwdNOI / d.termCap;
  const pvTerm = terminal * v ** d.hold;
  const dcf = pvOp + pvTerm;
  // route (a): closed forms
  let pvOpClosed;
  const A = (a, b) => (v ** (a - 1) - v ** b) / i;   // sum of v^m, m = a..b
  if (id === 1) pvOpClosed = 10_000 * A(1, 60);
  if (id === 2) { const q = 1.03 / 1.07; pvOpClosed = 20_000 * A(1, 12) * (1 - q ** 5) / (1 - q); }
  if (id === 3) pvOpClosed = 10_000 * A(3, 60) - 5_000 * A(25, 32);
  if (mid) pvOpClosed *= (1 + i) ** 0.5;
  if (Math.abs(pvOpClosed - pvOp) > 1e-6) throw new Error(`oracle routes disagree on deal ${id}: ${pvOpClosed} vs ${pvOp}`);
  // unlevered IRR on [-price, monthly flows..., terminal at month hold]
  const cf = [-d.price, ...flows.slice(0, d.hold)];
  cf[d.hold] += terminal;
  const npvAt = (x) => cf.reduce((s, c, k) => s + c / (1 + x) ** k, 0);
  let lo = -0.5, hi = 1;
  for (let k = 0; k < 200; k++) { const m = (lo + hi) / 2; (npvAt(m) > 0 ? lo = m : hi = m); }
  const irrMonthly = (lo + hi) / 2;
  return {
    noiYear1, directCap: noiYear1 / d.cap, pvOp, terminal, pvTerm, dcf,
    npv: dcf - d.price, irrPercent: ((1 + irrMonthly) ** 12 - 1) * 100,
    totalProfit: sum(cf),
  };
}

if (import.meta.url === `file:///${process.argv[1].replace(/\\/g, "/")}`) {
  for (const id of [1, 2, 3]) console.log(id, oracle(id));
  console.log("1 (mid)", oracle(1, { mid: true }));
}
