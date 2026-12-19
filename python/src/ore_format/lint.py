"""Cross-field rules, a port of lint() in engine/src/index.ts.

Rule ids, severities and JSON Pointers are the contract in spec/validation.md,
locked by engine/golden/invalid/. Messages are not part of it.
"""

from __future__ import annotations

import re

from .jscompat import get, js_keys, js_string, to_json, truthy

_RENEWAL_ONLY_FIELDS = ("renewalTermMonths", "renewalCount", "rentBasis", "fixedRent", "percentOfMarket")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_VERSION = re.compile(r"0\.1\.[0-9]+")
_LEASE_REQUIRED = ("leaseId", "tenant", "leasedSF", "commencementDate", "expirationDate", "baseRent", "reimbursement")

# Paths use "*" for array items and "{}" for the values of a keyed map. The test
# suite checks each list against the schema enum named in the third element.
COMPUTED_ENUMS = (
    (("property", "propertyType"), ("industrial", "office", "medical_office", "life_science", "retail", "multifamily", "student_housing", "senior_housing", "manufactured_housing", "self_storage", "data_center", "hospitality", "mixed_use", "land", "other"), "property.schema.json#/properties/propertyType"),
    (("rentRoll", "leases", "*", "baseRent", "unit"), ("per_sf_per_month", "per_sf_per_year", "total_per_month", "total_per_year"), "rentRoll.schema.json#/$defs/baseRent/properties/unit"),
    (("rentRoll", "leases", "*", "escalation", "type"), ("fixed_percent", "fixed_amount", "cpi", "none"), "rentRoll.schema.json#/$defs/escalation/properties/type"),
    (("rentRoll", "leases", "*", "reimbursement", "structure"), ("nnn", "nn", "mg", "gross"), "rentRoll.schema.json#/$defs/reimbursement/properties/structure"),
    (("rentRoll", "leases", "*", "reimbursement", "expenseCap", "basis"), ("non_cumulative", "cumulative", "cumulative_compounded"), "rentRoll.schema.json#/$defs/reimbursement/properties/expenseCap/properties/basis"),
    (("rentRoll", "leases", "*", "options", "*", "type"), ("renewal", "termination", "purchase", "expansion", "right_of_first_refusal", "right_of_first_offer"), "rentRoll.schema.json#/$defs/leaseOption/properties/type"),
    (("rentRoll", "leases", "*", "options", "*", "rentBasis"), ("market", "fixed", "percent_of_market"), "rentRoll.schema.json#/$defs/leaseOption/properties/rentBasis"),
    (("expenses", "items", "*", "category"), ("real_estate_taxes", "insurance", "cam", "repairs_maintenance", "utilities", "management_fee", "administrative", "reserves", "other"), "expenses.schema.json#/$defs/expenseItem/properties/category"),
    (("expenses", "items", "*", "amountUnit"), ("total_per_year", "per_sf_per_year", "percent_of_egr"), "expenses.schema.json#/$defs/expenseItem/properties/amountUnit"),
    (("expenses", "items", "*", "percentOf"), ("egr", "scheduled_rent", "scheduled_total"), "expenses.schema.json#/$defs/expenseItem/properties/percentOf"),
    (("marketAssumptions", "leasingProfiles", "{}", "marketRent", "unit"), ("per_sf_per_month", "per_sf_per_year"), "marketAssumptions.schema.json#/$defs/leasingProfile/properties/marketRent/properties/unit"),
    (("marketAssumptions", "leasingProfiles", "{}", "escalation", "type"), ("fixed_percent", "fixed_amount", "cpi", "none"), "rentRoll.schema.json#/$defs/escalation/properties/type"),
    (("marketAssumptions", "leasingProfiles", "{}", "reimbursementStructure"), ("nnn", "nn", "mg", "gross"), "marketAssumptions.schema.json#/$defs/leasingProfile/properties/reimbursementStructure"),
    (("valuation", "dcf", "discountTiming"), ("monthly", "annual"), "valuation.schema.json#/$defs/dcf/properties/discountTiming"),
    (("valuation", "dcf", "periodConvention"), ("end", "mid"), "valuation.schema.json#/$defs/dcf/properties/periodConvention"),
    (("valuation", "dcf", "terminalValue", "method"), ("direct_cap", "exit_price_psf", "fixed_value", "grown_purchase_price"), "valuation.schema.json#/$defs/terminalValue/properties/method"),
    (("valuation", "dcf", "terminalValue", "noiBasis"), ("forward_year", "trailing_year", "stabilized_at_market"), "valuation.schema.json#/$defs/terminalValue/properties/noiBasis"),
    (("valuation", "directCap", "noiBasis"), ("year1", "in_place", "stabilized_at_market", "trailing12", "custom"), "valuation.schema.json#/$defs/directCap/properties/noiBasis"),
    (("valuation", "directCap", "adjustments", "*", "type"), ("deduction", "addition"), "valuation.schema.json#/$defs/directCap/properties/adjustments/items/properties/type"),
)


