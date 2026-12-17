"""Cash-flow tables as pandas DataFrames. Needs: pip install ore-format[pandas].

Column names are the engine's output keys (camelCase), so a frame lines up with
`compute_all(deal)["cashFlows"]["annual"]`. Units: money is dollars per period
(per year in the annual frame, per month in the monthly frame); `...SF` is square
feet; `...Percent` is a percentage number (6.5 means 6.5 percent), as in the
engine output. Signs follow `compute_all`: revenue lines are positive and the
deduction lines (`freeRent`, `absorptionVacancy`, `generalVacancy`, `creditLoss`,
`operatingExpenses`, `managementFee`, `belowTheLine`, `tiCosts`, `lcCosts`) are
negative or zero.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .engine import _horizon_for as _engine_horizon_for
from .engine import build_model, compute_all
from .errors import OreInputError
from .types import Deal

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd


def _pandas() -> Any:
    try:
        import pandas
    except ImportError:
        raise ImportError(
            "ore_format.frames needs pandas: pip install 'ore-format[pandas]'"
        ) from None
    return pandas


def _horizon_for(deal: Deal) -> int:
    """Months of the monthly model for this deal (the engine's own rule)."""
    return _engine_horizon_for((deal.get("valuation") or {}).get("dcf"))


def annual_frame(deal: Deal) -> "pd.DataFrame":
    """The annual cash-flow table over the hold, indexed by `year` (1, 2, ...).

    The rows of `compute_all(deal)["cashFlows"]["annual"]`: whole-dollar integers
    (int64), `months` (int64) and the `...Percent` columns (float64, NaN where the
    engine gives none). Deductions carry the engine's signs (negative).
    """
    pd = _pandas()
    frame = pd.DataFrame(compute_all(deal)["cashFlows"]["annual"]).set_index("year")
    for column in frame.columns:
        frame[column] = frame[column].astype("float64" if column.endswith("Percent") else "int64")
    return frame


# model key -> (engine output column, sign applied to the model value); mirrors annual_table()
_MONTHLY_COLUMNS = (
    ("sched", "scheduledBaseRent", 1),
    ("free", "freeRent", -1),
    ("recoveries", "expenseRecoveries", 1),
    ("generalVacancyLoss", "generalVacancy", -1),
    ("creditLoss", "creditLoss", -1),
    ("egr", "effectiveGrossRevenue", 1),
    ("opexFixed", "operatingExpenses", -1),
    ("mgmtFee", "managementFee", -1),
    ("noi", "noi", 1),
    ("belowLine", "belowTheLine", -1),
    ("ti", "tiCosts", -1),
    ("lc", "lcCosts", -1),
    ("cashFlow", "cashFlow", 1),
)


def monthly_frame(deal: Deal, horizon: "int | None" = None) -> "pd.DataFrame":
    """The unrounded monthly model, one row per analysis month, indexed by `month` (1, 2, ...).

    Columns are float64 dollars per month, named and signed like the annual frame
    (so summing twelve months of a column gives that year's annual value before
    rounding), plus `potentialBaseRent` (rent if fully leased) and `occupiedSF`.
    `horizon` is the number of months; the default is the hold plus 36 months, at
    least 48, which is what the engine models.
    """
    pd = _pandas()
    if horizon is None:
        horizon = _horizon_for(deal)
    model = build_model(deal, horizon)
    data = {name: [sign * float(v) + 0.0 for v in model[key]] for key, name, sign in _MONTHLY_COLUMNS}
    data["absorptionVacancy"] = [-(float(p) - float(s) - float(f)) + 0.0 for p, s, f in zip(model["pot"], model["sched"], model["free"])]
    data["potentialBaseRent"] = [float(v) for v in model["pot"]]
    data["occupiedSF"] = [float(v) for v in model["occSF"]]
    order = ["scheduledBaseRent", "freeRent", "absorptionVacancy", "expenseRecoveries", "generalVacancy", "creditLoss",
             "effectiveGrossRevenue", "operatingExpenses", "managementFee", "noi", "belowTheLine", "tiCosts", "lcCosts",
             "cashFlow", "potentialBaseRent", "occupiedSF"]
    frame = pd.DataFrame(data, columns=order, dtype="float64")
    frame.index = pd.RangeIndex(1, horizon + 1, name="month")
    return frame


def rent_roll_frame(deal: Deal) -> "pd.DataFrame":
    """One row per lease in the file, indexed by `leaseId`.

    Columns: `tenant` (name), `suite`, `leasedSF` (float64 square feet),
    `commencementDate` and `expirationDate` (ISO date strings), `rentUnit` (the
    file's `baseRent.unit`, for example per_sf_per_month) and `currentRent` (the
    `baseRent` step in force on `rentRoll.asOfDate`, in `rentUnit`; the first step
    if none has started). Read straight from the file: nothing is computed.
    """
    pd = _pandas()
    roll = deal.get("rentRoll")
    if not isinstance(roll, dict) or not isinstance(roll.get("leases"), list):
        raise OreInputError("rentRoll.leases is required", "rentRoll.leases")
    as_of = roll.get("asOfDate") or ""
    rows = []
    for i, lease in enumerate(roll["leases"]):
        base = lease.get("baseRent") or {}
        steps = base.get("schedule") or []
        started = [s for s in steps if str(s.get("startDate", "")) <= as_of]
        step = (started[-1] if started else steps[0]) if steps else {}
        tenant = lease.get("tenant")
        rows.append({
            "leaseId": lease.get("leaseId"),
            "tenant": tenant.get("name") if isinstance(tenant, dict) else tenant,
            "suite": lease.get("suite"),
            "leasedSF": lease.get("leasedSF"),
            "commencementDate": lease.get("commencementDate"),
            "expirationDate": lease.get("expirationDate"),
            "rentUnit": base.get("unit"),
            "currentRent": step.get("amount"),
        })
    columns = ["leaseId", "tenant", "suite", "leasedSF", "commencementDate", "expirationDate", "rentUnit", "currentRent"]
    frame = pd.DataFrame(rows, columns=columns)
    frame["leasedSF"] = frame["leasedSF"].astype("float64")
    frame["currentRent"] = frame["currentRent"].astype("float64")
    return frame.set_index("leaseId")


def sensitivity_frame(deal: Deal) -> "pd.DataFrame":
    """The DCF value grid: rows are discount rates, columns are exit cap rates.

    Index `discountRatePercent`, columns `exitCapRatePercent` (both percentage
    numbers); values are indicated values in whole dollars (int64). Raises
    `OreInputError` if the file has no DCF. When the terminal value does not use
    an exit cap (the engine reports `exitCapRatesPercent: null`, for example a
    land-residual terminal value), there is one column, named `indicatedValue`.
    """
    pd = _pandas()
    grid = compute_all(deal)["sensitivity"]
    if grid is None:
        raise OreInputError("the file has no valuation.dcf, so there is no sensitivity table", "valuation.dcf")
    frame = pd.DataFrame(
        grid["values"],
        index=pd.Index(grid["discountRatesPercent"], name="discountRatePercent", dtype="float64"),
        columns=(
            pd.Index(grid["exitCapRatesPercent"], name="exitCapRatePercent", dtype="float64")
            if grid["exitCapRatesPercent"] is not None
            else pd.Index(["indicatedValue"], name="exitCapRatePercent")
        ),
    )
    return frame.astype("int64")
