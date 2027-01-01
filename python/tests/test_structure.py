"""Keeps the Python port shaped like the TypeScript engine it mirrors.

Every top-level function in engine/src/index.ts must have a Python counterpart (same name in
snake_case, with or without a leading underscore) in engine.py or lint.py, unless it is on the
allowlist below with a reason. A new TypeScript function with no Python twin fails here, so a
change to the reference engine cannot be ported by accident and forgotten.
"""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TS = ROOT / "engine" / "src" / "index.ts"
PY_FILES = [ROOT / "python" / "src" / "ore_format" / name for name in ("engine.py", "lint.py")]

# TypeScript name -> (Python name, why it is not a plain snake_case twin)
RENAMED = {
    "jsonPointer": ("_pointer", "takes path segments instead of a joined string"),
    "lintIssue": ("_issue", "shorter name in the Python lint module"),
}
# TypeScript name -> why there is no Python function of that name
INLINED = {
    "leasingProfilesOf": "inlined in lint(): the leasingProfiles lookup (lint.py, first lines of lint())",
    "expenseIdsOf": "inlined in lint(): the expense-id set is a one-line comprehension",
}


def snake(name):
    """camelCase to snake_case; a run of capitals (DCF, NOI) is one word."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return name.lower()


def ts_functions():
    text = TS.read_text(encoding="utf-8")
    return re.findall(r"^(?:export )?function ([A-Za-z0-9_]+)\(", text, re.M)


def py_functions():
    names = set()
    for path in PY_FILES:
        names.update(re.findall(r"^def ([A-Za-z0-9_]+)\(", path.read_text(encoding="utf-8"), re.M))
    return names


class EveryTypeScriptFunctionHasATwin(unittest.TestCase):
    def test_found_the_functions(self):
        self.assertGreater(len(ts_functions()), 40, "the regex found too few functions; did the TypeScript source move?")

    def test_each_has_a_python_counterpart(self):
        have = py_functions()
        missing = []
        for name in ts_functions():
            if name in INLINED:
                continue
            want = RENAMED.get(name, (snake(name), ""))[0]
            if want not in have and "_" + want not in have and want.lstrip("_") not in have:
                missing.append(f"{name} -> {want}")
        self.assertEqual(missing, [], "TypeScript functions with no Python counterpart (port them, or list them in test_structure.py with a reason)")

    def test_allowlists_are_not_stale(self):
        names = set(ts_functions())
        have = py_functions()
        for name in list(RENAMED) + list(INLINED):
            self.assertIn(name, names, f"{name} is on an allowlist but no longer in index.ts")
        for name, (twin, _) in RENAMED.items():
            self.assertIn(twin, have, f"{name} is said to be {twin} in Python, which does not exist")
        for name in INLINED:
            self.assertNotIn(snake(name), have | {n.lstrip("_") for n in have}, f"{name} now has a Python twin: remove it from INLINED")


if __name__ == "__main__":
    unittest.main()
