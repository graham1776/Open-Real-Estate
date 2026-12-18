// Hand-calculation oracle test: engine == oracle == paper numbers (IRR pins the engine's annualization convention).
// Tolerances: dollar figures within 1 (absolute); percentages within 0.005
// (the engine reports rates to 2 decimals). Paper numbers are the worksheets'
// hand-derived values (worksheet-N.md), rounded to whole dollars / 2 decimals.
//   node --test engine/golden/oracle/run-oracle.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { computeAll } from "../../dist/index.js";
import { oracle } from "./oracle.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const USD = 1, PCT = 0.005;

const PAPER = {
  1: { directCap: 2000000, pvOp: 496449, terminal: 2000000, pvTerm: 1361166, dcf: 1857615, npv: -142385, irrPercent: 6.17 },
  2: { directCap: 4000000, pvOp: 1073704, terminal: 4280397, pvTerm: 3051864, dcf: 4125567, npv: 125567, irrPercent: 7.77 },
  3: { directCap: 1666667, pvOp: 443319, terminal: 2000000, pvTerm: 1361166, dcf: 1804485, npv: 4485, irrPercent: 8.06 },
  // mid case checks present value and DCF only (IRR and NPV are covered by the end-of-period cases).
  "1-mid": { pvOp: 498044, dcf: 1859210 },
};

function near(actual, expected, tol, label) {
  assert.ok(Math.abs(actual - expected) <= tol + 1e-9, `${label}: ${actual} vs ${expected} (tolerance ${tol})`);
}

function engineFigures(deal) {
  const r = computeAll(deal);
  return {
    directCap: r.directCap.indicatedValue, pvOp: r.dcf.pvOperating, terminal: r.dcf.terminalGross,
    pvTerm: r.dcf.pvTerminal, dcf: r.dcf.indicatedValue,
    npv: r.returns.unlevered.npvAtDiscountRate, irrPercent: r.returns.unlevered.irrPercent,
  };
}

for (const id of [1, 2, 3, "1-mid"]) {
  test(`oracle deal ${id}: engine == oracle == paper`, () => {
    const n = String(id).startsWith("1") ? 1 : id;
    const mid = id === "1-mid";
    const deal = JSON.parse(readFileSync(join(here, `deal-${n}.ore`), "utf8"));
    if (mid) deal.valuation.dcf.periodConvention = "mid";
    const eng = engineFigures(deal);
    const orc = oracle(n, { mid });
    for (const [k, paper] of Object.entries(PAPER[id])) {
      const tol = k === "irrPercent" ? PCT : USD;
      near(orc[k], paper, tol, `deal ${id} ${k}: oracle vs paper`);
      near(eng[k], paper, tol, `deal ${id} ${k}: engine vs paper`);
      near(eng[k], orc[k], tol, `deal ${id} ${k}: engine vs oracle`);
    }
  });
}
