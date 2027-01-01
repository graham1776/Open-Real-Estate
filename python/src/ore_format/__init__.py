"""ORE (Open Real Estate): Python port of the reference calculation engine.

Public API: `load`, `validate`, `check`, `lint`, `compute_all`, `compute_portfolio`,
`build_model`, `to_json`. Results are plain dicts and lists (see `ore_format.types`).
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version as _version
from typing import Callable, Dict, List, Sequence

from . import engine as _engine
from . import jscompat as _jscompat
from . import lint as _lint_module
from .errors import OreInputError
from .io import check, load, validate
from .types import Deal, Issue, Output, PortfolioEntry

try:
    __version__ = _version("ore-format")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

ENGINE_VERSION: str = _engine.ENGINE_VERSION
"""The reference engine's version, the `engineVersion` in every output. It moves with
the TypeScript engine's behaviour, not with this package's releases (`__version__`)."""

# Typed names for the engine's functions; the objects themselves are unchanged.
compute_all: Callable[[Deal], Output] = _engine.compute_all
compute_portfolio: Callable[[Sequence[PortfolioEntry]], Output] = _engine.compute_portfolio
build_model: Callable[..., Dict[str, List[float]]] = _engine.build_model
lint: Callable[[Deal], List[Issue]] = _lint_module.lint
to_json: Callable[..., str] = _jscompat.to_json

__all__ = [
    "ENGINE_VERSION",
    "OreInputError",
    "__version__",
    "build_model",
    "check",
    "compute_all",
    "compute_portfolio",
    "lint",
    "load",
    "to_json",
    "validate",
]
