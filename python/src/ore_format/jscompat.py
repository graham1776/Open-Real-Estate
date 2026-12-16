"""The JavaScript number and object behaviour the reference engine depends on.

The golden files are produced by JavaScript. Matching them text for text means
rounding, number printing, division by zero and object key order have to behave
as they do there. Everything that differs from plain Python lives in this file.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal

INF = float("inf")
NAN = float("nan")


def js_round(x):
    """Math.round: nearest integer, halves toward positive infinity."""
    if not math.isfinite(x):
        return x
    f = math.floor(x)
    return f + 1 if x - f >= 0.5 else f


def round0(x):
    return js_round(x)


def round2(x):
    return js_round(x * 100) / 100


def div(a, b):
    """a / b with IEEE results (Infinity, NaN) instead of ZeroDivisionError."""
    if b != 0:
        return a / b
    if a == 0 or a != a:
        return NAN
    return INF if a > 0 else -INF


def _is_odd_integer(x):
    return math.isfinite(x) and x == math.floor(x) and abs(x) < 2 ** 53 and int(x) % 2 == 1


def power(base, exponent):
    """Math.pow. Python raises or returns exact ints or complex numbers where JS
    returns a double (Infinity, NaN, a rounded value), so this works on doubles
    and maps each exception to the value JS gives."""
    try:
        b = float(base)
    except OverflowError:  # an int beyond the double range
        b = INF if base > 0 else -INF
    e = float(exponent)
    if e == 0:
        return 1.0
    if e != e:
        return NAN
    if abs(b) == 1 and math.isinf(e):
        return NAN  # C gives 1; JS gives NaN
    try:
        return math.pow(b, e)
    except OverflowError:
        return -INF if b < 0 and _is_odd_integer(e) else INF
    except ValueError:
        if b == 0:  # zero to a negative power
            return -INF if math.copysign(1.0, b) < 0 and _is_odd_integer(e) else INF
        return NAN  # negative base, fractional exponent


def js_number(x):
    """Number.prototype.toString: 3.0 prints as "3", -0.0 as "0"."""
    if x != x:
        return "NaN"
    if x in (INF, -INF):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    if isinstance(x, int) and abs(x) < 10 ** 21:
        return str(x)
    sign = "-" if x < 0 else ""
    digit_tuple = Decimal(repr(float(abs(x)))).as_tuple()
    digits = "".join(map(str, digit_tuple.digits))
    stripped = digits.rstrip("0")
    n = len(digits) + digit_tuple.exponent  # position of the decimal point
    k = len(stripped)
    if k <= n <= 21:
        return sign + stripped + "0" * (n - k)
    if 0 < n <= 21:
        return sign + stripped[:n] + "." + stripped[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * -n + stripped
    mantissa = stripped[0] + ("." + stripped[1:] if k > 1 else "")
    e = n - 1
    return f"{sign}{mantissa}e{'+' if e >= 0 else '-'}{abs(e)}"


def _is_array_index(key):
    return (key == "0" or (key[:1] != "0" and key.isascii() and key.isdigit())) and int(key) < 2 ** 32 - 1


def js_keys(obj):
    """Object.keys order: integer-like keys ascending, then insertion order."""
    keys = list(obj)
    numeric = sorted((k for k in keys if _is_array_index(k)), key=int)
    if not numeric:
        return keys
    return numeric + [k for k in keys if not _is_array_index(k)]


def truthy(value):
    """JavaScript truthiness: empty objects and arrays are true."""
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)):
        return value != 0 and value == value
    if isinstance(value, str):
        return value != ""
    return True


def get(obj, key):
    """obj?.key: None when obj is not an object."""
    return obj.get(key) if isinstance(obj, dict) else None


def to_json(value, indent=2):
    """The text of JSON.stringify(value, null, indent)."""
    pad = " " * indent

    def encode(v, depth):
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, (int, float)):
            if isinstance(v, float) and not math.isfinite(v):
                return "null"
            return js_number(v)
        if isinstance(v, dict):
            open_, close = "{", "}"
            items = [json.dumps(k, ensure_ascii=False) + (": " if pad else ":") + encode(v[k], depth + 1) for k in js_keys(v)]
        else:
            open_, close = "[", "]"
            items = [encode(item, depth + 1) for item in v]
        if not items:
            return open_ + close
        if not pad:
            return open_ + ",".join(items) + close
        inner = "\n" + pad * (depth + 1)
        return open_ + inner + ("," + inner).join(items) + "\n" + pad * depth + close

    return encode(value, 0)
