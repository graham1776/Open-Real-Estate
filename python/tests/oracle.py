"""Calls the TypeScript reference engine (python/tests/ts_oracle.mjs) from the Python tests."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "python" / "tests" / "ts_oracle.mjs"
DIST = ROOT / "engine" / "dist" / "index.js"


def available():
    """True when node and the built reference engine are both present."""
    return shutil.which("node") is not None and DIST.exists()


def skip_reason():
    if shutil.which("node") is None:
        return "node is not installed, so there is no reference engine to compare against"
    if not DIST.exists():
        return "engine/dist is missing: run `npm run build` to compare against the reference engine"
    return ""


requires_reference = unittest.skipUnless(available(), skip_reason())


def ask(op, **payload):
    """One request to the reference engine; returns its decoded answer."""
    run = subprocess.run(["node", str(SCRIPT)], input=json.dumps({"op": op, **payload}),
                         capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    if run.returncode != 0:
        raise RuntimeError(f"reference engine failed: {run.stderr.strip()}")
    return json.loads(run.stdout)
