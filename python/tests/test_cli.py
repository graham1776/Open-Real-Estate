"""`python -m ore_format` / ore-py."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "python" / "src"
sys.path.insert(0, str(SRC))

from ore_format import compute_all, load, to_json  # noqa: E402
from ore_format.cli import main  # noqa: E402
from ore_format.io import jsonschema_available  # noqa: E402

EXAMPLE = ROOT / "examples" / "value-add-rollover.ore"
GOLDEN = ROOT / "engine" / "golden" / "value-add-rollover.golden.json"
INVALID = ROOT / "engine" / "golden" / "invalid"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main([str(a) for a in argv])
        except SystemExit as exc:  # argparse usage errors
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def test_lint_clean_file(self):
        code, out, _ = run("lint", EXAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("ok", out)

    def test_lint_error_exits_1(self):
        code, out, _ = run("lint", INVALID / "lease-id-duplicate.ore")
        self.assertEqual(code, 1)
        self.assertIn("error", out)

    def test_lint_warning_only_exits_0(self):
        code, out, _ = run("lint", INVALID / "leasing-profile-unused.ore")
        self.assertEqual(code, 0)
        self.assertIn("warning", out)

    def test_several_files_worst_status_wins(self):
        code, out, _ = run("lint", EXAMPLE, INVALID / "lease-id-duplicate.ore")
        self.assertEqual(code, 1)
        self.assertEqual(len(out.splitlines()) >= 2, True)

    def test_compute_prints_the_reference_text(self):
        code, out, _ = run("compute", EXAMPLE)
        self.assertEqual(code, 0)
        self.assertEqual(out.rstrip("\n"), to_json(compute_all(load(EXAMPLE))))
        self.assertEqual(out.rstrip("\n"), GOLDEN.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n"))

    def test_unreadable_file_is_one_line_no_traceback(self):
        code, out, err = run("compute", "no-such-file.ore")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("no-such-file.ore", err)
        self.assertNotIn("Traceback", err)

    def test_invalid_json_file(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.ore"
            bad.write_text("{oops", encoding="utf-8")
            code, _, err = run("lint", bad)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_input_error_from_the_engine_is_one_line(self):
        from unittest import mock

        from ore_format import OreInputError

        raising = mock.Mock(side_effect=OreInputError("is required", "rentRoll"))
        with mock.patch("ore_format.cli.compute_all", raising):
            code, out, err = run("compute", EXAMPLE)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.strip(), "ore-py: rentRoll: is required")

    def test_usage_errors_exit_2(self):
        self.assertEqual(run()[0], 2)
        self.assertEqual(run("frames", EXAMPLE)[0], 2)  # needs --annual or --monthly

    @unittest.skipUnless(jsonschema_available(), "jsonschema not installed")
    def test_validate_and_check(self):
        self.assertEqual(run("validate", EXAMPLE)[0], 0)
        code, out, _ = run("validate", INVALID / "unknown-field.ore")
        self.assertEqual(code, 1)
        self.assertIn("schema", out)
        self.assertEqual(run("check", INVALID / "unknown-field.ore")[0], 1)

    def test_validate_without_jsonschema(self):
        from unittest import mock

        with mock.patch("ore_format.cli.jsonschema_available", return_value=False):
            code, _, err = run("validate", EXAMPLE)
        self.assertEqual(code, 2)
        self.assertIn("ore-format[validate]", err)

    def test_frames_csv(self):
        try:
            import pandas  # noqa: F401
        except ImportError:
            self.skipTest("pandas not installed")
        code, out, _ = run("frames", EXAMPLE, "--annual")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("year,months,scheduledBaseRent"))
        self.assertEqual(len(lines) - 1, len(compute_all(load(EXAMPLE))["cashFlows"]["annual"]))
        code, out, _ = run("frames", EXAMPLE, "--monthly")
        self.assertTrue(out.startswith("month,scheduledBaseRent"))

    def test_python_dash_m_entry_point(self):
        env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run([sys.executable, "-m", "ore_format", "lint", str(EXAMPLE)], capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ok", done.stdout)
        done = subprocess.run([sys.executable, "-m", "ore_format", "--version"], capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0)
        self.assertTrue(done.stdout.startswith("ore-py "))


if __name__ == "__main__":
    unittest.main()
