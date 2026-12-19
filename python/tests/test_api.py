"""load / validate / check, types and version metadata."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

import ore_format  # noqa: E402
from ore_format import OreInputError, check, lint, load, validate  # noqa: E402
from ore_format.io import jsonschema_available  # noqa: E402

EXAMPLES = sorted((ROOT / "examples").glob("*.ore"))
INVALID = ROOT / "engine" / "golden" / "invalid"
HAVE_SCHEMA = jsonschema_available()

TINY = {
    "formatVersion": "0.1.0",
    "property": {
        "name": "Tiny",
        "propertyType": "industrial",
        "address": {"street1": "1 Main St", "city": "Anytown", "state": "CA", "postalCode": "90001"},
        "physical": {"buildingSF": 10000},
    },
    "rentRoll": {"asOfDate": "2026-01-01", "leases": []},
}


class Load(unittest.TestCase):
    def test_path_and_text_agree(self):
        path = EXAMPLES[0]
        from_path = load(path)
        self.assertEqual(from_path, load(str(path)))
        self.assertEqual(from_path, load(path.read_text(encoding="utf-8")))
        self.assertEqual(from_path, load(path.read_bytes()))

    def test_text_with_leading_space_and_bom(self):
        self.assertEqual(load('\ufeff \n{"a": 1}'), {"a": 1})

    def test_ore_json_extension_and_bom_file(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "deal.ore.json"
            p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"a": "caf\u00e9"}).encode("utf-8"))
            self.assertEqual(load(p), {"a": "caf\u00e9"})

    def test_errors_are_ore_input_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.ore"
            bad.write_text("{not json", encoding="utf-8")
            latin = Path(folder) / "latin.ore"
            latin.write_bytes(b'{"a": "\xe9"}')
            cases = [Path(folder) / "missing.ore", bad, latin, "{not json", "[1, 2]", "nan", '{"a": NaN}', b"\xff\xfe"]
            for case in cases:
                with self.subTest(str(case)[:30]):
                    with self.assertRaises(OreInputError):
                        load(case)

    def test_message_names_the_file(self):
        try:
            load("no-such-file.ore")
        except OreInputError as exc:
            self.assertIn("no-such-file.ore", str(exc))
            self.assertEqual(exc.path, "no-such-file.ore")


@unittest.skipUnless(HAVE_SCHEMA, "jsonschema not installed")
class Validate(unittest.TestCase):
    def test_examples_are_schema_valid(self):
        for f in EXAMPLES:
            with self.subTest(f.name):
                self.assertEqual(validate(load(f)), [])

    def test_agrees_with_the_reference_schema_flags(self):
        files = sorted(INVALID.glob("*.ore"))
        self.assertTrue(files)
        for f in files:
            expected = json.loads(f.with_suffix(".lint.json").read_text(encoding="utf-8"))["schemaValid"]
            with self.subTest(f.name):
                try:
                    deal = load(f)
                except OreInputError:
                    # not-object.ore: valid JSON that is not an object. load() refuses it
                    # (an unusable input), but the schema flag still says "invalid", so
                    # validate the raw JSON instead.
                    deal = json.loads(f.read_text(encoding="utf-8"))
                self.assertEqual(validate(deal) == [], expected)

    def test_issue_shape(self):
        deal = load(INVALID / "enum-value-unknown.ore")
        issues = validate(deal)
        self.assertTrue(issues)
        for issue in issues:
            self.assertEqual(set(issue), {"severity", "code", "message", "path"})
            self.assertEqual(issue["severity"], "error")
            self.assertEqual(issue["code"], "schema")
            self.assertTrue(issue["path"].startswith("/"))
        self.assertIn("/rentRoll/leases/0/baseRent/unit", [i["path"] for i in issues])

    def test_non_object_and_missing_required(self):
        self.assertEqual(validate([])[0]["path"], "/")
        self.assertEqual(validate({})[0]["code"], "schema")

    def test_tiny_snippet_validates(self):
        self.assertEqual(validate(TINY), [])
        self.assertEqual([i["code"] for i in check(TINY)], ["advice", "advice"])  # warnings only
        self.assertEqual(ore_format.compute_all(TINY)["occupancy"]["buildingSF"], 10000)

    def test_check_is_validate_then_lint(self):
        deal = load(INVALID / "lease-id-duplicate.ore")
        self.assertEqual(check(deal), validate(deal) + lint(deal))

    def test_schema_error_message_is_bounded(self):
        deal = json.loads(json.dumps(TINY))
        deal["property"]["name"] = 5
        deal["property"]["x" * 400] = 1
        for issue in validate(deal):
            self.assertLessEqual(len(issue["message"]), 300)


class CheckWithoutSchema(unittest.TestCase):
    def test_lint_only_with_a_note(self):
        from unittest import mock

        with mock.patch("ore_format.io.jsonschema_available", return_value=False):
            issues = check(load(INVALID / "lease-id-duplicate.ore"))
        self.assertEqual(issues[0]["code"], "schema_skipped")
        self.assertEqual(issues[0]["severity"], "warning")
        self.assertEqual(issues[1:], lint(load(INVALID / "lease-id-duplicate.ore")))


class Metadata(unittest.TestCase):
    def test_version_matches_pyproject(self):
        text = (ROOT / "python" / "pyproject.toml").read_text(encoding="utf-8")
        declared = re.search(r'^version = "([^"]+)"', text, re.M).group(1)
        if ore_format.__version__ == "0+unknown":
            self.skipTest("ore-format is not installed (pip install ./python)")
        self.assertEqual(ore_format.__version__, declared)

    def test_engine_version_follows_the_reference_engine(self):
        # ENGINE_VERSION is the reference engine's, not this package's version.
        ts = (ROOT / "engine" / "src" / "index.ts").read_text(encoding="utf-8")
        reference = re.search(r'export const ENGINE_VERSION = "([^"]+)"', ts).group(1)
        self.assertEqual(ore_format.ENGINE_VERSION, reference)
        self.assertEqual(ore_format.compute_all(load(EXAMPLES[0]))["engineVersion"], reference)

    def test_typed_package(self):
        self.assertTrue((ROOT / "python" / "src" / "ore_format" / "py.typed").is_file())

    def test_public_functions_are_annotated(self):
        import inspect

        from ore_format import frames, io

        for module in (io, frames):
            for name, fn in vars(module).items():
                if inspect.isfunction(fn) and not name.startswith("_") and fn.__module__ == module.__name__:
                    with self.subTest(f"{module.__name__}.{name}"):
                        self.assertIn("return", fn.__annotations__)
                        params = [p for p in inspect.signature(fn).parameters]
                        self.assertTrue(all(p in fn.__annotations__ for p in params))

    def test_results_stay_plain_dicts(self):
        out = ore_format.compute_all(load(EXAMPLES[0]))
        self.assertIs(type(out), dict)
        self.assertIs(type(out["warnings"]), list)


if __name__ == "__main__":
    unittest.main()
