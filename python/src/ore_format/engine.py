"""ORE calculation engine: a Python port of engine/src/index.ts.

The TypeScript engine is the reference. This module follows it function for
function and in the same order of operations, so the two produce the same
numbers and the same warnings. Change them together.

Money is added left to right in explicit loops. Do not use sum() or math.fsum
on floats: both are more accurate than the reference and therefore different.

Presence is tested with "is not None": an empty object counts as present, as it
does in the reference.
"""

from __future__ import annotations

import math

from .errors import OreInputError
from .jscompat import NAN, div, js_floor, js_keys, js_number, js_round, power, round0, round2, truthy, utf16_key

ENGINE_VERSION = "0.1.0"


def _first(*values):
    """a ?? b ?? c"""
    for v in values:
        if v is not None:
            return v
    return None


def _obj(value):
    """value?.field chains: an absent object reads as an empty one."""
    return value if value is not None else {}


# ---------------------------------------------------------------- utilities

def _month_index(date_str, start_str):
    y, m = date_str.split("-")[:2]
    sy, sm = start_str.split("-")[:2]
    return (int(y) - int(sy)) * 12 + (int(m) - int(sm))


def _year_of(date_str):
    return int(date_str.split("-")[0])


def _monthly_total(amount, unit, sf):
    if unit == "per_sf_per_month":
        return amount * sf
    if unit == "per_sf_per_year":
        return (amount * sf) / 12
    if unit == "total_per_month":
        return amount
    if unit == "total_per_year":
        return amount / 12
    return NAN


def _rate_for_year(curve, year):
    if isinstance(curve, (int, float)):
        return curve
    rate = curve[0]["annualPercent"]
    for step in curve:
        if step["fromYear"] <= year:
            rate = step["annualPercent"]
    return rate


