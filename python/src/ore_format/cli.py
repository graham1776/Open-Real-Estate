"""Command line: `python -m ore_format ...` or `ore-py ...`.

Exit status: 0 when nothing is wrong, 1 when any error-severity issue was
reported, 2 when a file or option could not be used (unreadable file, invalid
JSON, missing optional package, bad usage).
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable, List, Optional, Sequence

from . import __version__
from .engine import compute_all
from .errors import OreInputError
from .io import check, jsonschema_available, load, validate
from .jscompat import to_json
from .lint import lint
from .types import Issue


def _report(name: str, issues: List[Issue]) -> bool:
    """Print issues one per line; return True if any is an error."""
    if not issues:
        print(f"{name}: ok")
        return False
    for issue in issues:
        print(f"{name}: {issue['severity']} {issue['code']} {issue.get('path', '')} {issue['message']}")
    return any(i["severity"] == "error" for i in issues)


def _each_file(files: Sequence[str], action: Callable[[str, Any], bool]) -> int:
    status = 0
    for name in files:
        try:
            if action(name, load(name)):
                status = max(status, 1)
        except OreInputError as exc:
            print(f"ore-py: {exc}", file=sys.stderr)
            status = 2
    return status


def _cmd_lint(args: argparse.Namespace) -> int:
    return _each_file(args.files, lambda name, deal: _report(name, lint(deal)))


def _cmd_validate(args: argparse.Namespace) -> int:
    if not jsonschema_available():
        print("ore-py: validate needs the optional jsonschema package: pip install 'ore-format[validate]'", file=sys.stderr)
        return 2
    return _each_file(args.files, lambda name, deal: _report(name, validate(deal)))


def _cmd_check(args: argparse.Namespace) -> int:
    return _each_file(args.files, lambda name, deal: _report(name, check(deal)))


def _cmd_compute(args: argparse.Namespace) -> int:
    def run(_name: str, deal: Any) -> bool:
        # write LF on every platform, so the output equals the golden files byte for byte
        text = to_json(compute_all(deal)) + "\n"
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is None:  # stdout replaced by a text stream (tests, notebooks)
            sys.stdout.write(text)
        else:
            sys.stdout.flush()
            buffer.write(text.encode("utf-8"))
            buffer.flush()
        return False

    return _each_file([args.file], run)


def _cmd_frames(args: argparse.Namespace) -> int:
    from . import frames

    def run(_name: str, deal: Any) -> bool:
        frame = frames.annual_frame(deal) if args.annual else frames.monthly_frame(deal)
        sys.stdout.write(frame.to_csv(lineterminator="\n"))
        return False

    try:
        return _each_file([args.file], run)
    except ImportError as exc:
        print(f"ore-py: {exc}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ore-py", description="ORE (Open Real Estate): Python reference engine.")
    parser.add_argument("--version", action="version", version=f"ore-py {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("lint", help="cross-field rules (no JSON Schema check)")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.set_defaults(run=_cmd_lint)

    p = sub.add_parser("validate", help="JSON Schema check (needs ore-format[validate])")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.set_defaults(run=_cmd_validate)

    p = sub.add_parser("check", help="validate, then lint")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.set_defaults(run=_cmd_check)

    p = sub.add_parser("compute", help="print every engine output as JSON, text-identical to the reference engine")
    p.add_argument("file", metavar="FILE")
    p.set_defaults(run=_cmd_compute)

    p = sub.add_parser("frames", help="print a cash-flow table as CSV (needs ore-format[pandas])")
    p.add_argument("file", metavar="FILE")
    kind = p.add_mutually_exclusive_group(required=True)
    kind.add_argument("--annual", action="store_true", help="one row per analysis year")
    kind.add_argument("--monthly", action="store_true", help="one row per analysis month, unrounded")
    p.set_defaults(run=_cmd_frames)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    return int(args.run(args))
