"""The schema copies shipped inside the package must match spec/schema exactly."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "spec" / "schema"
VENDORED = ROOT / "python" / "src" / "ore_format" / "schema"


def lf(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


@unittest.skipUnless(SPEC.is_dir(), "run from a repository checkout")
class SchemaSync(unittest.TestCase):
    def test_same_files(self):
        self.assertEqual(sorted(p.name for p in SPEC.glob("*.json")), sorted(p.name for p in VENDORED.glob("*.json")))

    def test_same_bytes(self):
        for spec in sorted(SPEC.glob("*.json")):
            with self.subTest(spec.name):
                self.assertEqual(lf(VENDORED / spec.name), lf(spec), f"copy {spec.name} into python/src/ore_format/schema/ (LF line endings)")

    def test_vendored_copies_are_lf(self):
        # The working tree may carry CRLF (core.autocrlf on Windows); what matters
        # is the committed blob. Skip when this is not a git checkout.
        import shutil
        import subprocess

        if shutil.which("git") is None:
            self.skipTest("git not available")
        for path in VENDORED.glob("*.json"):
            with self.subTest(path.name):
                out = subprocess.run(["git", "-C", str(VENDORED), "cat-file", "-p", f":0:./{path.name}"], capture_output=True)
                if out.returncode != 0:
                    self.skipTest("not a git checkout")
                self.assertNotIn(b"\r", out.stdout)

    def test_ids_match_the_schema_urls(self):
        import json

        for path in VENDORED.glob("*.json"):
            with self.subTest(path.name):
                self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["$id"].endswith("/" + path.name))


if __name__ == "__main__":
    unittest.main()
