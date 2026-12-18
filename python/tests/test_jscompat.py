"""Pin each JavaScript-compat helper to values measured in real Node (v26)."""

import copy
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

from ore_format import lint, to_json  # noqa: E402
from ore_format.jscompat import div, js_number, js_round, js_string, utf16_key  # noqa: E402

INF = float("inf")


def negative_zero(x):
    return x == 0 and math.copysign(1.0, x) < 0


class RoundTests(unittest.TestCase):
    def test_math_round_values(self):
        # Node: Math.round on each input
        cases = [(-0.3, 0), (-0.5, 0), (0.5, 1), (-1.5, -1), (2.5, 3), (-2.5, -2),
                 (0.49999999999999994, 0), (1e21, 1e21)]
        for x, expected in cases:
            self.assertEqual(js_round(x), expected, x)

    def test_sign_of_zero_is_kept(self):
        # Node: 1 / Math.round(-0.3) is -Infinity; Math.round(-0) is -0
        for x in (-0.3, -0.5, -0.0):
            self.assertTrue(negative_zero(js_round(x)), x)
        self.assertEqual(div(1, js_round(-0.3)), -INF)
        self.assertFalse(negative_zero(js_round(0.4)))

    def test_large_values_stay_float(self):
        # Node: String(Math.round(2 ** 60)) is 1152921504606847000 (shortest digits, not the exact integer)
        self.assertIsInstance(js_round(2.0 ** 60), float)
        self.assertEqual(js_number(js_round(2.0 ** 60)), "1152921504606847000")


class DivTests(unittest.TestCase):
    def test_zero_divisor_signs(self):
        # Node: 1/0 Infinity, 1/-0 -Infinity, -1/-0 Infinity, -1/0 -Infinity
        self.assertEqual(div(1, 0), INF)
        self.assertEqual(div(1, -0.0), -INF)
        self.assertEqual(div(-1, -0.0), INF)
        self.assertEqual(div(-1, 0), -INF)
        self.assertTrue(math.isnan(div(0, 0)))
        self.assertEqual(div(6, 4), 1.5)


class NumberPrintingTests(unittest.TestCase):
    def test_ints_above_2_pow_53_print_like_doubles(self):
        # Node: String(2**70) = 1.1805916207174113e+21; String(9007199254740993) = 9007199254740992
        self.assertEqual(js_number(2 ** 70), "1.1805916207174113e+21")
        self.assertEqual(js_number(9007199254740993), "9007199254740992")
        self.assertEqual(js_number(2 ** 53 + 2), "9007199254740994")
        self.assertEqual(js_number(10 ** 21), "1e+21")
        self.assertEqual(js_number(123456789012345678901234567890), "1.2345678901234568e+29")
        self.assertEqual(js_number(2 ** 53), "9007199254740992")

    def test_zero_and_floats(self):
        self.assertEqual(js_number(-0.0), "0")
        self.assertEqual(js_number(3.0), "3")
        self.assertEqual(js_number(1.5), "1.5")


class StringTests(unittest.TestCase):
    def test_js_string(self):
        # Node: String(true) true; String(null) null; String([1,[2,null,3]]) 1,2,,3;
        # String({}) [object Object]; String(1.5) 1.5; String([]) ""; String(-0) 0
        self.assertEqual(js_string(True), "true")
        self.assertEqual(js_string(False), "false")
        self.assertEqual(js_string(None), "null")
        self.assertEqual(js_string([1, [2, None, 3.0]]), "1,2,,3")
        self.assertEqual(js_string({}), "[object Object]")
        self.assertEqual(js_string(1.5), "1.5")
        self.assertEqual(js_string(3.0), "3")
        self.assertEqual(js_string(7), "7")
        self.assertEqual(js_string([]), "")
        self.assertEqual(js_string(-0.0), "0")
        self.assertEqual(js_string("abc"), "abc")


class SortTests(unittest.TestCase):
    def test_utf16_order(self):
        # Node: ["\u{1F600}", "\uFFFF", "a", "\uE000"].sort() is a, U+1F600, U+E000, U+FFFF
        items = ["\U0001F600", "\uffff", "a", "\ue000"]
        self.assertEqual(sorted(items, key=utf16_key), ["a", "\U0001F600", "\ue000", "\uffff"])
        self.assertEqual(sorted(items)[1], "\ue000")  # code-point order differs: the reason for the key


class JsonTests(unittest.TestCase):
    def test_lone_surrogates_escape_lowercase(self):
        # Node: JSON.stringify(["\ud800x","a\udc00","\ud83d\ude00","\u001f","\u007f"])
        value = ["\ud800x", "a\udc00", "\U0001F600", "\x1f", "\x7f"]
        self.assertEqual(to_json(value, 0), '["\\ud800x","a\\udc00","\U0001F600","\\u001f","\x7f"]')

    def test_lone_surrogate_key(self):
        # Node: JSON.stringify({"\ud800": 1}) is {"\ud800":1}
        self.assertEqual(to_json({"\ud800": 1}, 0), '{"\\ud800":1}')


class LintArrayTests(unittest.TestCase):
    def test_arrays_are_objects_and_values_print_like_js(self):
        # Node: lint() on this file (see the mutations below), as [code, path, message]
        deal = json.loads((ROOT / "examples" / "corporate-net-lease.ore").read_text(encoding="utf-8"))
        deal = copy.deepcopy(deal)
        deal["rentRoll"]["leases"].append([1, 2])
        deal["formatVersion"] = [1, 2]
        deal["rentRoll"]["leases"][0]["options"] = [[], {"type": 5, "terminationFee": 1}]
        got = [[p["code"], p["path"], p["message"]] for p in lint(deal)]
        expected = [
            ["version", "/formatVersion", "formatVersion 1,2 is not 0.1.x."],
            ["option_field_mismatch", "/rentRoll/leases/0/options/1/terminationFee", 'terminationFee is only valid on a termination option (type is "5").'],
            ["missing", "/rentRoll/leases/1/leaseId", "leases[1] missing leaseId."],
            ["missing", "/rentRoll/leases/1/tenant", "leases[1] missing tenant."],
            ["missing", "/rentRoll/leases/1/leasedSF", "leases[1] missing leasedSF."],
            ["missing", "/rentRoll/leases/1/commencementDate", "leases[1] missing commencementDate."],
            ["missing", "/rentRoll/leases/1/expirationDate", "leases[1] missing expirationDate."],
            ["missing", "/rentRoll/leases/1/baseRent", "leases[1] missing baseRent."],
            ["missing", "/rentRoll/leases/1/reimbursement", "leases[1] missing reimbursement."],
            ["enum_value_unknown", "/rentRoll/leases/0/options/1/type", "type 5 is not a recognised value. Allowed: renewal, termination, purchase, expansion, right_of_first_refusal, right_of_first_offer."],
        ]
        self.assertEqual(got, expected)


if __name__ == "__main__":
    unittest.main()