def _growth_factor(curve, m):
    """Compound growth from analysis start to month m (annual, on anniversaries)."""
    if curve is None:
        return 1
    f = 1
    for y in range(1, m // 12 + 1):
        f *= 1 + _rate_for_year(curve, y) / 100
    return f


def _sum(a, start, end):
    s = 0
    for i in range(max(0, start), min(len(a), end)):
        s += a[i]
    return s


_UNIT_BASED_GAP = "units are computed one lease at a time; unit-mix conventions (loss to lease, concessions, other income, per-unit metrics) are not modeled yet."
_OFFICE_GAP = "load factors (rentable vs usable area), expense gross-up to occupancy, and parking income are not modeled yet."
_PROPERTY_TYPE_GAPS = {
    "office": _OFFICE_GAP,
    "medical_office": _OFFICE_GAP,
    "life_science": _OFFICE_GAP,
    "retail": "percentage rent and recovery pools with anchor exclusions are not modeled yet.",
    "multifamily": _UNIT_BASED_GAP,
    "student_housing": _UNIT_BASED_GAP,
    "senior_housing": _UNIT_BASED_GAP,
    "manufactured_housing": _UNIT_BASED_GAP,
    "self_storage": _UNIT_BASED_GAP,
    "data_center": "power-based rent (per kW) and utility pass-throughs are not modeled yet.",
    "hospitality": "operating revenue (room rate and occupancy) is not modeled; only leases are computed.",
    "mixed_use": "conventions specific to each component (unit mix, percentage rent, load factors) are not modeled yet.",
    "other": "this property type has no engine conventions of its own.",
}


class Warnings:
    def __init__(self):
        self.list = []
        self._seen = set()

    def add(self, code, message, dedupe_key=None):
        key = dedupe_key if dedupe_key is not None else code + message
        if key in self._seen:
            return
        self._seen.add(key)
        self.list.append({"code": code, "message": message})


# ----------------------------------------------------------- space streams
#
# Each space produces monthly lists:
#   sched    expected base rent, unabated, for occupied months
#   free     expected abated rent
#   pot      potential base rent if fully occupied (vacancy base)
#   occSF    expected occupied SF
#   recovNNN expected SF recovering pro rata (NNN/NN)
#   recovMG  direct recovery dollars
#   ti, lc   leasing costs

_STREAM_KEYS = ("sched", "free", "pot", "occSF", "recovNNN", "recovMG", "ti", "lc")


def _empty_streams(h):
    return {k: [0] * h for k in _STREAM_KEYS}


def _add_into(dst, src, weight):
    # Mutates dst in place. src is often a memoized entry shared through
    # _rollover_streams, so it is only ever read here.
    for k in _STREAM_KEYS:
        # Adding an all-zero stream changes nothing, unless the weight is not finite
        # (JS gives inf * 0 = NaN): keep that case, it only arises from invalid input.
        if not math.isfinite(weight) or any(src[k]):
            dst[k][:] = [a + weight * b for a, b in zip(dst[k], src[k])]


class _Ctx:
    def __init__(self, deal, start, building_sf, horizon, warnings, cpi_annual_percent=None, tax_override=None):
        self.deal = deal
        self.start = start
        self.building_sf = building_sf
        self.horizon = horizon
        self.warnings = warnings
        self.cpi_annual_percent = cpi_annual_percent
        self.tax_override = tax_override  # (expenseId, baseAnnual) or None
        self.expense_cache = {}


def _start_of(deal):
    return _first(_obj(deal.get("valuation")).get("analysisStartDate"), deal["rentRoll"].get("asOfDate"))


def _growth_of(deal, key):
    return _obj(_obj(deal.get("marketAssumptions")).get("growth")).get(key)


def _profile_path(ctx, profile, *field):
    base = "marketAssumptions.leasingProfiles"
    for key, value in _profiles_of(ctx.deal).items():
        if value is profile:
            base += "." + key
            break
    return ".".join((base,) + field)


def _whole_months(value, ctx, profile, *field):
    """A month count as an int. A whole float (3.0) is accepted; a fractional one
    is not: the TypeScript engine mishandles it (it silently drops the new-tenant
    lease, upstream issue #93), so this port refuses it and names the field."""
    if isinstance(value, float):
        if value != value or math.isinf(value) or value != math.floor(value):
            raise OreInputError(
                f"{js_number(value)} is not supported: a fractional month count is not supported (see upstream issue #93); use a whole number of months.",
                _profile_path(ctx, profile, *field),
            )
        return int(value)
    return value


def _profiles_of(deal):
    return _obj(_obj(deal.get("marketAssumptions")).get("leasingProfiles"))


def _expense_items(deal):
    return _first(_obj(deal.get("expenses")).get("items"), [])


def _resolve_tax_reassessment(deal):
    valuation = _obj(deal.get("valuation"))
    tr = valuation.get("taxReassessment")
    if tr is None:
        return None
    price = valuation.get("purchasePrice")
    items = _expense_items(deal)
    if truthy(tr.get("expenseId")):
        item = next((i for i in items if i["expenseId"] == tr["expenseId"]), None)
    else:
        item = next((i for i in items if i.get("category") == "real_estate_taxes"), None)
    if item is None or price is None:
        return None
    sf = deal["property"]["physical"]["buildingSF"]
    current = item["amount"] * sf if item["amountUnit"] == "per_sf_per_year" else item["amount"]
    rate_derived = tr.get("effectiveTaxRatePercent") is None
    rate_pct = _first(tr.get("effectiveTaxRatePercent"), div(current, price) * 100)
    return {
        "expenseId": item["expenseId"],
        "ratePct": rate_pct,
        "baseAnnual": price * (rate_pct / 100),
        "currentAnnual": current,
        "reassessAcq": tr.get("reassessOnAcquisition") is not False,
        "reassessRev": tr.get("reassessAtReversion") is not False,
        "rateDerived": rate_derived,
    }


def _tax_override(reassess):
    if reassess is not None and reassess["reassessAcq"]:
        return (reassess["expenseId"], reassess["baseAnnual"])
    return None


def _item_growth_curve(deal, expense_id):
    item = next((i for i in _expense_items(deal) if i["expenseId"] == expense_id), None)
    if item is not None and item.get("growthOverridePercent") is not None:
        return item["growthOverridePercent"]
    return _growth_of(deal, "expenses")


def _escalation_factor(esc, months_into_lease, ctx):
    if esc is None or esc.get("type") == "none":
        return 1
    freq = _first(esc.get("frequencyMonths"), 12)
    k = js_floor(div(months_into_lease, freq))
    if k <= 0:
        return 1
    if esc.get("type") == "fixed_percent":
        return power(1 + _first(esc.get("rate"), 0) / 100, k)
    if esc.get("type") == "cpi":
        r = ctx.cpi_annual_percent
        if r is None:
            ctx.warnings.add("cpi_assumption_missing", "A lease escalates on CPI but marketAssumptions.growth.cpi is absent; 0% CPI assumed.")
            r = 0
        if esc.get("cpiFloorPercent") is not None:
            r = max(r, esc["cpiFloorPercent"])
        if esc.get("cpiCapPercent") is not None:
            r = min(r, esc["cpiCapPercent"])
        return power(1 + r / 100, k)
    return 1  # fixed_amount handled by caller (additive)


def _profile_for(ctx, space_type):
    profiles = _profiles_of(ctx.deal)
    keys = js_keys(profiles)
    if not keys:
        return None
    if space_type and profiles.get(space_type) is not None:
        return profiles[space_type]
    if space_type:
        ctx.warnings.add("space_type_unmapped", f'Space type "{space_type}" has no leasing profile; first profile ("{keys[0]}") applied.', "stu:" + space_type)
    elif len(keys) > 1:
        ctx.warnings.add("profile_fallback", f'Multiple leasing profiles and no space-type mapping for a lease; first profile ("{keys[0]}") applied.')
    return profiles[keys[0]]


def _rollover_profile_of(ctx, profile):
    """The profile for every rollover after the first lease a profile generates."""
    key = profile.get("rolloverProfile")
    if not key:
        return profile
    return _first(_profiles_of(ctx.deal).get(key), profile)


def _market_rate(profile, sf, m, ctx):
    base = _monthly_total(profile["marketRent"]["amount"], profile["marketRent"]["unit"], sf)
    return base * _growth_factor(_growth_of(ctx.deal, "marketRent"), m)


def _blended_market_monthly_rent(ctx, m):
    """Building market rent for month m, SF-weighted across the rent roll."""
    profiles = _profiles_of(ctx.deal)
    keys = js_keys(profiles)
    if not keys:
        return None
    num = 0
    den = 0
    spaces = [(lease["leasedSF"], lease.get("spaceType")) for lease in ctx.deal["rentRoll"]["leases"]]
    spaces += [(v["sf"], v.get("spaceType")) for v in _first(ctx.deal["rentRoll"].get("vacantSuites"), [])]
    for sf, space_type in spaces:
        p = _profile_for(ctx, space_type)
        if p is None:
            continue
        num += _market_rate(p, sf, m, ctx)
        den += sf
    if den <= 0:
        return _market_rate(profiles[keys[0]], ctx.building_sf, m, ctx)
    return (num / den) * ctx.building_sf


def _is_nnn(profile):
    return _first(profile.get("reimbursementStructure"), "nnn") in ("nnn", "nn")


def _rollover_streams(t, sf, profile, ctx, memo):
    """Expected-value stream from a rollover at month t, memoized per profile."""
    by_month = memo.setdefault(id(profile), {})
    cached = by_month.get(t)
    if cached is not None:
        return cached
    h = ctx.horizon
    out = _empty_streams(h)
    by_month[t] = out  # set before recursing
    if t >= h:
        return out
    nxt = _rollover_profile_of(ctx, profile)

    p = _first(profile.get("renewalProbabilityPercent"), 0) / 100
    term = profile["termMonths"]
    term = _whole_months(term, ctx, profile, "termMonths")
    downtime = _whole_months(_first(profile.get("downtimeMonths"), 0), ctx, profile, "downtimeMonths")
    nnn = _is_nnn(profile)
    if _first(profile.get("reimbursementStructure"), "nnn") == "mg":
        ctx.warnings.add("market_mg_simplified", "MG leasing profile: first-calendar-year base year means near-zero recoveries early in each market lease; engine models zero recoveries for market MG leases.")
    esc = profile.get("escalation")

    # renewal branch (weight p)
    if p > 0:
        br = _empty_streams(h)
        rate0 = (_first(profile.get("renewalRentPercentOfMarket"), 100) / 100) * _market_rate(profile, sf, t, ctx)
        renewal = _obj(profile.get("renewal"))
        free = _whole_months(_first(renewal.get("freeRentMonths"), 0), ctx, profile, "renewal", "freeRentMonths")
        _lease_segment(br, t, term, rate0, free, nnn, sf, esc, ctx)
        if t >= 0:  # a rollover before month 0 (lease already expired) books no cost
            br["ti"][t] += _first(renewal.get("tiPerSF"), 0) * sf
            br["lc"][t] += (_first(renewal.get("lcPercentOfRent"), 0) / 100) * _term_rent_total(rate0, esc, term, ctx)
        _add_into(br, _rollover_streams(t + term, sf, nxt, ctx, memo), 1)
        _add_into(out, br, p)

    # new-tenant branch (weight 1-p)
    if p < 1:
        bn = _empty_streams(h)
        for m in range(max(0, t), min(t + downtime, h)):
            bn["pot"][m] += _market_rate(profile, sf, m, ctx)  # downtime: potential rent, no occupancy
        s = t + downtime
        rate0 = _market_rate(profile, sf, min(s, h - 1), ctx)
        new = _obj(profile.get("newTenant"))
        free = _whole_months(_first(new.get("freeRentMonths"), 0), ctx, profile, "newTenant", "freeRentMonths")
        _lease_segment(bn, s, term, rate0, free, nnn, sf, esc, ctx)
        if 0 <= s < h:
            bn["ti"][s] += _first(new.get("tiPerSF"), 0) * sf
            bn["lc"][s] += (_first(new.get("lcPercentOfRent"), 0) / 100) * _term_rent_total(rate0, esc, term, ctx)
        _add_into(bn, _rollover_streams(s + term, sf, nxt, ctx, memo), 1)
        _add_into(out, bn, 1 - p)
    return out


def _resolve_renewal_option(lease, profile, expiry, ctx):
    """A stated-rent renewal option as a renewal-branch override, or None."""
    opt = next((o for o in _first(lease.get("options"), []) if o.get("type") == "renewal"), None)
    if opt is None:
        return None
    basis = _first(opt.get("rentBasis"), "market")
    if basis == "market":
        return None
    market = _market_rate(profile, lease["leasedSF"], expiry, ctx)
    if basis == "fixed":
        if opt.get("fixedRent") is None:
            return None
        opt_rent = _monthly_total(opt["fixedRent"], lease["baseRent"]["unit"], lease["leasedSF"])
    elif basis == "percent_of_market":
        if opt.get("percentOfMarket") is None:
            return None
        opt_rent = (opt["percentOfMarket"] / 100) * market
    else:
        return None
    if _first(opt.get("renewalCount"), 1) > 1:
        ctx.warnings.add("renewal_option_multiple", f"Lease {lease['leaseId']}: renewal option has renewalCount > 1; the engine applies the option terms to the first renewal only, then reverts to market.", "ropt-mult:" + lease["leaseId"])
    return {
        "leaseId": lease["leaseId"],
        "rate0": min(opt_rent, market),
        "termMonths": _first(opt.get("renewalTermMonths"), profile["termMonths"]),
        "isFixed": basis == "fixed",
        "belowMarket": opt_rent < market - 1e-6,
    }


def _rollover_with_renewal_option(t, sf, profile, ctx, memo, ov):
    """Rollover at a lease's own expiry when it holds a stated-rent renewal option."""
    h = ctx.horizon
    out = _empty_streams(h)
    if t >= h:
        return out
    nxt = _rollover_profile_of(ctx, profile)
    p = _first(profile.get("renewalProbabilityPercent"), 0) / 100
    term = _whole_months(profile["termMonths"], ctx, profile, "termMonths")
    downtime = _whole_months(_first(profile.get("downtimeMonths"), 0), ctx, profile, "downtimeMonths")
    nnn = _is_nnn(profile)

    if p > 0:
        br = _empty_streams(h)
        esc = None if ov["isFixed"] else profile.get("escalation")  # a fixed option holds flat
        renewal = _obj(profile.get("renewal"))
        free = _whole_months(_first(renewal.get("freeRentMonths"), 0), ctx, profile, "renewal", "freeRentMonths")
        _lease_segment(br, t, ov["termMonths"], ov["rate0"], free, nnn, sf, esc, ctx)
        if t >= 0:
            br["ti"][t] += _first(renewal.get("tiPerSF"), 0) * sf
            br["lc"][t] += (_first(renewal.get("lcPercentOfRent"), 0) / 100) * _term_rent_total(ov["rate0"], esc, ov["termMonths"], ctx)
        _add_into(br, _rollover_streams(t + ov["termMonths"], sf, nxt, ctx, memo), 1)
        _add_into(out, br, p)
    if p < 1:
        bn = _empty_streams(h)
        for m in range(max(0, t), min(t + downtime, h)):
            bn["pot"][m] += _market_rate(profile, sf, m, ctx)
        s = t + downtime
        rate0 = _market_rate(profile, sf, min(s, h - 1), ctx)
        new = _obj(profile.get("newTenant"))
        esc = profile.get("escalation")
        free = _whole_months(_first(new.get("freeRentMonths"), 0), ctx, profile, "newTenant", "freeRentMonths")
        _lease_segment(bn, s, term, rate0, free, nnn, sf, esc, ctx)
        if 0 <= s < h:
            bn["ti"][s] += _first(new.get("tiPerSF"), 0) * sf
            bn["lc"][s] += (_first(new.get("lcPercentOfRent"), 0) / 100) * _term_rent_total(rate0, esc, term, ctx)
        _add_into(bn, _rollover_streams(s + term, sf, nxt, ctx, memo), 1)
        _add_into(out, bn, 1 - p)
    if ov["belowMarket"] and p < 1:
        ctx.warnings.add("renewal_option_below_market", f"Lease {ov['leaseId']}: renewal option is below projected market at expiry; the renewal branch is modeled at the option rent, but renewal probability is the market profile's {js_number(js_round(p * 100))}% — a rational tenant is likelier to exercise an in-the-money option, so raise renewalProbabilityPercent to reflect it.", "ropt-bm:" + ov["leaseId"])
    return out


def _lease_segment(dst, start, term, rate0, free_months, nnn, sf, esc, ctx):
    """One occupied segment: escalated rent, free rent at start, occupancy, NNN share."""
    fixed_amount = esc is not None and esc.get("type") == "fixed_amount"
    for m in range(max(0, start), min(start + term, ctx.horizon)):
        t = m - start
        rate = rate0 * _escalation_factor(esc, t, ctx)
        if fixed_amount:
            rate = rate0
        dst["pot"][m] += rate
        dst["occSF"][m] += sf
        if nnn:
            dst["recovNNN"][m] += sf
        if t < free_months:
            dst["free"][m] += rate
        else:
            dst["sched"][m] += rate
    if fixed_amount:
        ctx.warnings.add("market_fixed_amount_escalation", "fixed_amount escalation on a leasing profile is modeled as flat rent; use fixed_percent for market profiles in v0.1.")


def _term_rent_total(rate0, esc, term, ctx):
    s = 0
    fixed_amount = esc is not None and esc.get("type") == "fixed_amount"
    for t in range(term):
        s += rate0 if fixed_amount else rate0 * _escalation_factor(esc, t, ctx)
    return s


# ------------------------------------------------------- in-place contracts

def _contract_rate(lease, m, ctx):
    sched = lease["baseRent"]["schedule"]
    unit = lease["baseRent"]["unit"]
    step = sched[0]
    found = False
    for s in sched:
        if _month_index(s["startDate"], ctx.start) <= m:
            step = s
            found = True
    if not found and m >= _month_index(lease["commencementDate"], ctx.start):
        ctx.warnings.add("schedule_starts_late", f"Lease {lease['leaseId']}: rent schedule starts after an analysis month; earliest step used.", "ssl:" + lease["leaseId"])
    rate = _monthly_total(step["amount"], unit, lease["leasedSF"])
    esc = lease.get("escalation")
    last = sched[-1]
    last_start = _month_index(last["startDate"], ctx.start)
    if esc is not None and esc.get("type") != "none" and last_start <= m:
        base = _monthly_total(last["amount"], unit, lease["leasedSF"])
        since = m - last_start
        if esc.get("type") == "fixed_amount":
            k = js_floor(div(since, _first(esc.get("frequencyMonths"), 12)))
            rate = base + _monthly_total(_first(esc.get("amount"), 0), unit, lease["leasedSF"]) * k
        else:
            rate = base * _escalation_factor(esc, since, ctx)
    return rate


def _abatement(lease, m, ctx):
    factor = 1
    abates_reimb = False
    for fr in _first(lease.get("freeRent"), []):
        if _month_index(fr["startDate"], ctx.start) <= m <= _month_index(fr["endDate"], ctx.start):
            pct = _first(fr.get("percentAbated"), 100) / 100
            factor *= 1 - pct
            if fr.get("abatesReimbursements"):
                abates_reimb = True
    return factor, abates_reimb


# --------------------------------------------------------------- expenses

def _is_controllable(item):
    if item.get("controllable") is not None:
        return item["controllable"]
    return item.get("category") not in ("real_estate_taxes", "insurance", "utilities")


def _expenses_at(ctx, m, exclude_ids=None):
    """Expenses for month m. Cached: the result depends only on ctx, m and the exclusions."""
    key = (m, tuple(exclude_ids) if exclude_ids is not None else None)
    cached = ctx.expense_cache.get(key)
    if cached is not None:
        return cached
    out = {
        "aboveFixed": 0,           # above-the-line non-fee expenses
        "recoverableFixed": 0,     # recoverable subset
        "recoverableControllable": 0,  # recoverable and cap-eligible
        "belowLine": 0,
        "mgmtPct": 0,              # all percent_of_egr items, as a fraction
        "pct": {"egr": 0, "rent": 0, "total": 0},     # percent items by fee base
        "pctRec": {"egr": 0, "rent": 0, "total": 0},  # recoverable subset
    }
    growth = _growth_of(ctx.deal, "expenses")
    for item in _expense_items(ctx.deal):
        if exclude_ids is not None and item["expenseId"] in exclude_ids:
            continue
        if item["amountUnit"] == "percent_of_egr":
            f = item["amount"] / 100
            basis = {"scheduled_rent": "rent", "scheduled_total": "total"}.get(item.get("percentOf"), "egr")
            out["mgmtPct"] += f
            out["pct"][basis] += f
            if item.get("recoverable"):
                out["pctRec"][basis] += f
            continue
        annual = item["amount"] * ctx.building_sf if item["amountUnit"] == "per_sf_per_year" else item["amount"]
        if ctx.tax_override is not None and item["expenseId"] == ctx.tax_override[0]:
            annual = ctx.tax_override[1]  # property tax reassessed to purchase price
        curve = _first(item.get("growthOverridePercent"), growth)
        monthly = (annual / 12) * _growth_factor(curve, m)
        if item.get("belowTheLine"):
            out["belowLine"] += monthly
        else:
            out["aboveFixed"] += monthly
            if item.get("recoverable"):
                out["recoverableFixed"] += monthly
                if _is_controllable(item):
                    out["recoverableControllable"] += monthly
    ctx.expense_cache[key] = out
    return out


def _lease_recov_base(ctx, m, lease):
    return _expenses_at(ctx, m, lease["reimbursement"].get("excludedExpenses"))["recoverableFixed"]


def _cap_ceilings_annual(ctx, lease, years):
    """Annual ceiling on a capped lease's recoverable controllable expenses, per year."""
    cap = lease["reimbursement"]["expenseCap"]
    excl = lease["reimbursement"].get("excludedExpenses")
    c = cap["capPercent"] / 100
    basis = _first(cap.get("basis"), "cumulative_compounded")
    base = cap.get("baseYearControllableAmount")
    if base is None:
        base = _expenses_at(ctx, 0, excl)["recoverableControllable"] * 12

    def actual(y):
        return _expenses_at(ctx, (y - 1) * 12, excl)["recoverableControllable"] * 12

    out = []
    if basis == "non_cumulative":
        prev_paid = base
        for y in range(1, years + 1):
            ceiling = base if y == 1 else prev_paid * (1 + c)
            out.append(ceiling)
            prev_paid = min(actual(y), ceiling)
    else:
        for y in range(1, years + 1):
            out.append(base * (1 + c * (y - 1)) if basis == "cumulative" else base * power(1 + c, y - 1))
    return out


# ------------------------------------------------------------ the model

def build_model(deal, horizon, warnings=None):
    """The monthly cash model: a dict of equal-length lists, one entry per month."""
    if warnings is None:
        warnings = Warnings()
    start = _start_of(deal)
    reassess = _resolve_tax_reassessment(deal)
    cpi = _growth_of(deal, "cpi")
    building_sf = deal["property"]["physical"]["buildingSF"]
    ctx = _Ctx(
        deal, start, building_sf, horizon, warnings,
        cpi_annual_percent=_rate_for_year(cpi, 1) if cpi is not None else None,
        tax_override=_tax_override(reassess),
    )
    valuation = _obj(deal.get("valuation"))
    if valuation.get("taxReassessment") is not None and reassess is None:
        warnings.add("tax_reassessment_skipped", "valuation.taxReassessment is set but could not be applied (needs valuation.purchasePrice and a real_estate_taxes expense or a matching expenseId).")
    elif reassess is not None and reassess["rateDerived"]:
        warnings.add("tax_rate_derived", f"Property-tax reassessment: effective rate derived from current taxes ÷ purchase price ({js_number(round2(reassess['ratePct']))}%); this assumes current taxes already reflect the price. State valuation.taxReassessment.effectiveTaxRatePercent for a long-held asset.")
    if cpi is not None and not isinstance(cpi, (int, float)):
        warnings.add("cpi_curve_flattened", "CPI growth curve provided; engine v0.1 applies the year-1 CPI rate to CPI lease escalations across all years.")
    fee_simple = valuation.get("interestAppraised") == "fee_simple"
    if fee_simple:
        warnings.add("fee_simple_basis", "interestAppraised is fee_simple: in-place leases are replaced with market terms from the analysis start.")

    total = _empty_streams(horizon)
    mg_recov = [0] * horizon
    contract_vs_market = [0] * horizon

    # --- in-place leases (or market terms throughout, if fee simple)
    for lease in deal["rentRoll"]["leases"]:
        profile = _profile_for(ctx, lease.get("spaceType"))
        memo = {}
        sf = lease["leasedSF"]
        if fee_simple:
            if profile is not None:
                _add_into(total, _rollover_streams(0, sf, profile, ctx, memo), 1)
            continue
        expiry = _month_index(lease["expirationDate"], ctx.start) + 1  # active through expiration month
        c0 = max(0, _month_index(lease["commencementDate"], ctx.start))
        reimb = lease["reimbursement"]
        share = _first(reimb.get("proRataSharePercent"), (sf / building_sf) * 100) / 100
        structure = reimb.get("structure")

        # MG / expense-stop base
        mg_base_monthly = None
        if structure == "mg":
            if reimb.get("expenseStopPerSF") is not None:
                mg_base_monthly = div((reimb["expenseStopPerSF"] * sf) / 12, share)
                warnings.add("mg_stop_applied", f"Lease {lease['leaseId']}: expense-stop recovery computed (share of recoverable expenses above ${js_number(reimb['expenseStopPerSF'])}/SF/yr).", "stop:" + lease["leaseId"])
            elif reimb.get("baseYearExpenseAmount") is not None:
                mg_base_monthly = reimb["baseYearExpenseAmount"] / 12
            elif reimb.get("baseYear") is not None:
                years_back = _year_of(ctx.start) - reimb["baseYear"]
                g = _rate_for_year(_first(_growth_of(deal, "expenses"), 0), 1)
                recov_now = _expenses_at(ctx, 0, reimb.get("excludedExpenses"))["recoverableFixed"]
                mg_base_monthly = div(recov_now, power(1 + g / 100, max(0, years_back)))
                warnings.add("mg_base_year_estimated", f"Lease {lease['leaseId']}: {js_number(reimb['baseYear'])} base-year expenses estimated by deflating current recoverable expenses at {js_number(g)}%/yr; provide the actual base-year amount via reimbursement.baseYearExpenseAmount for precision.", "mgest:" + lease["leaseId"])
            else:
                warnings.add("mg_no_base", f"Lease {lease['leaseId']}: MG lease has neither baseYear nor expenseStopPerSF; zero recoveries modeled.", "mgnb:" + lease["leaseId"])
        admin_markup = 1 + _first(reimb.get("adminFeePercent"), 0) / 100

        # controllable-expense cap (NNN/NN)
        cap = reimb.get("expenseCap")
        cap_ceil = None
        if cap is not None and structure in ("nnn", "nn"):
            cap_ceil = _cap_ceilings_annual(ctx, lease, math.ceil(horizon / 12))
            warnings.add("expense_cap_applied", f"Lease {lease['leaseId']}: {js_number(cap['capPercent'])}% {_first(cap.get('basis'), 'cumulative_compounded')} cap applied to recoverable controllable expenses (taxes/insurance/utilities uncapped).", "cap:" + lease["leaseId"])

        for m in range(c0, min(expiry, horizon)):
            rate = _contract_rate(lease, m, ctx)
            rent_factor, abates_reimb = _abatement(lease, m, ctx)
            total["pot"][m] += rate
            total["occSF"][m] += sf
            total["sched"][m] += rate * rent_factor
            total["free"][m] += rate * (1 - rent_factor)
            reimbursing = not (abates_reimb and rent_factor < 1)
            if structure in ("nnn", "nn") and reimbursing:
                if reimb.get("excludedExpenses"):
                    mg_recov[m] += share * _lease_recov_base(ctx, m, lease)
                else:
                    total["recovNNN"][m] += sf * div(share, div(sf, building_sf))  # SF honoring stated share
                if admin_markup != 1:
                    mg_recov[m] += share * _lease_recov_base(ctx, m, lease) * (admin_markup - 1)
                if cap_ceil:
                    ceiling_monthly = cap_ceil[min(m // 12, len(cap_ceil) - 1)] / 12
                    controllable = _expenses_at(ctx, m, reimb.get("excludedExpenses"))["recoverableControllable"]
                    excess = max(0, controllable - ceiling_monthly)
                    if excess > 0:
                        mg_recov[m] -= share * excess * admin_markup
            if structure == "mg" and mg_base_monthly is not None and reimbursing:
                recov_now = _lease_recov_base(ctx, m, lease)
                mg_recov[m] += max(0, share * (recov_now - mg_base_monthly * _growth_factor(0, m))) * admin_markup
            if profile is not None:
                contract_vs_market[m] += rate - _market_rate(profile, sf, m, ctx)

        # unfunded in-place TI/LC obligations
        ti = lease.get("tenantImprovements")
        ti_amt = _first(ti.get("totalAmount"), _first(ti.get("amountPerSF"), 0) * sf) if ti is not None else 0
        if ti_amt > 0:
            fm = max(0, _month_index(ti["fundingDate"], ctx.start)) if ti.get("fundingDate") else max(1, c0)
            if fm < horizon:
                total["ti"][fm] += ti_amt
        lc = lease.get("leasingCommissions")
        if lc is not None:
            lc_amt = lc.get("totalAmount")
            if lc_amt is None:
                lc_amt = lc["amountPerSF"] * sf if lc.get("amountPerSF") is not None else 0
            if lc.get("percentOfTotalRent") is not None:
                tot_rent = 0
                for m in range(c0, expiry):
                    tot_rent += _contract_rate(lease, m, ctx)
                lc_amt = (lc["percentOfTotalRent"] / 100) * tot_rent
            fm = max(0, _month_index(lc["fundingDate"], ctx.start)) if lc.get("fundingDate") else max(1, c0)
            if lc_amt > 0 and fm < horizon:
                total["lc"][fm] += lc_amt

        # rollover after expiry, honoring a stated-rent renewal option
        if expiry < horizon:
            if profile is not None:
                ov = _resolve_renewal_option(lease, profile, expiry, ctx)
                if ov is not None:
                    streams = _rollover_with_renewal_option(expiry, sf, profile, ctx, memo, ov)
                else:
                    streams = _rollover_streams(expiry, sf, profile, ctx, memo)
                _add_into(total, streams, 1)
            else:
                warnings.add("no_market_profile", "No marketAssumptions.leasingProfiles profile: expired space produces no rent after expiry.")

    # --- vacant suites: new-tenant lease-up from month 0
    for suite in _first(deal["rentRoll"].get("vacantSuites"), []):
        profile = _profile_for(ctx, suite.get("spaceType"))
        if profile is None:
            label = _first(suite.get("suite"), "?")
            warnings.add("vacant_no_profile", f"Vacant suite {label} has no leasing profile; modeled as permanently vacant.", "vnp:" + label)
            continue
        memo = {}
        bn = _empty_streams(horizon)
        sf = suite["sf"]
        downtime = _whole_months(_first(profile.get("downtimeMonths"), 0), ctx, profile, "downtimeMonths")
        nnn = _first(profile.get("reimbursementStructure"), "nnn") not in ("mg", "gross")
        for m in range(0, min(downtime, horizon)):
            bn["pot"][m] += _market_rate(profile, sf, m, ctx)
        s = downtime
        term = _whole_months(profile["termMonths"], ctx, profile, "termMonths")
        esc = profile.get("escalation")
        new = _obj(profile.get("newTenant"))
        rate0 = _market_rate(profile, sf, min(s, horizon - 1), ctx)
        free = _whole_months(_first(new.get("freeRentMonths"), 0), ctx, profile, "newTenant", "freeRentMonths")
        _lease_segment(bn, s, term, rate0, free, nnn, sf, esc, ctx)
        if s < horizon:
            bn["ti"][s] += _first(new.get("tiPerSF"), 0) * sf
            bn["lc"][s] += (_first(new.get("lcPercentOfRent"), 0) / 100) * _term_rent_total(rate0, esc, term, ctx)
        _add_into(bn, _rollover_streams(s + term, sf, _rollover_profile_of(ctx, profile), ctx, memo), 1)
        _add_into(total, bn, 1)

    # --- monthly economics
    ma = _obj(deal.get("marketAssumptions"))
    gv_pct = _first(ma.get("generalVacancyPercent"), 0) / 100
    cl_pct = _first(ma.get("creditLossPercent"), 0) / 100

    model = {
        "sched": total["sched"], "free": total["free"], "pot": total["pot"], "occSF": total["occSF"],
        "recoveries": [0] * horizon, "generalVacancyLoss": [0] * horizon,
        "creditLoss": [0] * horizon, "egr": [0] * horizon,
        "opexFixed": [0] * horizon, "mgmtFee": [0] * horizon,
        "noi": [0] * horizon, "belowLine": [0] * horizon,
        "ti": total["ti"], "lc": total["lc"], "cashFlow": [0] * horizon,
        "contractVsMarket": contract_vs_market,
    }

    for m in range(horizon):
        e = _expenses_at(ctx, m)
        recov_frac = min(1, total["recovNNN"][m] / building_sf)
        # A recoverable percent fee is recovered from tenants, so recoveries and
        # the fee depend on each other. See engine/src/index.ts for the algebra.
        rent_collected = total["sched"][m]
        fixed_recov = recov_frac * e["recoverableFixed"] + mg_recov[m]
        explicit_vacancy = total["pot"][m] - total["sched"][m] - total["free"][m]
        pct_rec = e["pctRec"]

        def solve(k, w, p_er):
            a = (1 - cl_pct) * (rent_collected - k)
            b = (1 - cl_pct) * w
            den = 1 - recov_frac * (p_er * b + pct_rec["total"])
            num = fixed_recov + recov_frac * (p_er * a + (pct_rec["rent"] + pct_rec["total"]) * rent_collected)
            return num / (1 if den <= 0 else den)

        def solve_branches(p_er):
            rc = solve(gv_pct * total["pot"][m] - explicit_vacancy, 1 - gv_pct, p_er)
            if gv_pct * (total["pot"][m] + rc) - explicit_vacancy < 0:
                return solve(0, 1, p_er)
            return rc

        # A fee is never negative: the egr part is charged on max(0, EGR after
        # allowances), so the recovered fee carries p_er*max(0, N) and the
        # recoveries are the larger of the two fixed points (see index.ts).
        recoveries = max(solve_branches(pct_rec["egr"]), solve_branches(0))
        egr = rent_collected + recoveries
        # general vacancy de-duplicated against explicit modeled vacancy
        gv_loss = max(0, gv_pct * (total["pot"][m] + recoveries) - explicit_vacancy)
        cl_loss = cl_pct * max(0, egr - gv_loss)
        egr_net = egr - gv_loss - cl_loss
        mgmt = e["pct"]["egr"] * max(0, egr_net) + e["pct"]["rent"] * rent_collected + e["pct"]["total"] * egr
        noi = egr_net - e["aboveFixed"] - mgmt

        model["recoveries"][m] = recoveries
        model["generalVacancyLoss"][m] = gv_loss
        model["creditLoss"][m] = cl_loss
        model["egr"][m] = egr_net
        model["opexFixed"][m] = e["aboveFixed"]
        model["mgmtFee"][m] = mgmt
        model["noi"][m] = noi
        model["belowLine"][m] = e["belowLine"]
        model["cashFlow"][m] = noi - e["belowLine"] - total["ti"][m] - total["lc"][m]
    return model


# -------------------------------------------------------------- valuation

def _stabilized_annual_noi(deal, at_month, warnings):
    profiles = _profiles_of(deal)
    keys = js_keys(profiles)
    if not keys or not keys[0]:
        return None
    reassess = _resolve_tax_reassessment(deal)
    ctx = _Ctx(deal, _start_of(deal), deal["property"]["physical"]["buildingSF"], at_month + 1, warnings,
               tax_override=_tax_override(reassess))
    profile = profiles[keys[0]]
    rent = _blended_market_monthly_rent(ctx, at_month)
    if rent is None:
        rent = _market_rate(profile, ctx.building_sf, at_month, ctx)
    e = _expenses_at(ctx, at_month)
    recov_frac = 1 if _is_nnn(profile) else 0
    ma = _obj(deal.get("marketAssumptions"))
    # Credit loss is taken after general vacancy, as in the monthly model.
    gv = 1 - (1 - _first(ma.get("generalVacancyPercent"), 0) / 100) * (1 - _first(ma.get("creditLossPercent"), 0) / 100)
    pct = e["pct"]
    pct_rec = e["pctRec"]
    den = 1 - recov_frac * (pct_rec["egr"] * (1 - gv) + pct_rec["total"])
    egr = (rent * (1 + recov_frac * pct_rec["rent"]) + recov_frac * e["recoverableFixed"]) / (1 if den <= 0 else den)
    fee = pct["egr"] * egr * (1 - gv) + pct["rent"] * rent + pct["total"] * egr
    return (egr * (1 - gv) - e["aboveFixed"] - fee) * 12


def _pv_of(cf, start, end, annual_rate_pct, timing, convention):
    r = annual_rate_pct / 100
    pv = 0
    if timing == "annual":
        y = 0
        while y * 12 < end - start:
            cfy = _sum(cf, start + y * 12, min(end, start + (y + 1) * 12))
            t = y + 0.5 if convention == "mid" else y + 1
            pv += div(cfy, power(1 + r, t))
            y += 1
        return pv
    for m in range(start, end):
        t = (m - start + 0.5) / 12 if convention == "mid" else (m - start + 1) / 12
        pv += div(cf[m], power(1 + r, t))
    return pv


def compute_direct_cap(deal, model, warnings):
    valuation = _obj(deal.get("valuation"))
    dc = valuation.get("directCap")
    if dc is None:
        return None
    sf = deal["property"]["physical"]["buildingSF"]
    basis = dc.get("noiBasis")
    basis_noi = None

    exclude = dc.get("excludeExpenseIds")
    if exclude:
        rx = _resolve_tax_reassessment(deal)
        ctx = _Ctx(deal, deal["valuation"]["analysisStartDate"], sf, 12, warnings, tax_override=_tax_override(rx))
        excluded = 0
        for m in range(12):
            excluded += _expenses_at(ctx, m)["aboveFixed"] - _expenses_at(ctx, m, exclude)["aboveFixed"]
        warnings.add("exclusions_added_back", f"directCap.excludeExpenseIds: {', '.join(exclude)} added back to basis NOI (recovery interaction not re-solved).")
        # Mirrors the reference: the add-back only takes effect on year1 (issue 79).
        if basis == "year1":
            basis_noi = _sum(model["noi"], 0, 12) + excluded

    if basis_noi is None:
        if basis == "year1":
            basis_noi = _sum(model["noi"], 0, 12)
        elif basis == "in_place":
            basis_noi = model["noi"][0] * 12
        elif basis == "stabilized_at_market":
            basis_noi = _stabilized_annual_noi(deal, 0, warnings)
        elif basis in ("custom", "trailing12"):
            basis_noi = dc.get("customNOI")
    if basis_noi is None:
        warnings.add("direct_cap_incomputable", f'Direct cap NOI basis "{basis}" could not be computed from this file.')
        return None
    if dc.get("applyGeneralVacancy") is False and basis not in ("custom", "trailing12"):
        basis_noi += _sum(model["generalVacancyLoss"], 0, 12) + _sum(model["creditLoss"], 0, 12)
    if dc.get("deductBelowTheLineItems"):
        basis_noi -= _sum(model["belowLine"], 0, 12)

    value = div(basis_noi, dc["capRatePercent"] / 100)
    gross_value = value
    applied = []

    mtm_in = dc.get("markToMarket")
    if mtm_in is not None:
        r = mtm_in["discountRatePercent"] / 100
        mtm = 0
        for m, gap in enumerate(model["contractVsMarket"]):
            mtm += div(gap, power(1 + r, (m + 1) / 12))
        value += mtm
        applied.append({"name": "Mark-to-market (PV of contract vs market)", "amount": round0(mtm)})
    near = dc.get("nearTermAdjustments")
    if near is not None:
        period = min(near["periodMonths"], len(model["sched"]))
        r = near.get("discountRatePercent")

        def df(m):
            return 1 if r is None else div(1, power(1 + r / 100, (m + 1) / 12))

        lost = free_rent = ti = lc = 0
        for m in range(period):
            lost += (model["pot"][m] - model["sched"][m] - model["free"][m]) * df(m)
            free_rent += model["free"][m] * df(m)
            ti += model["ti"][m] * df(m)
            lc += model["lc"][m] * df(m)
        parts = [
            ("downtime lost rent", near.get("includeDowntimeLostRent") is not False, lost),
            ("free rent", near.get("includeFreeRent") is not False, free_rent),
            ("TI", near.get("includeTI") is not False, ti),
            ("LC", near.get("includeLC") is not False, lc),
        ]
        for name, on, amt in parts:
            if not on or amt == 0:
                continue
            value -= amt
            applied.append({"name": f"Near-term {name} ({js_number(near['periodMonths'])} mo{', PV' if r is not None else ''})", "amount": -round0(amt)})
    for adj in _first(dc.get("adjustments"), []):
        signed = -adj["amount"] if adj.get("type") == "deduction" else adj["amount"]
        value += signed
        applied.append({"name": adj["name"], "amount": round0(signed)})
    return {
        "basis": basis, "basisNOI": round0(basis_noi), "capRatePercent": dc["capRatePercent"],
        "grossValue": round0(gross_value), "adjustmentsApplied": applied,
        "indicatedValue": round0(value), "perSF": round2(value / sf),
    }


def _hold_months(dcf):
    months = dcf.get("holdPeriodMonths")
    return months if months is not None else dcf["holdPeriodYears"] * 12


def _horizon_for(dcf):
    """Months the monthly model runs: the hold plus 36, at least 48. dcf may be None."""
    hold = _hold_months(dcf) if dcf is not None else 12
    return max(hold + 36, 48)


def _terminal_noi(deal, model, tv, hold, warnings):
    basis = _first(tv.get("noiBasis"), "forward_year")
    if basis == "forward_year":
        return _sum(model["noi"], hold, hold + 12)
    if basis == "trailing_year":
        return _sum(model["noi"], hold - 12, hold)
    return _stabilized_annual_noi(deal, hold, warnings)


def compute_dcf(deal, model, warnings):
    valuation = _obj(deal.get("valuation"))
    dcf = valuation.get("dcf")
    if dcf is None:
        return None
    hold = _hold_months(dcf)
    sf = deal["property"]["physical"]["buildingSF"]
    timing = _first(dcf.get("discountTiming"), "monthly")
    convention = _first(dcf.get("periodConvention"), "end")
    tv = dcf["terminalValue"]
    method = tv.get("method")

    if method == "direct_cap":
        t_noi = _terminal_noi(deal, model, tv, hold, warnings)
        if t_noi is None:
            warnings.add("terminal_incomputable", "Terminal NOI basis could not be computed; DCF skipped.")
            return None
        if tv.get("deductBelowTheLineItems"):
            t_noi -= _sum(model["belowLine"], hold, hold + 12)
        rx = _resolve_tax_reassessment(deal)
        if rx is not None and rx["reassessRev"]:
            # Load the exit cap by the tax rate so the buyer's taxes reset to the sale price.
            start = hold - 12 if _first(tv.get("noiBasis"), "forward_year") == "trailing_year" else hold
            eff_base = rx["baseAnnual"] if rx["reassessAcq"] else rx["currentAnnual"]
            curve = _item_growth_curve(deal, rx["expenseId"])
            seller_tax = 0
            for m in range(start, start + 12):
                seller_tax += (eff_base / 12) * _growth_factor(curve, m)
            terminal_gross = div(t_noi + seller_tax, tv["capRatePercent"] / 100 + rx["ratePct"] / 100)
            warnings.add("tax_reassessment_reversion", f"Terminal cap loaded by the {js_number(round2(rx['ratePct']))}% effective tax rate so the exit value reflects reassessment to the sale price (Prop 13-style).")
        else:
            terminal_gross = div(t_noi, tv["capRatePercent"] / 100)
    elif method == "exit_price_psf":
        terminal_gross = tv["exitPricePerSF"] * sf
    elif method == "fixed_value":
        terminal_gross = tv["fixedValue"]
    else:
        if valuation.get("purchasePrice") is None:
            warnings.add("terminal_incomputable", "grown_purchase_price terminal requires purchasePrice.")
            return None
        terminal_gross = valuation["purchasePrice"] * power(1 + tv["annualAppreciationPercent"] / 100, hold / 12)

    unfunded = None
    if tv.get("deductUnfundedObligations"):
        unfunded = _sum(model["free"], hold, len(model["free"]))
        terminal_gross -= unfunded
    terminal_net = terminal_gross * (1 - _first(tv.get("sellingCostsPercent"), 0) / 100)
    rate = dcf["discountRatePercent"]
    pv_operating = _pv_of(model["cashFlow"], 0, hold, rate, timing, convention)
    r_rev = _first(dcf.get("reversionDiscountRatePercent"), rate)
    pv_terminal = div(terminal_net, power(1 + r_rev / 100, hold / 12))
    value = pv_operating + pv_terminal
    return {
        "holdMonths": hold, "discountRatePercent": rate, "reversionDiscountRatePercent": r_rev,
        "pvOperating": round0(pv_operating), "terminalGross": round0(terminal_gross), "terminalNet": round0(terminal_net),
        "pvTerminal": round0(pv_terminal), "indicatedValue": round0(value), "perSF": round2(value / sf),
        "unfundedObligationsDeducted": round0(unfunded) if unfunded is not None else None,
    }


# ------------------------------------------------------------------ debt

def build_debt(deal, model, hold, warnings):
    d = deal.get("debt")
    if d is None:
        return None
    amount = d.get("loanAmount")
    if amount is None and d.get("ltvPercent") is not None:
        price = _obj(deal.get("valuation")).get("purchasePrice")
        if price is None:
            warnings.add("ltv_needs_price", "debt.ltvPercent requires valuation.purchasePrice; debt skipped.")
            return None
        amount = (d["ltvPercent"] / 100) * price
    if amount is None:
        return None
    start = _start_of(deal)
    f0 = max(0, _month_index(d["fundingDate"], start)) if d.get("fundingDate") else 0
    i = d["interestRatePercent"] / 100 / 12
    io = _first(d.get("interestOnlyMonths"), 0)
    amort = d.get("amortizationMonths")
    horizon = len(model["cashFlow"])
    service = [0] * horizon
    balance = [0] * horizon
    bal = amount
    pmt = None
    if d["termMonths"] < hold:
        warnings.add("loan_term_lt_hold", f"Loan term ({js_number(d['termMonths'])} mo) ends before the hold ({js_number(hold)} mo); per spec, payoff is assumed refinanced on identical terms (schedule continues).")
    for m in range(f0, horizon):
        age = m - f0
        if age < io or amort is None:
            service[m] = bal * i
        else:
            if pmt is None:
                pmt = bal / amort if i == 0 else div(bal * i, 1 - power(1 + i, -amort))
            interest = bal * i
            principal = min(bal, pmt - interest)
            service[m] = interest + principal
            bal -= principal
        balance[m] = bal
    y1 = _sum(service, 0, 12)
    noi_y1 = _sum(model["noi"], 0, 12)
    return {
        "loanAmount": round0(amount),
        "netProceeds": round0(amount * (1 - _first(d.get("originationFeePercent"), 0) / 100)),
        "fundingMonth": f0,
        "service": service,
        "balance": balance,
        "year1DebtService": round0(y1),
        "dscrYear1": round2(noi_y1 / y1) if y1 > 0 else None,
    }


# --------------------------------------------------------------- returns

def _irr_annual(cashflows):
    """cashflows[t] at month t (t=0 the outflow). Bisection on the monthly rate."""

    def npv(rm):
        s = 0
        base = 1 + rm
        for t, cf in enumerate(cashflows):
            s += div(cf, power(base, t))
        return s

    lo, hi = -0.08, 0.5
    flo, fhi = npv(lo), npv(hi)
    # JS: NaN > 0 is false, so a NaN product would fall through; Python needs the explicit NaN test
    if math.isnan(flo) or math.isnan(fhi) or flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if flo * fm <= 0:
            hi = mid
        else:
            lo = mid
            flo = fm
    rm = (lo + hi) / 2
    return round2((power(1 + rm, 12) - 1) * 100)


def _total(values):
    s = 0
    for x in values:
        s += x
    return s


def compute_returns(deal, model, dcf, debt):
    v = _obj(deal.get("valuation"))
    if not truthy(v.get("purchasePrice")) or dcf is None:
        return {"unlevered": None, "levered": None}
    hold = dcf["holdMonths"]
    total_cost = v["purchasePrice"] * (1 + _first(v.get("acquisitionCostsPercent"), 0) / 100)

    cf_u = [-total_cost] + [model["cashFlow"][m] for m in range(hold)]
    cf_u[hold] = cf_u[hold] + dcf["terminalNet"]
    distributions = _total(cf_u[1:])
    unlevered = {
        "irrPercent": _irr_annual(cf_u),
        "npvAtDiscountRate": round0(dcf["indicatedValue"] - total_cost),
        "equityMultiple": round2(distributions / total_cost) if total_cost > 0 else None,
        "totalProfit": round0(_total(cf_u)),
    }

    levered = None
    if debt is not None:
        equity0 = total_cost - debt["netProceeds"]
        cf_l = [-equity0] + [model["cashFlow"][m] - debt["service"][m] for m in range(hold)]
        payoff = debt["balance"][hold - 1]
        cf_l[hold] = cf_l[hold] + dcf["terminalNet"] - payoff
        levered = {
            "irrPercent": _irr_annual(cf_l),
            "equityMultiple": round2(_total(cf_l[1:]) / equity0) if equity0 > 0 else None,
            "initialEquity": round0(equity0),
            "totalProfit": round0(_total(cf_l)),
        }
    return {"unlevered": unlevered, "levered": levered}


# ------------------------------------------------------------ sensitivity

def compute_sensitivity(deal, model, warnings):
    valuation = _obj(deal.get("valuation"))
    dcf = valuation.get("dcf")
    if dcf is None:
        return None
    hold = _hold_months(dcf)
    timing = _first(dcf.get("discountTiming"), "monthly")
    convention = _first(dcf.get("periodConvention"), "end")
    tv = dcf["terminalValue"]
    method = tv.get("method")
    rate = dcf["discountRatePercent"]
    discounts = [round2(rate + d) for d in (-1, -0.5, 0, 0.5, 1)]

    t_noi = None
    if method == "direct_cap":
        t_noi = _terminal_noi(deal, model, tv, hold, warnings)
        if t_noi is not None and tv.get("deductBelowTheLineItems"):
            t_noi -= _sum(model["belowLine"], hold, hold + 12)
    caps = None
    if method == "direct_cap" and t_noi is not None:
        caps = [round2(tv["capRatePercent"] + d) for d in (-0.5, -0.25, 0, 0.25, 0.5)]

    unfunded = _sum(model["free"], hold, len(model["free"])) if tv.get("deductUnfundedObligations") else 0
    fixed_gross = None
    if method == "exit_price_psf":
        fixed_gross = tv["exitPricePerSF"] * deal["property"]["physical"]["buildingSF"]
    elif method == "fixed_value":
        fixed_gross = tv["fixedValue"]
    elif method == "grown_purchase_price" and valuation.get("purchasePrice") is not None:
        fixed_gross = valuation["purchasePrice"] * power(1 + tv["annualAppreciationPercent"] / 100, hold / 12)

    values = []
    for dr in discounts:
        pv_op = _pv_of(model["cashFlow"], 0, hold, dr, timing, convention)
        r_rev = _first(dcf.get("reversionDiscountRatePercent"), rate) + (dr - rate)
        row = []
        for cap in (caps if caps is not None else [None]):
            gross = div(t_noi, cap / 100) if cap is not None else fixed_gross
            if gross is None:
                return None
            net = (gross - unfunded) * (1 - _first(tv.get("sellingCostsPercent"), 0) / 100)
            row.append(round0(pv_op + div(net, power(1 + r_rev / 100, hold / 12))))
        values.append(row)
    return {"discountRatesPercent": discounts, "exitCapRatesPercent": caps, "values": values}


# -------------------------------------------------------- annual rollup

def annual_table(model, hold):
    rows = []
    y = 0
    while y * 12 < hold:
        a = y * 12
        b = min(hold, a + 12)

        def s(key):
            return _sum(model[key], a, b)

        rows.append({
            "year": y + 1, "months": b - a,
            "scheduledBaseRent": round0(s("sched")),
            "freeRent": round0(-s("free")),
            "absorptionVacancy": round0(-(s("pot") - s("sched") - s("free"))),
            "expenseRecoveries": round0(s("recoveries")),
            "generalVacancy": round0(-s("generalVacancyLoss")),
            "creditLoss": round0(-s("creditLoss")),
            "effectiveGrossRevenue": round0(s("egr")),
            "operatingExpenses": round0(-s("opexFixed")),
            "managementFee": round0(-s("mgmtFee")),
            "noi": round0(s("noi")),
            "belowTheLine": round0(-s("belowLine")),
            "tiCosts": round0(-s("ti")),
            "lcCosts": round0(-s("lc")),
            "cashFlow": round0(s("cashFlow")),
        })
        y += 1
    return rows


def _with_yield_on_cost(deal, model, rows, warnings):
    v = _obj(deal.get("valuation"))
    out = []
    for row in rows:
        if not truthy(v.get("purchasePrice")):
            out.append({**row, "yieldOnCostPercent": None, "marketYieldOnCostPercent": None})
            continue
        a = (row["year"] - 1) * 12
        b = a + row["months"]
        cost = v["purchasePrice"] * (1 + _first(v.get("acquisitionCostsPercent"), 0) / 100) + _sum(model["ti"], 0, b) + _sum(model["lc"], 0, b)
        market = _stabilized_annual_noi(deal, a, warnings)

        def pct(noi):
            return round2((noi / cost) * 100) if cost > 0 else None

        out.append({
            **row,
            "yieldOnCostPercent": pct(_sum(model["noi"], a, b)) if row["months"] == 12 else None,
            "marketYieldOnCostPercent": pct(market) if market is not None else None,
        })
    return out


# ----------------------------------------------------- lease term metrics

def _compute_lease_metrics(deal, start, ctx0):
    rem_rent = tot_rent = rem_sf = tot_sf = roll_rent = roll_sf = 0
    for lease in deal["rentRoll"]["leases"]:
        rem_months = max(0, _month_index(lease["expirationDate"], start) + 1)
        rem_years = rem_months / 12
        rent_annual = _contract_rate(lease, 0, ctx0) * 12
        sf = lease["leasedSF"]
        rem_rent += rem_years * rent_annual
        tot_rent += rent_annual
        rem_sf += rem_years * sf
        tot_sf += sf
        if _month_index(lease["expirationDate"], start) < 12:
            roll_rent += rent_annual
            roll_sf += sf
    return {
        "waltYearsByRent": round2(rem_rent / tot_rent) if tot_rent > 0 else None,
        "waltYearsBySF": round2(rem_sf / tot_sf) if tot_sf > 0 else None,
        "rollNext12ByRentPercent": round2((roll_rent / tot_rent) * 100) if tot_rent > 0 else 0,
        "rollNext12BySFPercent": round2((roll_sf / tot_sf) * 100) if tot_sf > 0 else 0,
    }


# ------------------------------------------------------------- compute_all

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_deal(deal):
    """Raise OreInputError (with a path) for structure the engine cannot do without.

    This port is stricter than the TypeScript engine on invalid input: where TS
    returns output or a TypeError, this raises. Valid input is unaffected."""
    if not isinstance(deal, dict):
        raise OreInputError("the deal must be a JSON object.")
    rent_roll = deal.get("rentRoll")
    if not isinstance(rent_roll, dict):
        raise OreInputError("rentRoll is required and must be an object.", "rentRoll")
    prop = deal.get("property")
    if not isinstance(prop, dict):
        raise OreInputError("property is required and must be an object.", "property")
    physical = prop.get("physical")
    if not isinstance(physical, dict):
        raise OreInputError("property.physical is required and must be an object.", "property.physical")
    sf = physical.get("buildingSF")
    if not _is_number(sf) or not sf > 0 or math.isinf(sf):
        raise OreInputError("buildingSF is required and must be a number greater than 0.", "property.physical.buildingSF")
    if _start_of(deal) is None:
        raise OreInputError("rentRoll.asOfDate is required (or valuation.analysisStartDate).", "rentRoll.asOfDate")
    leases = rent_roll.get("leases")
    if not isinstance(leases, list):
        raise OreInputError("rentRoll.leases is required and must be an array.", "rentRoll.leases")
    for i, lease in enumerate(leases):
        where = f"rentRoll.leases[{i}]"
        if not isinstance(lease, dict):
            raise OreInputError("a lease must be an object.", where)
        for field in ("leaseId", "leasedSF"):
            if lease.get(field) is None:
                raise OreInputError(f"{field} is required.", f"{where}.{field}")


def compute_all(deal):
    """Every output for one deal: the same structure as computeAll()."""
    _check_deal(deal)
    warnings = Warnings()
    start = _start_of(deal)
    prop = deal["property"]
    physical = prop["physical"]
    sf = physical["buildingSF"]
    valuation = _obj(deal.get("valuation"))
    dcf_in = valuation.get("dcf")
    hold = _hold_months(dcf_in) if dcf_in is not None else 12
    if dcf_in is not None and dcf_in.get("discountTiming") == "annual":
        warnings.add("annual_timing", 'discountTiming "annual": cash flows aggregated by year and discounted annually, per the file.')
    gap = _PROPERTY_TYPE_GAPS.get(prop.get("propertyType"))
    if gap:
        warnings.add("property_type_coverage", f'propertyType "{prop.get("propertyType")}": {gap} Every lease in the file is computed as written.')
    horizon = _horizon_for(dcf_in)
    model = build_model(deal, horizon, warnings)

    # occupancy at asOf
    occupied = 0
    for lease in deal["rentRoll"]["leases"]:
        occupied += lease["leasedSF"]
    vacant = 0
    for v in _first(deal["rentRoll"].get("vacantSuites"), []):
        vacant += v["sf"]
    if abs(occupied + vacant - sf) > sf * 0.005:
        warnings.add("sf_mismatch", f"Leased SF ({js_number(occupied)}) + vacant SF ({js_number(vacant)}) != building SF ({js_number(sf)}).")

    # in-place rent at month 0
    ctx0 = _Ctx(deal, start, sf, 1, warnings)
    in_place_monthly = 0
    for lease in deal["rentRoll"]["leases"]:
        in_place_monthly += _contract_rate(lease, 0, ctx0)
    wa_in_place = in_place_monthly / occupied if occupied > 0 else None

    blended = _blended_market_monthly_rent(_Ctx(deal, start, sf, 1, warnings), 0)
    wa_market = blended / sf if blended is not None else None
    gap_pct = round2(((wa_in_place - wa_market) / wa_market) * 100) if wa_in_place is not None and truthy(wa_market) else None

    e0 = _expenses_at(_Ctx(deal, start, sf, 1, warnings), 0)
    direct_cap = compute_direct_cap(deal, model, warnings)
    dcf = compute_dcf(deal, model, warnings)
    debt = build_debt(deal, model, hold, warnings)
    returns = compute_returns(deal, model, dcf, debt)
    sensitivity = compute_sensitivity(deal, model, warnings)

    reconciliation = _obj(valuation.get("reconciliation"))
    concluded = reconciliation.get("concludedValue")
    source = "reconciliation (producer-stated)" if concluded is not None else None
    if concluded is None:
        method = reconciliation.get("primaryMethod")
        if method == "direct_cap":
            pick = direct_cap
        elif method == "dcf":
            pick = dcf
        else:
            pick = dcf if dcf is not None else direct_cap
        if pick is not None:
            concluded = pick["indicatedValue"]
            source = f"computed ({'dcf' if pick is dcf else 'direct_cap'}, engine)"

    stab_noi = _stabilized_annual_noi(deal, 0, warnings)
    annual = _with_yield_on_cost(deal, model, annual_table(model, hold), warnings)
    location = _obj(prop.get("location"))

    return {
        "engineVersion": ENGINE_VERSION,
        "property": {
            "name": prop.get("name"),
            "cityState": f"{prop['address']['city']}, {prop['address']['state']}",
            "market": location.get("market"),
            "submarket": location.get("submarket"),
            "buildingSF": sf,
            "yearBuilt": physical.get("yearBuilt"),
            "clearHeightFt": physical.get("clearHeightFt"),
        },
        "occupancy": {
            "buildingSF": sf, "occupiedSF": occupied, "vacantSF": vacant,
            "occupancyPercent": round2((occupied / sf) * 100),
        },
        "leaseMetrics": _compute_lease_metrics(deal, start, ctx0),
        "rent": {
            "inPlaceAnnualBaseRent": round0(in_place_monthly * 12),
            "inPlaceWARentPerSFPerMonth": round2(wa_in_place) if wa_in_place is not None else None,
            "marketRentPerSFPerMonth": round2(wa_market) if wa_market is not None else None,
            "inPlaceVsMarketPercent": gap_pct,
        },
        "expenses": {
            "aboveLineAnnualExclMgmt": round0(e0["aboveFixed"] * 12),
            "belowTheLineAnnual": round0(e0["belowLine"] * 12),
            "managementFeePercentOfEGR": round2(e0["mgmtPct"] * 100) if e0["mgmtPct"] > 0 else None,
        },
        "noi": {
            "year1NOI": round0(_sum(model["noi"], 0, 12)),
            "stabilizedAtMarketNOI": round0(stab_noi) if stab_noi is not None else None,
        },
        "noiBridgeYear1": annual_table(model, 12)[0],
        "cashFlows": {"annual": annual},
        "directCap": direct_cap,
        "dcf": dcf,
        "debt": None if debt is None else {
            "loanAmount": debt["loanAmount"], "netProceeds": debt["netProceeds"],
            "year1DebtService": debt["year1DebtService"], "dscrYear1": debt["dscrYear1"],
        },
        "returns": {
            **returns,
            "yieldOnCost": {
                "year1Percent": annual[0]["yieldOnCostPercent"] if annual else None,
                "year1MarketPercent": annual[0]["marketYieldOnCostPercent"] if annual else None,
            },
        },
        "sensitivity": sensitivity,
        "concluded": {"value": round0(concluded) if concluded is not None else None, "source": source},
        "warnings": warnings.list,
    }


# --------------------------------------------------------------- portfolio

_MODEL_KEYS = (
    "sched", "free", "pot", "occSF", "recoveries", "generalVacancyLoss", "creditLoss",
    "egr", "opexFixed", "mgmtFee", "noi", "belowLine", "ti", "lc", "cashFlow", "contractVsMarket",
)


def compute_portfolio(entries):
    """Roll up several deals. entries: [{"label": str, "deal": dict}, ...]."""
    if not isinstance(entries, list) or not entries:
        raise OreInputError("a portfolio needs at least one entry: [{label, deal}, ...].", "entries")
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise OreInputError("an entry must be an object with a label and a deal.", f"entries[{i}]")
        if e.get("label") is None:
            raise OreInputError("label is required.", f"entries[{i}].label")
        if "deal" not in e:
            raise OreInputError("deal is required.", f"entries[{i}].deal")
    warnings = Warnings()
    per = []
    for i, e in enumerate(entries):
        try:
            per.append((e["label"], e["deal"], compute_all(e["deal"])))
        except OreInputError as err:
            message = str(err)[len(err.path) + 2:] if err.path else str(err)
            raise OreInputError(message, f"entries[{i}].deal" + ("." + err.path if err.path else "")) from None
    for label, _, out in per:
        for w in out["warnings"]:
            warnings.add(w["code"], f"[{label}] {w['message']}", label + "|" + w["code"] + "|" + w["message"])

    if len({_start_of(deal) for _, deal, _ in per}) > 1:
        warnings.add("start_dates_differ", "Deals have different analysis start dates; combined cash flows are aligned by analysis year index, not calendar year.")

    # ---- totals
    building = occupied = vacant = in_place = y1_noi = 0
    stab_sum = stab_count = price_sum = price_count = concluded_sum = concluded_count = 0
    mkt_weighted = mkt_sf = 0
    walt_rent_num = walt_rent_den = walt_sf_num = walt_sf_den = roll_rent_num = roll_sf_num = 0
    for _, deal, out in per:
        occ = out["occupancy"]
        building += occ["buildingSF"]
        occupied += occ["occupiedSF"]
        vacant += occ["vacantSF"]
        in_place += out["rent"]["inPlaceAnnualBaseRent"]
        y1_noi += out["noi"]["year1NOI"]
        lm = out["leaseMetrics"]
        rent_i = out["rent"]["inPlaceAnnualBaseRent"]
        sf_i = occ["occupiedSF"]
        if lm["waltYearsByRent"] is not None:
            walt_rent_num += lm["waltYearsByRent"] * rent_i
            walt_rent_den += rent_i
        if lm["waltYearsBySF"] is not None:
            walt_sf_num += lm["waltYearsBySF"] * sf_i
            walt_sf_den += sf_i
        roll_rent_num += (lm["rollNext12ByRentPercent"] / 100) * rent_i
        roll_sf_num += (lm["rollNext12BySFPercent"] / 100) * sf_i
        if out["noi"]["stabilizedAtMarketNOI"] is not None:
            stab_sum += out["noi"]["stabilizedAtMarketNOI"]
            stab_count += 1
        price = _obj(deal.get("valuation")).get("purchasePrice")
        if price is not None:
            price_sum += price
            price_count += 1
        if out["concluded"]["value"] is not None:
            concluded_sum += out["concluded"]["value"]
            concluded_count += 1
        if out["rent"]["marketRentPerSFPerMonth"] is not None:
            mkt_weighted += out["rent"]["marketRentPerSFPerMonth"] * occ["buildingSF"]
            mkt_sf += occ["buildingSF"]
    wa_in_place = in_place / 12 / occupied if occupied > 0 else None
    wa_market = mkt_weighted / mkt_sf if mkt_sf > 0 else None
    lease_metrics = {
        "waltYearsByRent": round2(walt_rent_num / walt_rent_den) if walt_rent_den > 0 else None,
        "waltYearsBySF": round2(walt_sf_num / walt_sf_den) if walt_sf_den > 0 else None,
        "rollNext12ByRentPercent": round2((roll_rent_num / in_place) * 100) if in_place > 0 else 0,
        "rollNext12BySFPercent": round2((roll_sf_num / occupied) * 100) if occupied > 0 else 0,
    }

    # ---- combined monthly model (each deal contributes through its own hold)
    holds = []
    for _, deal, _ in per:
        dcf = _obj(deal.get("valuation")).get("dcf")
        holds.append(_hold_months(dcf) if dcf is not None else 12)
    max_h = max(holds)
    combined = {k: [0] * max_h for k in _MODEL_KEYS}

    # ---- portfolio returns (deals with purchasePrice and a computable DCF)
    cf_u = [0] * (max_h + 1)
    cf_l = [0] * (max_h + 1)
    cost_sum = equity_sum = 0
    any_debt = False
    included = []
    excluded = []
    for (label, deal, _), hold in zip(per, holds):
        local = Warnings()
        model = build_model(deal, _horizon_for(_obj(deal.get("valuation")).get("dcf")), local)
        for k in _MODEL_KEYS:
            for m in range(hold):
                combined[k][m] += model[k][m]
        dcf = compute_dcf(deal, model, local)
        valuation = _obj(deal.get("valuation"))
        price = valuation.get("purchasePrice")
        if dcf is not None and price is not None:
            cost = price * (1 + _first(valuation.get("acquisitionCostsPercent"), 0) / 100)
            cost_sum += cost
            cf_u[0] -= cost
            for m in range(hold):
                cf_u[m + 1] += model["cashFlow"][m]
            cf_u[hold] += dcf["terminalNet"]
            debt = build_debt(deal, model, hold, local)
            net = debt["netProceeds"] if debt is not None else 0
            if debt is not None:
                any_debt = True
            equity_sum += cost - net
            cf_l[0] -= cost - net
            for m in range(hold):
                cf_l[m + 1] += model["cashFlow"][m] - (debt["service"][m] if debt is not None else 0)
            cf_l[hold] += dcf["terminalNet"] - (debt["balance"][hold - 1] if debt is not None else 0)
            included.append(label)
        else:
            excluded.append(label)
    if excluded and included:
        warnings.add("returns_partial", f"Portfolio returns include {len(included)} of {len(per)} deals; excluded (no purchase price or DCF): {', '.join(excluded)}.")
    returns = None
    if included:
        returns = {
            "unlevered": {
                "irrPercent": _irr_annual(cf_u),
                "equityMultiple": round2(_total(cf_u[1:]) / cost_sum) if cost_sum > 0 else None,
                "totalProfit": round0(_total(cf_u)),
                "initialInvestment": round0(cost_sum),
            },
            "levered": {
                "irrPercent": _irr_annual(cf_l),
                "equityMultiple": round2(_total(cf_l[1:]) / equity_sum) if equity_sum > 0 else None,
                "totalProfit": round0(_total(cf_l)),
                "initialEquity": round0(equity_sum),
            } if any_debt else None,
            "includedDeals": included,
            "excludedDeals": excluded,
        }

    # ---- lease expirations by calendar year and top tenants
    expirations = {}
    tenants = {}
    for label, deal, _ in per:
        start = _start_of(deal)
        for lease in deal["rentRoll"]["leases"]:
            expiry_month = max(0, _month_index(lease["expirationDate"], start))
            ctx = _Ctx(deal, start, deal["property"]["physical"]["buildingSF"], expiry_month + 1, Warnings())
            expiring_rent = _contract_rate(lease, expiry_month, ctx) * 12
            entry = expirations.setdefault(_year_of(lease["expirationDate"]), {"sf": 0, "rent": 0})
            entry["sf"] += lease["leasedSF"]
            entry["rent"] += expiring_rent

            in_place_rent = _contract_rate(lease, 0, ctx) * 12
            name = lease["tenant"]["name"]
            t = tenants.setdefault(name, {"sf": 0, "annualRent": 0, "earliestExpiration": lease["expirationDate"], "deals": set()})
            t["sf"] += lease["leasedSF"]
            t["annualRent"] += in_place_rent
            if lease["expirationDate"] < t["earliestExpiration"]:
                t["earliestExpiration"] = lease["expirationDate"]
            t["deals"].add(label)

    lease_expirations = [{
        "year": year,
        "sf": round0(e["sf"]),
        "percentOfPortfolioSF": round2((e["sf"] / building) * 100),
        "expiringAnnualRent": round0(e["rent"]),
    } for year, e in sorted(expirations.items())]
    top_tenants = [{
        "name": name,
        "sf": round0(t["sf"]),
        "annualRent": round0(t["annualRent"]),
        "percentOfPortfolioRent": round2((t["annualRent"] / in_place) * 100) if in_place > 0 else None,
        "earliestExpiration": t["earliestExpiration"],
        "deals": sorted(t["deals"], key=utf16_key),  # Array.sort: UTF-16 code-unit order
    } for name, t in sorted(tenants.items(), key=lambda kv: -kv[1]["annualRent"])[:10]]

    return {
        "engineVersion": ENGINE_VERSION,
        "dealCount": len(per),
        "deals": [{
            "label": label,
            "name": out["property"]["name"],
            "cityState": out["property"]["cityState"],
            "buildingSF": out["occupancy"]["buildingSF"],
            "occupancyPercent": out["occupancy"]["occupancyPercent"],
            "inPlaceWARentPerSFPerMonth": out["rent"]["inPlaceWARentPerSFPerMonth"],
            "inPlaceVsMarketPercent": out["rent"]["inPlaceVsMarketPercent"],
            "year1NOI": out["noi"]["year1NOI"],
            "concludedValue": out["concluded"]["value"],
            "valuePerSF": round2(out["concluded"]["value"] / out["occupancy"]["buildingSF"]) if out["concluded"]["value"] is not None else None,
            "unleveredIRRPercent": _obj(out["returns"]["unlevered"]).get("irrPercent"),
        } for label, _, out in per],
        "totals": {
            "buildingSF": round0(building),
            "occupiedSF": round0(occupied),
            "vacantSF": round0(vacant),
            "occupancyPercent": round2((occupied / building) * 100) if building > 0 else None,
            "inPlaceAnnualBaseRent": round0(in_place),
            "inPlaceWARentPerSFPerMonth": round2(wa_in_place) if wa_in_place is not None else None,
            "marketWARentPerSFPerMonth": round2(wa_market) if wa_market is not None else None,
            "inPlaceVsMarketPercent": round2(((wa_in_place - wa_market) / wa_market) * 100) if wa_in_place is not None and truthy(wa_market) else None,
            "year1NOI": round0(y1_noi),
            "stabilizedAtMarketNOI": round0(stab_sum) if stab_count == len(per) else None,
            "purchasePrice": round0(price_sum) if price_count == len(per) else None,
            "concludedValue": round0(concluded_sum) if concluded_count == len(per) else None,
            "concludedValuePerSF": round2(concluded_sum / building) if concluded_count == len(per) and building > 0 else None,
        },
        "leaseMetrics": lease_metrics,
        "cashFlows": {"annual": annual_table(combined, max_h)},
        "returns": returns,
        "leaseExpirations": lease_expirations,
        "topTenants": top_tenants,
        "warnings": warnings.list,
    }
