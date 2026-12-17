"""Read `.ore` files, validate them against the JSON Schema, check them.

`load` and `check` need nothing beyond the standard library; `validate` uses the
optional `jsonschema` package (`pip install ore-format[validate]`).
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Union

from .errors import OreInputError
from .lint import lint
from .types import Deal, Issue

_SCHEMA_ID = "https://oreformat.org/schema/0.1.0/ore.schema.json"
_MAX_MESSAGE = 300


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def load(source: Union[str, bytes, "os.PathLike[str]"]) -> Deal:
    """Read a deal from a path to a `.ore` / `.ore.json` file (UTF-8) or from JSON text.

    A string that starts with `{` (after whitespace) is JSON text; any other string,
    and any `Path`, is a file path. Raises `OreInputError` if the file cannot be
    read, is not valid JSON, or is not a JSON object.
    """
    label = ""
    if isinstance(source, bytes):
        text = source
    elif isinstance(source, str) and source.lstrip("\ufeff \t\r\n").startswith(("{", "[")):
        text = source
    else:
        path = Path(source)
        label = str(path)
        try:
            text = path.read_bytes()
        except OSError as exc:
            raise OreInputError(f"cannot read file ({exc.strerror or exc})", label) from None
    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8-sig")
        elif text.startswith("\ufeff"):
            text = text[1:]
        deal = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise OreInputError(f"not valid UTF-8 JSON ({exc})", label) from None
    if not isinstance(deal, dict):
        raise OreInputError("the file is not a JSON object", label)
    return deal


def _pointer(segments: Any) -> str:
    return "/" + "/".join(str(s).replace("~", "~0").replace("/", "~1") for s in segments)


@lru_cache(maxsize=1)
def _validator() -> Any:
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
    except ImportError:
        raise ImportError(
            "ore_format.validate() needs the optional 'jsonschema' package: "
            "pip install 'ore-format[validate]'"
        ) from None
    folder = resources.files("ore_format").joinpath("schema")
    resource_list = []
    for item in sorted(folder.iterdir(), key=lambda p: p.name):
        if item.name.endswith(".schema.json"):
            contents = json.loads(item.read_text(encoding="utf-8"))
            resource_list.append((contents["$id"], Resource.from_contents(contents)))
    registry: Any = Registry().with_resources(resource_list)
    root = registry.get(_SCHEMA_ID).contents
    return Draft202012Validator(root, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER)


def jsonschema_available() -> bool:
    """True if `validate()` can run (the optional `jsonschema` package is installed)."""
    try:
        _validator()
    except ImportError:
        return False
    return True


def validate(deal: Any) -> "list[Issue]":
    """JSON Schema problems in `deal`, as issues: severity "error", code "schema".

    Same shape as `lint()` issues. An empty list means the schema accepts the file;
    it does not mean `lint()` is clean (lint checks cross-field rules the schema
    cannot express). Needs `pip install ore-format[validate]`.
    """
    validator = _validator()
    errors = sorted(validator.iter_errors(deal), key=lambda e: (_pointer(e.absolute_path), e.message))
    issues: "list[Issue]" = []
    for e in errors:
        message = e.message if len(e.message) <= _MAX_MESSAGE else e.message[: _MAX_MESSAGE - 3] + "..."
        issues.append({"severity": "error", "code": "schema", "message": message, "path": _pointer(e.absolute_path)})
    return issues


def check(deal: Any) -> "list[Issue]":
    """`validate(deal)` then `lint(deal)`, in one list.

    Without `jsonschema` installed, only lint runs and a warning with code
    "schema_skipped" says so.
    """
    issues: "list[Issue]" = []
    if jsonschema_available():
        issues.extend(validate(deal))
    else:
        issues.append({
            "severity": "warning",
            "code": "schema_skipped",
            "message": "JSON Schema validation skipped: install it with pip install 'ore-format[validate]'.",
            "path": "/",
        })
    issues.extend(lint(deal))
    return issues
