import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { computeAll } from "../dist/index.js";

const load = () => JSON.parse(readFileSync(new URL("../../examples/single-tenant-nnn.ore", import.meta.url), "utf8"));

test("a 0% amortizing loan pays principal in equal parts (#78)", () => {
  const deal = load();
  Object.assign(deal.debt, { interestRatePercent: 0, amortizationMonths: 360, interestOnlyMonths: 0 });
  const out = computeAll(deal);
  // 7,755,000 / 360 a month, 12 months
  assert.equal(out.debt.year1DebtService, 258500);
  assert.ok(out.debt.dscrYear1 > 0);
  assert.ok(out.returns.levered.irrPercent != null);
});
