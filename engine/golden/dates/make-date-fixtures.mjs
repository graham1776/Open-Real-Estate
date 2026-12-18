#!/usr/bin/env node
// Writes the synthetic date-convention fixtures.
//   node engine/golden/dates/make-date-fixtures.mjs
//
// One small file per case, all derived from one base: a single 1,000 SF gross lease
// at $2,000 a month, one flat $600 a year expense, no growth, no vacancy, a leasing profile whose
// renewal probability is 0 so a lease's last billed month shows as a clean drop to
// downtime. valid/ holds files lint and schema accept; observed-invalid/ holds files
// that are not valid, kept so today's behaviour on them is recorded.
// Fully synthetic, invented figures.

import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

function deal(o = {}) {
  const o2 = {
    asOf: "2030-01-01", start: "2030-01-01", commence: "2029-01-01", expire: "2031-12-31",
    steps: [{ startDate: "2029-01-01", amount: 2000 }], escalation: { type: "none" },
    freeRent: undefined, termMonths: 12, downtime: 2, ...o,
  };
  const lease = {
    leaseId: "L1",
    tenant: { name: "Synthetic tenant" },
    spaceType: "unit",
    leasedSF: 1000,
    commencementDate: o2.commence,
    expirationDate: o2.expire,
    baseRent: { unit: "total_per_month", schedule: o2.steps },
    escalation: o2.escalation,
    reimbursement: { structure: "gross" },
  };
  if (o2.freeRent) lease.freeRent = o2.freeRent;
  const valuation = {
    methods: ["direct_cap"],
    directCap: { capRatePercent: 6, noiBasis: "year1", applyGeneralVacancy: false },
  };
  if (o2.start !== null) valuation.analysisStartDate = o2.start;
  return {
    $schema: "https://oreformat.org/schema/0.1.0/ore.schema.json",
    formatVersion: "0.1.0",
    property: {
      name: "Synthetic date-convention fixture",
      propertyType: "multifamily",
      tenancy: "single",
      description: o.description ?? "Fully synthetic single-lease file for locking date conventions. Invented figures; not a real property.",
      address: { street1: "1 Example Way", city: "Exampleville", state: "VT", postalCode: "00000" },
      physical: { buildingSF: 1000, unitCount: 1 },
    },
    rentRoll: { asOfDate: o2.asOf, leases: [lease] },
    expenses: { items: [{ expenseId: "E-INS", name: "Insurance", category: "insurance", amount: 600, amountUnit: "total_per_year", recoverable: false }] },
    marketAssumptions: {
      growth: { marketRent: 0, expenses: 0 },
      generalVacancyPercent: 0,
      creditLossPercent: 0,
      leasingProfiles: {
        unit: {
          marketRent: { amount: 2.5, unit: "per_sf_per_month" },
          termMonths: o2.termMonths,
          escalation: { type: "none" },
          reimbursementStructure: "gross",
          downtimeMonths: o2.downtime,
          renewalProbabilityPercent: 0,
        },
      },
    },
    valuation,
  };
}

const exp = (d, extra = {}) => ({ expire: d, ...extra });
const valid = {
  // lease end day within the month
  "expire-on-1st": exp("2030-07-01"),
  "expire-on-30th": exp("2030-06-30"),
  "expire-on-31st": exp("2030-07-31"),
  "expire-on-feb28-leap-year": exp("2028-02-28", { asOf: "2028-01-01", start: "2028-01-01", commence: "2027-01-01" }),
  "expire-on-feb29": exp("2028-02-29", { asOf: "2028-01-01", start: "2028-01-01", commence: "2027-01-01" }),
  // commencement day within the month
  "commence-mid-month": { commence: "2030-03-15" },
  "commence-on-1st": { commence: "2030-03-01" },
  "commence-on-31st": { commence: "2030-03-31" },
  // asOfDate versus analysisStartDate
  "asof-mid-month-start-same-day": { asOf: "2030-01-15", start: "2030-01-15" },
  "asof-mid-month-start-first": { asOf: "2030-01-15", start: "2030-01-01" },
  "asof-mid-month-start-next-first": { asOf: "2030-01-15", start: "2030-02-01" },
  // rent steps
  "step-on-last-day": { steps: [{ startDate: "2029-01-01", amount: 2000 }, { startDate: "2030-06-30", amount: 2200 }] },
  "step-on-1st-of-next-month": { steps: [{ startDate: "2029-01-01", amount: 2000 }, { startDate: "2030-07-01", amount: 2200 }] },
  "step-on-mid-month": { steps: [{ startDate: "2029-01-01", amount: 2000 }, { startDate: "2030-06-15", amount: 2200 }] },
  // a term that crosses a leap year, with a percent escalation counted in months
  "leap-year-term-escalation": {
    asOf: "2028-01-01", start: "2028-01-01", commence: "2027-03-01", expire: "2029-02-28",
    steps: [{ startDate: "2027-03-01", amount: 2000 }], escalation: { type: "fixed_percent", rate: 3, frequencyMonths: 12 },
  },
  // market term lengths (the lease rolls once, to a new tenant after downtime)
  "market-term-12-months": { expire: "2030-03-31", termMonths: 12 },
  "market-term-13-months": { expire: "2030-03-31", termMonths: 13 },
  "market-term-18-months": { expire: "2030-03-31", termMonths: 18 },
  // free rent against month end
  "free-rent-ends-month-end": { freeRent: [{ startDate: "2030-01-01", endDate: "2030-03-31" }] },
  "free-rent-ends-mid-month": { freeRent: [{ startDate: "2030-01-01", endDate: "2030-03-15" }] },
  "free-rent-ends-1st-of-next-month": { freeRent: [{ startDate: "2030-01-01", endDate: "2030-04-01" }] },
  "free-rent-starts-mid-month": { freeRent: [{ startDate: "2030-01-15", endDate: "2030-03-31" }] },
};

const invalid = {
  // fractional market term: termMonths is an integer in the schema
  "market-term-18-5-months": { expire: "2030-03-31", termMonths: 18.5 },
  "date-month-13": { expire: "2030-13-01" },
  "date-month-unpadded": { expire: "2030-1" },
  "date-feb-30": { expire: "2030-02-30" },
  "date-feb-29-non-leap": { expire: "2030-02-29" },
  "date-not-a-date": { expire: "TBD" },
  "start-date-month-13": { start: "2030-13-01" },
  "start-date-feb-30": { start: "2030-02-30" },
  "start-date-omitted": { start: null },
};

for (const [dir, set] of [["valid", valid], ["observed-invalid", invalid]]) {
  mkdirSync(join(here, dir), { recursive: true });
  for (const [name, o] of Object.entries(set)) {
    const d = deal(o);
    d.property.name = `Synthetic date fixture: ${name}`;
    writeFileSync(join(here, dir, name + ".ore"), JSON.stringify(d, null, 2) + "\n");
  }
}
console.log(`wrote ${Object.keys(valid).length} valid and ${Object.keys(invalid).length} observed-invalid fixtures`);
