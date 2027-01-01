"""Invalid input raises OreInputError with a path; valid input still works."""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

from ore_format import compute_all, compute_portfolio, to_json  # noqa: E402
from ore_format.errors import OreInputError  # noqa: E402

EXAMPLES = ROOT / "examples"


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


class MissingStructureTests(unittest.TestCase):
    def setUp(self):
        self.deal = load("multi-tenant-infill.ore")

    def raises(self, deal, path):
        with self.assertRaises(OreInputError) as ctx:
            compute_all(deal)
        self.assertEqual(ctx.exception.path, path)
        self.assertTrue(str(ctx.exception).startswith(path) or not path)
        return ctx.exception

    def test_not_an_object(self):
        for value in (None, [], "x", 3):
            self.raises(value, "")

    def test_missing_rent_roll(self):
        del self.deal["rentRoll"]
        self.raises(self.deal, "rentRoll")

    def test_missing_property(self):
        del self.deal["property"]
        self.raises(self.deal, "property")

    def test_missing_physical(self):
        del self.deal["property"]["physical"]
        self.raises(self.deal, "property.physical")

    def test_missing_building_sf(self):
        del self.deal["property"]["physical"]["buildingSF"]
        self.raises(self.deal, "property.physical.buildingSF")

    def test_building_sf_not_positive(self):
        for value in (0, -5, "100", True, None):
            deal = copy.deepcopy(self.deal)
            deal["property"]["physical"]["buildingSF"] = value
            self.raises(deal, "property.physical.buildingSF")

    def test_missing_as_of_date(self):
        del self.deal["rentRoll"]["asOfDate"]
        self.deal.get("valuation", {}).pop("analysisStartDate", None)
        self.raises(self.deal, "rentRoll.asOfDate")

    def test_missing_leases(self):
        del self.deal["rentRoll"]["leases"]
        self.raises(self.deal, "rentRoll.leases")

    def test_lease_without_id_or_sf(self):
        for field in ("leaseId", "leasedSF"):
            deal = copy.deepcopy(self.deal)
            del deal["rentRoll"]["leases"][1][field]
            self.raises(deal, f"rentRoll.leases[1].{field}")

    def test_lease_not_an_object(self):
        self.deal["rentRoll"]["leases"][0] = 7
        self.raises(self.deal, "rentRoll.leases[0]")


class PortfolioTests(unittest.TestCase):
    def test_empty_list(self):
        for value in ([], None):
            with self.assertRaises(OreInputError) as ctx:
                compute_portfolio(value)
            self.assertEqual(ctx.exception.path, "entries")

    def test_entry_without_label(self):
        with self.assertRaises(OreInputError) as ctx:
            compute_portfolio([{"deal": load("multi-tenant-infill.ore")}])
        self.assertEqual(ctx.exception.path, "entries[0].label")

    def test_entry_without_deal_or_not_an_object(self):
        with self.assertRaises(OreInputError) as ctx:
            compute_portfolio([{"label": "a"}])
        self.assertEqual(ctx.exception.path, "entries[0].deal")
        with self.assertRaises(OreInputError) as ctx:
            compute_portfolio(["a"])
        self.assertEqual(ctx.exception.path, "entries[0]")

    def test_bad_deal_path_names_the_entry(self):
        good = load("multi-tenant-infill.ore")
        bad = copy.deepcopy(good)
        del bad["property"]["physical"]["buildingSF"]
        with self.assertRaises(OreInputError) as ctx:
            compute_portfolio([{"label": "a", "deal": good}, {"label": "b", "deal": bad}])
        self.assertEqual(ctx.exception.path, "entries[1].deal.property.physical.buildingSF")
        self.assertEqual(str(ctx.exception).count("property.physical.buildingSF"), 1)

    def test_valid_portfolio_still_works(self):
        entries = [{"label": n, "deal": load(n + ".ore")} for n in ("multi-tenant-infill", "single-tenant-nnn")]
        out = compute_portfolio(entries)
        self.assertTrue(to_json(out))


class FractionalMonthsTests(unittest.TestCase):
    def profile(self, deal):
        return deal["marketAssumptions"]["leasingProfiles"]["small_bay"]

    def test_fractional_downtime_on_a_vacant_suite(self):
        deal = load("multi-tenant-infill.ore")  # has a vacant suite
        self.profile(deal)["downtimeMonths"] = 2.5
        with self.assertRaises(OreInputError) as ctx:
            compute_all(deal)
        self.assertEqual(ctx.exception.path, "marketAssumptions.leasingProfiles.small_bay.downtimeMonths")
        self.assertIn("fractional month count is not supported", str(ctx.exception))
        self.assertIn("#93", str(ctx.exception))

    def test_fractional_downtime_on_the_rollover_path(self):
        deal = load("value-add-rollover.ore")
        deal["marketAssumptions"]["leasingProfiles"]["warehouse"]["downtimeMonths"] = 0.5
        with self.assertRaises(OreInputError) as ctx:
            compute_all(deal)
        self.assertEqual(ctx.exception.path, "marketAssumptions.leasingProfiles.warehouse.downtimeMonths")

    def test_fractional_free_rent(self):
        deal = load("multi-tenant-infill.ore")
        self.profile(deal)["newTenant"]["freeRentMonths"] = 1.5
        with self.assertRaises(OreInputError) as ctx:
            compute_all(deal)
        self.assertEqual(ctx.exception.path, "marketAssumptions.leasingProfiles.small_bay.newTenant.freeRentMonths")

    def test_fractional_renewal_free_rent(self):
        deal = load("value-add-rollover.ore")
        profile = deal["marketAssumptions"]["leasingProfiles"]["warehouse"]
        profile["renewalProbabilityPercent"] = 50
        profile["renewal"] = {"freeRentMonths": 0.25}
        with self.assertRaises(OreInputError) as ctx:
            compute_all(deal)
        self.assertEqual(ctx.exception.path, "marketAssumptions.leasingProfiles.warehouse.renewal.freeRentMonths")

    def test_whole_float_months_match_int_months(self):
        # JSON "3.0" loads as a float; it must give the same output as 3.
        as_int = load("multi-tenant-infill.ore")
        as_float = copy.deepcopy(as_int)
        self.profile(as_float)["downtimeMonths"] = float(self.profile(as_float)["downtimeMonths"])
        self.profile(as_float)["newTenant"]["freeRentMonths"] = float(self.profile(as_float)["newTenant"]["freeRentMonths"])
        self.assertEqual(to_json(compute_all(as_int)), to_json(compute_all(as_float)))


class ValidInputTests(unittest.TestCase):
    def test_every_example_still_computes(self):
        for path in sorted(EXAMPLES.glob("*.ore")):
            self.assertTrue(to_json(compute_all(json.loads(path.read_text(encoding="utf-8")))), path.name)

    def test_zero_lease_sf_does_not_divide_by_zero(self):
        deal = load("multi-tenant-infill.ore")
        deal["rentRoll"]["leases"][0]["leasedSF"] = 0
        compute_all(deal)  # IEEE results (NaN/Infinity) as in JavaScript, no ZeroDivisionError


if __name__ == "__main__":
    unittest.main()