def _pointer(*segments):
    return "/" + "/".join(str(s).replace("~", "~0").replace("/", "~1") for s in segments)


def _issue(severity, code, message, path=None):
    problem = {"severity": severity, "code": code, "message": message}
    if path is not None:
        problem["path"] = path
    return problem


def _list(value):
    return value if isinstance(value, list) else []


def _snake_case(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", value).lower()


def lint(deal):
    """Problems as [{"severity", "code", "message", "path"}], in file order."""
    if not isinstance(deal, dict):
        return [_issue("error", "not_object", "File is not a JSON object.", "/")]
    d = deal
    problems = []
    version = d.get("formatVersion")
    if not truthy(version):
        problems.append(_issue("error", "missing", "formatVersion is required.", "/formatVersion"))
    elif not _VERSION.fullmatch(js_string(version)):
        problems.append(_issue("error", "version", f"formatVersion {js_string(version)} is not 0.1.x.", "/formatVersion"))
    if not truthy(d.get("property")):
        problems.append(_issue("error", "missing", "property module is required.", "/property"))
    elif not truthy(get(get(d["property"], "physical"), "buildingSF")):
        problems.append(_issue("error", "missing", "property.physical.buildingSF is required.", "/property/physical/buildingSF"))

    profiles = get(d.get("marketAssumptions"), "leasingProfiles")
    if not isinstance(profiles, dict):
        profiles = None
    items = get(d.get("expenses"), "items")
    expense_ids = {i["expenseId"] for i in _list(items) if isinstance(get(i, "expenseId"), str)}
    seen_leases = {}

    rent_roll = d.get("rentRoll")
    if not truthy(rent_roll):
        problems.append(_issue("error", "missing", "rentRoll module is required.", "/rentRoll"))
    else:
        if not truthy(get(rent_roll, "asOfDate")):
            problems.append(_issue("error", "missing", "rentRoll.asOfDate is required.", "/rentRoll/asOfDate"))
        for i, lease in enumerate(_list(get(rent_roll, "leases"))):
            if not isinstance(lease, (dict, list)):
                continue
            if isinstance(lease, list):  # TS: an array is an object with no fields
                lease = {}
            for f in _LEASE_REQUIRED:
                if lease.get(f) is None:
                    problems.append(_issue("error", "missing", f"leases[{i}] missing {f}.", _pointer("rentRoll", "leases", i, f)))
            lease_id = lease.get("leaseId")
            if isinstance(lease_id, str):
                path = _pointer("rentRoll", "leases", i, "leaseId")
                if lease_id in seen_leases:
                    problems.append(_issue("error", "lease_id_duplicate", f'leaseId "{lease_id}" is duplicated (also at {seen_leases[lease_id]}).', path))
                else:
                    seen_leases[lease_id] = path
            if isinstance(lease.get("spaceType"), str):
                issue = _space_type_issue(lease["spaceType"], profiles, _pointer("rentRoll", "leases", i, "spaceType"))
                if issue:
                    problems.append(issue)
            for j, ref in enumerate(_list(get(lease.get("reimbursement"), "excludedExpenses"))):
                if not isinstance(ref, str) or ref in expense_ids:
                    continue
                problems.append(_issue("error", "expense_ref_unknown", f'excludedExpenses "{ref}" does not match an expenses.items expenseId.', _pointer("rentRoll", "leases", i, "reimbursement", "excludedExpenses", j)))
            problems.extend(_option_issues(i, lease.get("options")))
            problems.extend(_rent_step_issues(i, get(lease.get("baseRent"), "schedule")))
        for i, suite in enumerate(_list(get(rent_roll, "vacantSuites"))):
            if not isinstance(get(suite, "spaceType"), str):
                continue
            issue = _space_type_issue(suite["spaceType"], profiles, _pointer("rentRoll", "vacantSuites", i, "spaceType"))
            if issue:
                problems.append(issue)

    seen_expenses = {}
    for i, item in enumerate(_list(items)):
        expense_id = get(item, "expenseId")
        if not isinstance(expense_id, str):
            continue
        path = _pointer("expenses", "items", i, "expenseId")
        if expense_id in seen_expenses:
            problems.append(_issue("error", "expense_id_duplicate", f'expenseId "{expense_id}" is duplicated (also at {seen_expenses[expense_id]}).', path))
        else:
            seen_expenses[expense_id] = path

    problems.extend(_rollover_profile_issues(profiles))

    valuation = d.get("valuation")
    for i, ref in enumerate(_list(get(get(valuation, "directCap"), "excludeExpenseIds"))):
        if not isinstance(ref, str) or ref in expense_ids:
            continue
        problems.append(_issue("error", "expense_ref_unknown", f'excludeExpenseIds "{ref}" does not match an expenses.items expenseId.', _pointer("valuation", "directCap", "excludeExpenseIds", i)))
    tax_id = get(get(valuation, "taxReassessment"), "expenseId")
    if isinstance(tax_id, str) and tax_id not in expense_ids:
        problems.append(_issue("error", "expense_ref_unknown", f'taxReassessment.expenseId "{tax_id}" does not match an expenses.items expenseId.', "/valuation/taxReassessment/expenseId"))

    problems.extend(_enum_issues(d))
    problems.extend(_unused_profile_issues(d, profiles))

    if not truthy(d.get("marketAssumptions")):
        problems.append(_issue("warning", "advice", "No marketAssumptions: rollover, lease-up, and stabilized values cannot be modeled.", "/marketAssumptions"))
    if not truthy(valuation):
        problems.append(_issue("warning", "advice", "No valuation module: engine reports operating metrics only.", "/valuation"))
    return problems


def _option_issues(i, options):
    out = []
    for j, opt in enumerate(_list(options)):
        if not isinstance(opt, (dict, list)):
            continue
        if isinstance(opt, list):  # TS: an array is an object with no fields
            opt = {}
        base = ("rentRoll", "leases", i, "options", j)
        kind = opt.get("type")
        shown = "missing" if kind is None else js_string(kind)
        if kind != "renewal":
            for field in _RENEWAL_ONLY_FIELDS:
                if opt.get(field) is not None:
                    out.append(_issue("error", "option_field_mismatch", f'{field} is only valid on a renewal option (type is "{shown}").', _pointer(*base, field)))
        else:
            if opt.get("rentBasis") == "fixed" and opt.get("fixedRent") is None:
                out.append(_issue("error", "option_rent_incomplete", 'rentBasis "fixed" requires fixedRent.', _pointer(*base, "fixedRent")))
            if opt.get("rentBasis") == "percent_of_market" and opt.get("percentOfMarket") is None:
                out.append(_issue("error", "option_rent_incomplete", 'rentBasis "percent_of_market" requires percentOfMarket.', _pointer(*base, "percentOfMarket")))
        if kind != "termination" and opt.get("terminationFee") is not None:
            out.append(_issue("error", "option_field_mismatch", f'terminationFee is only valid on a termination option (type is "{shown}").', _pointer(*base, "terminationFee")))
    return out


def _rent_step_issues(i, schedule):
    # The engine takes the last step whose date has passed, in array order.
    out = []
    prev = None
    for j, step in enumerate(_list(schedule)):
        start = get(step, "startDate")
        if not isinstance(start, str) or not _ISO_DATE.fullmatch(start):
            continue
        if prev is not None and start <= prev:
            out.append(_issue("error", "rent_steps_unordered", f"Rent step startDate {start} is not after an earlier step's {prev}; steps must be in strictly ascending startDate order.", _pointer("rentRoll", "leases", i, "baseRent", "schedule", j, "startDate")))
        if prev is None or start > prev:
            prev = start
    return out


def _enum_issues(d):
    problems = []
    for path, values, _schema in COMPUTED_ENUMS:

        def visit(node, i, at):
            if not isinstance(node, (dict, list)):
                return
            seg = path[i]
            if seg in ("*", "{}"):
                if seg == "*":
                    if not isinstance(node, list):
                        return
                    entries = enumerate(node)
                else:
                    if isinstance(node, list):
                        return
                    entries = ((k, node[k]) for k in js_keys(node))
                for k, v in entries:
                    visit(v, i + 1, (*at, k))
                return
            value = get(node, seg)
            if i < len(path) - 1:
                visit(value, i + 1, (*at, seg))
                return
            if value is None or (isinstance(value, str) and value in values):
                return
            suggestion = _snake_case(value) if isinstance(value, str) else None
            hint = f' Use "{suggestion}".' if suggestion and suggestion != value and suggestion in values else ""
            problems.append(_issue("error", "enum_value_unknown", f"{seg} {to_json(value, 0)} is not a recognised value.{hint} Allowed: {', '.join(values)}.", _pointer(*at, seg)))

        visit(d, 0, ())
    return problems


def _rollover_profile_issues(profiles):
    out = []
    if profiles is None:
        return out
    for key in js_keys(profiles):
        target = get(profiles[key], "rolloverProfile")
        if not isinstance(target, str):
            continue
        path = _pointer("marketAssumptions", "leasingProfiles", key, "rolloverProfile")
        if target not in profiles:
            out.append(_issue("error", "rollover_profile_unknown", f'rolloverProfile "{target}" is not a key of marketAssumptions.leasingProfiles. Profiles in this file: {", ".join(js_keys(profiles))}.', path))
            continue
        onward = get(profiles[target], "rolloverProfile")
        if isinstance(onward, str):
            out.append(_issue("error", "rollover_profile_chain", f'rolloverProfile "{target}" itself names a rolloverProfile ("{onward}"). The rollover profile must be one that applies to every later rollover; remove rolloverProfile from "{target}".', path))
    return out


def _unused_profile_issues(d, profiles):
    if profiles is None:
        return []
    keys = js_keys(profiles)
    if len(keys) < 2:
        return []
    used = set()
    rent_roll = d.get("rentRoll")
    for space in _list(get(rent_roll, "leases")) + _list(get(rent_roll, "vacantSuites")):
        if not isinstance(space, (dict, list)):
            continue
        if isinstance(space, list):  # TS: an array is an object with no fields
            space = {}
        space_type = space.get("spaceType")
        if isinstance(space_type, str):
            if space_type in profiles:
                used.add(space_type)
        else:
            used.add(keys[0])
    for key in list(used):
        target = get(profiles.get(key), "rolloverProfile")
        if isinstance(target, str):
            used.add(target)
    return [
        _issue("warning", "leasing_profile_unused", f'Leasing profile "{k}" is not used: no lease or vacant suite has spaceType "{k}", and no profile in use names it as its rolloverProfile.', _pointer("marketAssumptions", "leasingProfiles", k))
        for k in keys if k not in used
    ]


def _space_type_issue(space_type, profiles, path):
    if profiles is None:
        return _issue("warning", "space_type_without_profiles", f'Space type "{space_type}" cannot be matched: the file has no marketAssumptions.leasingProfiles, so it is descriptive only.', path)
    if space_type in profiles:
        return None
    return _issue("error", "space_type_unknown", f'Space type "{space_type}" is not a key of marketAssumptions.leasingProfiles. Profiles in this file: {", ".join(js_keys(profiles)) or "(none)"}.', path)
