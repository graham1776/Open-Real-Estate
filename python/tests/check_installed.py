"""Smoke test for an INSTALLED ore-format (run from CI after `pip install ./python[all]`).

Runs from a temporary directory with `python -I`, so nothing is imported from the
source tree: it fails if package data (schemas, py.typed) or the console script
did not make it into the installed package.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE = r"""
import json, sys
from pathlib import Path
import ore_format
pkg = Path(ore_format.__file__).parent
assert "site-packages" in str(pkg).replace("\\", "/") or "dist-packages" in str(pkg).replace("\\", "/"), pkg
assert (pkg / "py.typed").exists(), "py.typed missing"
assert len(list((pkg / "schema").glob("*.schema.json"))) >= 8, "schemas missing"
assert ore_format.__version__ != "0+unknown", ore_format.__version__
deal = ore_format.load(sys.argv[1])
assert ore_format.validate(deal) == [], "validate"
assert ore_format.compute_all(deal)["cashFlows"]["annual"], "compute"
print("installed ok", ore_format.__version__)
"""


def main():
    example = str(ROOT / "examples" / "single-tenant-nnn.ore")
    with tempfile.TemporaryDirectory() as tmp:
        out = subprocess.run([sys.executable, "-I", "-c", CODE, example], cwd=tmp, capture_output=True, text=True)
        print(out.stdout + out.stderr)
        if out.returncode != 0:
            sys.exit("installed package check failed")
        script = shutil.which("ore-py")
        if script is None:
            sys.exit("console script ore-py not on PATH")
        out = subprocess.run([script, "lint", example], cwd=tmp, capture_output=True, text=True)
        print(out.stdout + out.stderr)
        if out.returncode != 0:
            sys.exit("ore-py lint failed")
        out = subprocess.run([sys.executable, "-m", "ore_format", "compute", example], cwd=tmp, capture_output=True)
        golden = (ROOT / "engine" / "golden" / "single-tenant-nnn.golden.json").read_bytes().replace(b"\r\n", b"\n")
        if out.returncode != 0 or out.stdout.replace(b"\r\n", b"\n") != golden:
            sys.exit("python -m ore_format compute does not equal the golden file")
    print("installed package check passed")


if __name__ == "__main__":
    main()
