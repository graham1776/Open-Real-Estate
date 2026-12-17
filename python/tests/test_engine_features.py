"""Engine paths that no golden file reaches, plus the unit-suite mirrors of the reference engine's own tests.

Three kinds of test live here:

* mirrors of engine/golden/debt.test.mjs and engine/golden/fee-basis/run-fee-basis.mjs, with
  the same inputs and the same independently worked numbers;
* deals the schema rejects but the reference engine still computes (a stated conclusion
  left out, an option without its rent, ...): the port must print the same text, compared
  live against the reference engine through ts_oracle.mjs, and skipped without node;
* one-deal and mixed-start portfolios, which exercise the zero-denominator guards.
"""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import oracle  # noqa: E402
from ore_format import compute_all, compute_portfolio, to_json  # noqa: E402

EXAMPLES = ROOT / "examples"
BRANCHES = ROOT / "engine" / "golden" / "branches"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class DebtMirror(unittest.TestCase):
    """engine/golden/debt.test.mjs: a 0% amortizing loan pays principal in equal parts (#78)."""

    def test_zero_percent_amortizing_loan(self):
        deal = load(EXAMPLES / "single-tenant-nnn.ore")
        deal["debt"].update({"interestRatePercent": 0, "amortizationMonths": 360, "interestOnlyMonths": 0})
        out = compute_all(deal)
        self.assertEqual(out["debt"]["year1DebtService"], 258500)  # 7,755,000 / 360 a month, 12 months
        self.assertGreater(out["debt"]["dscrYear1"], 0)
        self.assertIsNotNone(out["returns"]["levered"]["irrPercent"])


class FeeBasisMirror(unittest.TestCase):
    """engine/golden/fee-basis/run-fee-basis.mjs: a percent fee is charged on the base it names."""

    RENT = 240000
    TAX = 24000
    G = 0.05
    BASE = ROOT / "engine" / "golden" / "fee-basis" / "fee-basis.ore"

    def build(self, basis=None, recoverable=False, credit=0, net=False):
        deal = load(self.BASE)
        deal["marketAssumptions"]["creditLossPercent"] = credit
        fee = deal["expenses"]["items"][0]
        fee["recoverable"] = recoverable
        if basis:
            fee["percentOf"] = basis
        if net:
            for lease in deal["rentRoll"]["leases"]:
                lease["reimbursement"] = {"structure": "nnn"}
            deal["expenses"]["items"].append({"expenseId": "E-TAX", "name": "Taxes", "category": "real_estate_taxes",
                                              "amount": self.TAX, "amountUnit": "total_per_year", "recoverable": True})
        return deal

    def expected(self, basis="egr", recoverable=False, credit=0, net=False):
        """Iterate fee and recoveries to a fixed point, as the reference test does."""
        c = credit / 100
        fixed = self.TAX if net else 0
        fee = 0
        for _ in range(200):
            rec = fixed + (fee if recoverable else 0)
            gross = self.RENT + rec
            gv = self.G * (self.RENT + rec)
            egr = gross - gv - c * (gross - gv)
            base = self.RENT if basis == "scheduled_rent" else gross if basis == "scheduled_total" else egr
            fee = 0.04 * base
        return {"fee": fee, "egr": egr, "recoveries": rec}

    CASES = [
        ("egr default", {}, 9120),
        ("egr, 1% credit loss", {"credit": 1}, 9028.8),
        ("percentOf egr stated", {"basis": "egr"}, None),
        ("scheduled_rent ignores vacancy and credit loss", {"basis": "scheduled_rent", "credit": 1}, 9600),
        ("scheduled_total on a gross lease", {"basis": "scheduled_total"}, 9600),
        ("net lease, egr", {"net": True, "credit": 1}, None),
        ("net lease, scheduled_rent", {"net": True, "credit": 1, "basis": "scheduled_rent"}, 9600),
        ("net lease, scheduled_total includes recoveries", {"net": True, "credit": 1, "basis": "scheduled_total"}, 10560),
        ("net lease, recoverable fee on egr", {"net": True, "credit": 1, "recoverable": True}, None),
        ("net lease, recoverable fee on scheduled_rent", {"net": True, "credit": 1, "recoverable": True, "basis": "scheduled_rent"}, None),
        ("net lease, recoverable fee on scheduled_total", {"net": True, "credit": 1, "recoverable": True, "basis": "scheduled_total"}, None),
    ]

    def test_year_one_bridge(self):
        for name, args, stated in self.CASES:
            with self.subTest(name):
                want = self.expected(**args)
                if stated is not None:
                    self.assertAlmostEqual(want["fee"], stated, delta=0.005)
                got = compute_all(self.build(**args))["noiBridgeYear1"]
                self.assertAlmostEqual(-got["managementFee"], round(want["fee"]), delta=1)
                self.assertAlmostEqual(got["effectiveGrossRevenue"], round(want["egr"]), delta=1)
                self.assertAlmostEqual(got["expenseRecoveries"], round(want["recoveries"]), delta=1)

    def test_stabilized_credit_loss_follows_vacancy(self):
        """Credit loss is taken after general vacancy, as in the monthly path."""
        for credit, noi in ((1, 216691.2), (0, 218880)):
            with self.subTest(f"credit loss {credit}%"):
                deal = self.build(credit=credit)
                deal["valuation"]["directCap"]["noiBasis"] = "stabilized_at_market"
                self.assertAlmostEqual(compute_all(deal)["directCap"]["basisNOI"], noi, delta=1)


