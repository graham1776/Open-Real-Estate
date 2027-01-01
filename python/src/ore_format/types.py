"""Type definitions for the ORE Python port.

At runtime every result is a plain `dict` (or `list`); these `TypedDict`s only
describe their shape for type checkers. Deals and engine outputs are JSON
objects, so they are typed as `dict[str, Any]`.
"""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict

Deal = Dict[str, Any]
"""One `.ore` file as parsed JSON."""

Output = Dict[str, Any]
"""What `compute_all` returns: the structure of the reference engine's computeAll()."""


class _IssueRequired(TypedDict):
    severity: str
    code: str
    message: str


class Issue(_IssueRequired, total=False):
    """One lint or schema problem. `severity` is "error" or "warning"; `path` is a
    JSON Pointer such as `/rentRoll/leases/0/leasedSF` ("/" for the file as a whole)."""

    path: str


class Warning(TypedDict):  # noqa: A001 (the engine's own name for these)
    """A methodology note in `Output["warnings"]`."""

    code: str
    message: str


class PortfolioEntry(TypedDict):
    """One deal for `compute_portfolio`."""

    label: str
    deal: Deal


IssueList = List[Issue]
