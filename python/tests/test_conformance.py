"""The Python engine must reproduce every golden file, text for text."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

sys.path.insert(0, str(ROOT / "python" / "tests"))

import oracle  # noqa: E402
from ore_format import compute_all, compute_portfolio, lint, to_json  # noqa: E402
from ore_format.jscompat import js_keys, js_number, js_round, power  # noqa: E402
from ore_format.lint import COMPUTED_ENUMS  # noqa: E402

INF = float("inf")
NAN = float("nan")

EXAMPLES = ROOT / "examples"
GOLDEN = ROOT / "engine" / "golden"
BRANCHES = GOLDEN / "branches"
FIXTURES = ROOT / "excel" / "fixtures"
EXTENSION = {"x-conformance-probe": {"ignored": True, "n": 1, "list": [1, "a"]}}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def golden_text(path):
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n")


def with_extensions(node, path=""):
    if isinstance(node, list):
        return [with_extensions(v, path) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: with_extensions(v, f"{path}.{k}" if path else k) for k, v in node.items()}
    return out if path == "marketAssumptions.leasingProfiles" else {**out, **EXTENSION}


class Goldens(unittest.TestCase):
    maxDiff = 2000

    def check(self, deal_path, golden_path):
        self.assertEqual(to_json(compute_all(load(deal_path))), golden_text(golden_path))

    def test_examples(self):
        files = sorted(EXAMPLES.glob("*.ore"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(f.name):
                self.check(f, GOLDEN / f"{f.stem}.golden.json")

    def test_branch_files(self):
        files = sorted(BRANCHES.glob("*.ore")) + sorted(FIXTURES.glob("*.ore"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(f.name):
                self.check(f, BRANCHES / f"{f.stem}.golden.json")

    def test_portfolio(self):
        entries = [{"label": f.stem, "deal": load(f)} for f in sorted(EXAMPLES.glob("*.ore"))]
        self.assertEqual(to_json(compute_portfolio(entries)), golden_text(GOLDEN / "portfolio.golden.json"))

    def test_portfolio_of_branch_files(self):
        files = sorted(FIXTURES.glob("*.ore")) + sorted(BRANCHES.glob("*.ore"))
        entries = [{"label": f.stem, "deal": load(f)} for f in files]
        self.assertEqual(to_json(compute_portfolio(entries)), golden_text(BRANCHES / "portfolio.golden.json"))

    def test_extension_keys_change_nothing(self):
        for f in sorted(EXAMPLES.glob("*.ore")):
            with self.subTest(f.name):
                self.assertEqual(to_json(compute_all(with_extensions(load(f)))), golden_text(GOLDEN / f"{f.stem}.golden.json"))

    def test_input_is_not_modified(self):
        files = sorted(EXAMPLES.glob("*.ore")) + sorted(BRANCHES.glob("*.ore")) + sorted(FIXTURES.glob("*.ore"))
        for f in files:
            with self.subTest(f.name):
                deal = load(f)
                before = json.dumps(deal)
                compute_all(deal)
                self.assertEqual(json.dumps(deal), before)


class Lint(unittest.TestCase):
    def test_fixtures(self):
        files = sorted((GOLDEN / "invalid").glob("*.ore"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(f.name):
                expected = load(f.with_name(f.stem + ".lint.json"))["issues"]
                got = [{"code": p["code"], "severity": p["severity"], "path": p.get("path")} for p in lint(load(f))]
                self.assertEqual(got, expected)

    @oracle.requires_reference
    def test_messages_match_the_reference_engine(self):
        """The stored .lint.json files hold code, severity and path only; the message text is
        compared live against the TypeScript lint, on every invalid fixture, example and branch file."""
        files = sorted((GOLDEN / "invalid").glob("*.ore")) + sorted(EXAMPLES.glob("*.ore")) + sorted(BRANCHES.glob("*.ore"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(f.name):
                deal = load(f)
                want = [(p["severity"], p["code"], p["message"], p.get("path")) for p in oracle.ask("lint", deal=deal)["issues"]]
                got = [(p["severity"], p["code"], p["message"], p.get("path")) for p in lint(deal)]
                self.assertEqual(got, want)

    def test_examples_have_no_errors(self):
        for f in sorted(EXAMPLES.glob("*.ore")):
            with self.subTest(f.name):
                self.assertEqual([p for p in lint(load(f)) if p["severity"] == "error"], [])

    def test_enums_match_schema(self):
        for path, values, ref in COMPUTED_ENUMS:
            with self.subTest(".".join(path)):
                name, pointer = ref.split("#")
                node = load(ROOT / "spec" / "schema" / name)
                for seg in pointer.split("/")[1:]:
                    node = node[seg]
                self.assertEqual(list(values), node["enum"])


class JavaScriptBehaviour(unittest.TestCase):
    def test_rounding(self):
        self.assertEqual([js_round(x) for x in (2.5, -2.5, 0.49999999999999994)], [3, -2, 0])

    def test_number_text(self):
        cases = {3.0: "3", -0.0: "0", 2.5: "2.5", 1e21: "1e+21", 1e-7: "1e-7", 0.000001: "0.000001", 120.0: "120", -12.34: "-12.34"}
        for value, text in cases.items():
            self.assertEqual(js_number(value), text)

    def test_key_order(self):
        self.assertEqual(js_keys({"b": 1, "10": 1, "2": 1, "01": 1}), ["2", "10", "b", "01"])


class Power(unittest.TestCase):
    """Math.pow, probed in Node: every row is (base, exponent, printed result)."""

    ROWS = [
        ('-8', '0.5', 'NaN'),
        ('0', '-1', 'Infinity'),
        ('-0', '-1', '-Infinity'),
        ('-0', '-3', '-Infinity'),
        ('0', '-0.5', 'Infinity'),
        ('10', '400', 'Infinity'),
        ('-10', '401', '-Infinity'),
        ('-10', '400', 'Infinity'),
        ('2', '10000000000', 'Infinity'),
        ('-2', '10000000000', 'Infinity'),
        ('0.5', '-10000000000', 'Infinity'),
        ('1e+200', '2', 'Infinity'),
        ('-1e+200', '3', '-Infinity'),
        ('10', '-400', '0'),
        ('1', 'Infinity', 'NaN'),
        ('-1', 'Infinity', 'NaN'),
        ('1', 'NaN', 'NaN'),
        ('NaN', '0', '1'),
        ('2', 'NaN', 'NaN'),
        ('2', '0', '1'),
        ('1.05', '10', '1.628894626777442'),
        ('2', '12', '4096'),
        ('3', '-2', '0.1111111111111111'),
        ('-2', '3', '-8'),
        ('-1.5', '2', '2.25'),
        ('1e+308', '1.0000001', '1.0000709221357614e+308'),
        ('Infinity', '-1', '0'),
        ('-Infinity', '3', '-Infinity'),
        ('1.5', '0.5', '1.224744871391589'),
        ('1.0035', '360', '3.5176745480472658'),
    ]

    @staticmethod
    def num(text):
        return {"NaN": NAN, "Infinity": INF, "-Infinity": -INF}.get(text) if text in ("NaN", "Infinity", "-Infinity") else float(text)

    def test_matches_javascript(self):
        for base, exponent, expected in self.ROWS:
            with self.subTest(f"{base} ** {exponent}"):
                got = js_number(power(self.num(base), self.num(exponent)))
                self.assertEqual(got, "0" if expected == "-0" else expected)

    def test_ints_do_not_stay_exact(self):
        self.assertEqual(power(10, 400), INF)
        self.assertEqual(power(-10, 401), -INF)

    def test_negative_zero_keeps_its_sign(self):
        self.assertEqual(power(-0.0, -1), -INF)
        self.assertEqual(power(0, -1), INF)


if __name__ == "__main__":
    unittest.main()
