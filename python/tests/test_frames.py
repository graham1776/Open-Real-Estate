"""DataFrame helpers (skipped when pandas is not installed)."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None

from ore_format import OreInputError, compute_all, load  # noqa: E402

EXAMPLES = sorted((ROOT / "examples").glob("*.ore"))
DCF_EXAMPLES = [f for f in EXAMPLES if "dcf" in (load(f).get("valuation") or {})]


@unittest.skipUnless(pd, "pandas not installed")
class Frames(unittest.TestCase):
    def setUp(self):
        from ore_format import frames

        self.frames = frames

    def test_annual_matches_engine_rows(self):
        self.assertTrue(DCF_EXAMPLES)
        for f in DCF_EXAMPLES:
            deal = load(f)
            rows = compute_all(deal)["cashFlows"]["annual"]
            with self.subTest(f.name):
                frame = self.frames.annual_frame(deal)
                self.assertEqual(frame.index.name, "year")
                self.assertEqual(list(frame.index), [r["year"] for r in rows])
                self.assertEqual(list(frame.columns), [k for k in rows[0] if k != "year"])
                self.assertEqual(frame["noi"].tolist(), [r["noi"] for r in rows])

    def test_annual_dtypes_are_consistent(self):
        frame = self.frames.annual_frame(load(DCF_EXAMPLES[0]))
        for column, dtype in frame.dtypes.items():
            self.assertEqual(str(dtype), "float64" if column.endswith("Percent") else "int64", column)

    def test_monthly_columns_and_dtypes(self):
        frame = self.frames.monthly_frame(load(DCF_EXAMPLES[0]))
        self.assertEqual(frame.index.name, "month")
        self.assertEqual(frame.index[0], 1)
        self.assertEqual(set(frame.dtypes.astype(str)), {"float64"})
        annual = self.frames.annual_frame(load(DCF_EXAMPLES[0]))
        self.assertTrue(set(annual.columns) - {"months", "yieldOnCostPercent", "marketYieldOnCostPercent"} <= set(frame.columns))

    def test_monthly_sums_to_annual_for_full_years(self):
        for f in DCF_EXAMPLES:
            deal = load(f)
            annual = self.frames.annual_frame(deal)
            monthly = self.frames.monthly_frame(deal)
            with self.subTest(f.name):
                checked = 0
                for year, row in annual.iterrows():
                    if row["months"] != 12:
                        continue
                    total = monthly.iloc[(year - 1) * 12: year * 12].sum()
                    for column in ("scheduledBaseRent", "freeRent", "absorptionVacancy", "expenseRecoveries", "generalVacancy",
                                   "creditLoss", "effectiveGrossRevenue", "operatingExpenses", "managementFee", "noi",
                                   "belowTheLine", "tiCosts", "lcCosts", "cashFlow"):
                        self.assertAlmostEqual(total[column], row[column], delta=1.5, msg=f"{column} year {year}")
                    checked += 1
                self.assertTrue(checked)

    def test_monthly_horizon(self):
        deal = load(DCF_EXAMPLES[0])
        self.assertEqual(len(self.frames.monthly_frame(deal, horizon=24)), 24)

    def test_no_dcf_uses_one_year_hold(self):
        deal = json.loads(json.dumps(load(DCF_EXAMPLES[0])))
        deal["valuation"].pop("dcf")
        self.assertEqual(len(self.frames.monthly_frame(deal)), 48)

    def test_rent_roll_frame(self):
        deal = load(EXAMPLES[0])
        frame = self.frames.rent_roll_frame(deal)
        leases = deal["rentRoll"]["leases"]
        self.assertEqual(list(frame.index), [x["leaseId"] for x in leases])
        self.assertEqual(frame["leasedSF"].tolist(), [float(x["leasedSF"]) for x in leases])
        self.assertEqual(frame["leasedSF"].dtype, "float64")
        self.assertTrue(frame["currentRent"].notna().all())

    def test_rent_roll_current_rent_is_the_step_in_force(self):
        deal = {"rentRoll": {"asOfDate": "2026-06-01", "leases": [{
            "leaseId": "A", "tenant": {"name": "T"}, "leasedSF": 100,
            "commencementDate": "2020-01-01", "expirationDate": "2030-01-01",
            "baseRent": {"unit": "total_per_month", "schedule": [
                {"startDate": "2020-01-01", "amount": 1}, {"startDate": "2026-01-01", "amount": 2}, {"startDate": "2027-01-01", "amount": 3}]},
        }]}}
        self.assertEqual(self.frames.rent_roll_frame(deal).loc["A", "currentRent"], 2.0)

    def test_sensitivity_frame(self):
        deal = load(DCF_EXAMPLES[0])
        grid = compute_all(deal)["sensitivity"]
        frame = self.frames.sensitivity_frame(deal)
        self.assertEqual(frame.values.tolist(), grid["values"])
        self.assertEqual(frame.index.tolist(), grid["discountRatesPercent"])
        self.assertEqual(frame.columns.tolist(), grid["exitCapRatesPercent"])
        self.assertEqual(frame.index.name, "discountRatePercent")

    def test_sensitivity_frame_without_exit_caps(self):
        # a land-residual terminal value has no exit cap: the grid has one column
        deal = load(ROOT / "examples" / "covered-land-play.ore")
        grid = compute_all(deal)["sensitivity"]
        self.assertIsNone(grid["exitCapRatesPercent"])
        frame = self.frames.sensitivity_frame(deal)
        self.assertEqual(frame.columns.tolist(), ["indicatedValue"])
        self.assertEqual(frame.values.tolist(), grid["values"])

    def test_sensitivity_without_dcf(self):
        deal = json.loads(json.dumps(load(DCF_EXAMPLES[0])))
        deal["valuation"].pop("dcf")
        with self.assertRaises(OreInputError):
            self.frames.sensitivity_frame(deal)

    def test_rent_roll_without_leases(self):
        with self.assertRaises(OreInputError):
            self.frames.rent_roll_frame({})


class MissingPandas(unittest.TestCase):
    def test_friendly_import_error(self):
        from unittest import mock

        from ore_format import frames

        with mock.patch.dict(sys.modules, {"pandas": None}):
            with self.assertRaises(ImportError) as ctx:
                frames.annual_frame({})
        self.assertIn("ore-format[pandas]", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