def _with_option(deal, **option):
    """Give the first lease a renewal option and make sure it expires inside the horizon."""
    lease = deal["rentRoll"]["leases"][0]
    lease["expirationDate"] = "2028-05-31"
    lease["options"] = [{"type": "renewal", **option}]


def _reconcile(method):
    def edit(deal):
        deal["valuation"]["reconciliation"] = {"primaryMethod": method} if method else {}
    return edit


def _empty_profiles(deal):
    deal["marketAssumptions"]["leasingProfiles"] = {}


def _debt_without_amount(deal):
    deal["debt"] = {"interestRatePercent": 6, "termMonths": 60}


def _no_dcf_no_reconciliation(deal):
    deal["valuation"].pop("dcf", None)
    deal["valuation"].pop("reconciliation", None)


# Each edit makes a deal the schema rejects (or a corner it allows) that the reference engine
# still computes; the port must print the same text. Why each one matters is in the name.
# Left out on purpose: a rent unit outside the enum. The reference engine carries NaN through
# the whole model and prints null; the port does not mirror that (invalid input, see
# docs/design/python-port.md).
SCHEMA_INVALID_BUT_COMPUTED = {
    "primaryMethod direct_cap with no stated conclusion": _reconcile("direct_cap"),
    "primaryMethod dcf with no stated conclusion": _reconcile("dcf"),
    "reconciliation with no primaryMethod and no conclusion": _reconcile(None),
    "no leasing profile resolves": _empty_profiles,
    "debt with neither loanAmount nor ltvPercent": _debt_without_amount,
    "no dcf and no reconciliation": _no_dcf_no_reconciliation,
    "fixed renewal option without fixedRent": lambda d: _with_option(d, rentBasis="fixed"),
    "percent_of_market renewal option without percentOfMarket": lambda d: _with_option(d, rentBasis="percent_of_market"),
    "unknown renewal rentBasis": lambda d: _with_option(d, rentBasis="by_the_moon"),
}


@oracle.requires_reference
class AgainstReferenceEngine(unittest.TestCase):
    maxDiff = 2000

    def base(self):
        return load(BRANCHES / "stabilized-noi-years.ore")

    def test_schema_invalid_but_computed(self):
        for name, edit in SCHEMA_INVALID_BUT_COMPUTED.items():
            with self.subTest(name):
                deal = copy.deepcopy(self.base())
                edit(deal)
                want = oracle.ask("compute", deal=deal)
                if "threw" in want:
                    self.skipTest(f"the reference engine throws here ({want['threw']}); nothing to match")
                self.assertEqual(to_json(compute_all(deal)), want["text"])

    def portfolio(self, entries):
        return self.assertEqual(to_json(compute_portfolio(entries)), oracle.ask("portfolio", entries=entries)["text"])

    def test_portfolio_zero_denominators(self):
        """One deal with no leases: no occupied SF, no rent, no market rent weights."""
        self.portfolio([{"label": "empty", "deal": load(BRANCHES / "empty-roll.ore")}])

    def test_portfolio_without_prices_or_dcf(self):
        deal = load(BRANCHES / "direct-cap-only.ore")
        deal["valuation"].pop("purchasePrice")
        deal.pop("debt", None)
        self.portfolio([{"label": "a", "deal": deal}, {"label": "b", "deal": load(BRANCHES / "no-price.ore")}])

    def test_portfolio_mixed_start_dates(self):
        a = load(EXAMPLES / "single-tenant-nnn.ore")
        b = copy.deepcopy(a)
        b["valuation"]["analysisStartDate"] = "2027-03-01"
        b["rentRoll"]["asOfDate"] = "2027-03-01"
        self.portfolio([{"label": "a", "deal": a}, {"label": "b", "deal": b}])

    def test_portfolio_single_deal(self):
        self.portfolio([{"label": "only", "deal": load(EXAMPLES / "multi-tenant-infill.ore")}])


if __name__ == "__main__":
    unittest.main()
