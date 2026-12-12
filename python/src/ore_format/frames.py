"""Cash-flow tables as pandas DataFrames. Needs: pip install ore-format[pandas]."""

from __future__ import annotations

from .engine import build_model, compute_all


def annual_frame(deal):
    """The annual cash-flow table over the hold, one row per analysis year."""
    import pandas as pd

    return pd.DataFrame(compute_all(deal)["cashFlows"]["annual"]).set_index("year")


def monthly_frame(deal, horizon=None):
    """The unrounded monthly model, one row per analysis month (starting at 1)."""
    import pandas as pd

    if horizon is None:
        dcf = (deal.get("valuation") or {}).get("dcf")
        hold = 12 if dcf is None else dcf.get("holdPeriodMonths") or dcf["holdPeriodYears"] * 12
        horizon = max(hold + 36, 48)
    frame = pd.DataFrame(build_model(deal, horizon))
    frame.index = pd.RangeIndex(1, horizon + 1, name="month")
    return frame
