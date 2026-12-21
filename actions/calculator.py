"""
actions/calculator.py — the MARK 100 addon's exact-math tool.

Arithmetic, percentages, unit conversions and date differences are computed
here, on-device, in microseconds: no model, no network, no rounding and no
arithmetic slips. core/prompt.txt's [PRECISION] block routes every numeric
request to this tool instead of in-head sums.
"""
from __future__ import annotations

import ast
import math
import re
from datetime import date, timedelta

# ── Safe arithmetic ───────────────────────────────────────────────────────────
# A whitelist evaluator over Python's own AST. Anything that is not a number,
# an operator, a whitelisted function or a math constant is refused — so a
# request can compute, but never import, call or open anything.

_ALLOWED_FUNCS: dict[str, object] = {
    "sqrt": math.sqrt, "abs": abs, "round": round, "min": min, "max": max,
    "floor": math.floor, "ceil": math.ceil, "pow": pow,
    "log": math.log, "log10": math.log10, "log2": math.log2,
}
_ALLOWED_CONSTS: dict[str, float] = {"pi": math.pi, "e": math.e, "tau": math.tau}
_ALLOWED_BINOPS: dict[type, object] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}
_MAX_ABS_RESULT = 1e15


def _eval_node(node) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if type(node.op) is ast.Pow:
            if abs(right) > 1000:
                raise ValueError("exponent too large")
            if left == 0 and right < 0:
                raise ValueError("zero cannot be raised to a negative power")
        elif type(node.op) in (ast.FloorDiv, ast.Mod) and right == 0:
            raise ValueError("cannot divide by zero")
        return float(_ALLOWED_BINOPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _eval_node(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.Name) and node.id in _ALLOWED_CONSTS:
        return _ALLOWED_CONSTS[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _ALLOWED_FUNCS.get(node.func.id)
        if fn is None:
            raise ValueError(f"unknown function: {node.func.id}")
        args = [_eval_node(a) for a in node.args]
        if not 1 <= len(args) <= 2:
            raise ValueError(f"{node.func.id} takes 1-2 numbers")
        if node.func.id in ("min", "max"):
            return float(fn(args))
        if node.func.id == "round":
            return float(fn(args[0], int(args[1]) if len(args) > 1 else 0))
        return float(fn(*args))
    raise ValueError("that is not plain arithmetic")


def _clean_expression(raw: str) -> str:
    """Words and symbols people actually write, into valid Python."""
    text = raw.replace("×", "*").replace("÷", "/").replace("^", "**")
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)  # 1,234 → 1234; keeps fn(3,7)
    text = re.sub(r"(?<=\d)\s*[xX]\s*(?=[\d(.])", "*", text)   # 3 x 4 → 3*4
    return text.strip()


def _format_number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("the result is not a finite number")
    if abs(value) >= _MAX_ABS_RESULT:
        raise ValueError("the result is too large")
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return str(round(value, 6)).rstrip("0").rstrip(".")


# ── Units ─────────────────────────────────────────────────────────────────────
_LENGTH = {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0,
           "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344,
           "nmi": 1852.0}
_MASS = {"mg": 1e-6, "g": 0.001, "kg": 1.0, "t": 1000.0,
         "oz": 0.028349523125, "lb": 0.45359237, "st": 6.35029318}
_VOLUME = {"ml": 0.001, "l": 1.0, "gal": 3.785411784, "qt": 0.946352946,
           "pt": 0.473176473, "cup": 0.2365882365, "floz": 0.0295735295625}
# Speed is kept in km/h base units; m/s multiplies by 3.6 into it.
_SPEED = {"kmh": 1.0, "kph": 1.0, "mph": 1.609344, "ms": 3.6, "knot": 1.852}
# MARK 100 R2: data sizes (decimal bytes; the *iB spellings are binary) and
# time spans. "ms" stays meters-per-second (speed wins); milliseconds are
# spelled "msec" so the two never collide.
_DATA = {"kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
         "kib": 1024.0, "mib": 1048576.0, "gib": 1073741824.0, "tib": 1099511627776.0}
_TIME = {"msec": 0.001, "s": 1.0, "min": 60.0, "h": 3600.0,
         "day": 86400.0, "week": 604800.0, "ms": 3.6}
_TEMP = {"c": 1.0, "f": 1.0, "k": 1.0}   # lookup keys only; conversion is its own function

_UNIT_ALIASES = {
    "meters": "m", "meter": "m", "metre": "m", "metres": "m",
    "kilometers": "km", "kilometer": "km", "kilometre": "km", "kilometres": "km",
    "miles": "mi", "mile": "mi", "feet": "ft", "foot": "ft",
    "inches": "in", "inch": "in", "yards": "yd", "yard": "yd",
    "millimeters": "mm", "centimeters": "cm", "centimetres": "cm",
    "kilograms": "kg", "kilogram": "kg", "kilo": "kg", "kilos": "kg",
    "grams": "g", "gram": "g", "pounds": "lb", "pound": "lb", "lbs": "lb",
    "ounces": "oz", "ounce": "oz", "stone": "st", "tons": "t", "tonne": "t",
    "liters": "l", "liter": "l", "litre": "l", "litres": "l",
    "gallons": "gal", "gallon": "gal", "quart": "qt", "quarts": "qt",
    "pint": "pt", "pints": "pt", "cups": "cup", "ouncefluid": "floz",
    "celsius": "c", "fahrenheit": "f", "kelvin": "k",
    "kilometersperhour": "kmh", "milesperhour": "mph", "knots": "knot",
    # MARK 100 R2: data sizes and time spans
    "kilobytes": "kb", "megabytes": "mb", "gigabytes": "gb", "terabytes": "tb",
    "kibibytes": "kib", "mebibytes": "mib", "gibibytes": "gib", "tebibytes": "tib",
    "seconds": "s", "second": "s", "sec": "s", "secs": "s",
    "minutes": "min", "minute": "min", "mins": "min",
    "hours": "h", "hour": "h", "hrs": "h",
    "days": "day", "weeks": "week",
    "milliseconds": "msec", "millisecond": "msec", "msecs": "msec",
}


def _unit(token: str, table: dict) -> str | None:
    """Normalize one unit token to a table key, or None."""
    unit = token.strip().lower().replace("°", "").replace(".", "")
    if unit.endswith("s") and unit not in table:
        unit = unit[:-1]
    unit = _UNIT_ALIASES.get(unit, unit)
    return unit if unit in table else None


def _convert_temperature(value: float, source: str, target: str) -> float:
    if source == "k" and value < 0:
        raise ValueError("kelvin cannot be below zero")
    to_c = {"c": value, "f": (value - 32.0) * 5.0 / 9.0, "k": value - 273.15}[source]
    return {"c": to_c, "f": to_c * 9.0 / 5.0 + 32.0, "k": to_c + 273.15}[target]


def _try_units(expr: str) -> float | None:
    match = re.match(
        r"^\s*(-?\d+(?:\.\d+)?)\s*°?\s*([a-zA-Z/]+)\s+(?:to|in|into)\s+°?\s*([a-zA-Z/]+)\s*$",
        expr,
    )
    if not match:
        return None
    value, source_token, target_token = float(match.group(1)), match.group(2), match.group(3)

    source_unit, target_unit = _unit(source_token, _TEMP), _unit(target_token, _TEMP)
    if source_unit and target_unit:
        return _convert_temperature(value, source_unit, target_unit)

    for table in (_LENGTH, _MASS, _VOLUME, _DATA, _TIME, _SPEED):
        source_key, target_key = _unit(source_token, table), _unit(target_token, table)
        if source_key and target_key:
            return value * table[source_key] / table[target_key]

    if source_unit or target_unit:
        raise ValueError(f"cannot convert {source_token} to {target_token}")
    return None


# ── Percentages ───────────────────────────────────────────────────────────────
def _try_percent(expr: str) -> float | None:
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%\s+of\s+(-?\d+(?:\.\d+)?)\s*$", expr, re.I)
    if match:
        return float(match.group(2)) * float(match.group(1)) / 100.0
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%\s+off\s+(-?\d+(?:\.\d+)?)\s*$", expr, re.I)
    if match:
        return float(match.group(2)) * (100.0 - float(match.group(1))) / 100.0
    match = re.match(
        r"^\s*(increase|raise|decrease|reduce|drop)\s+(-?\d+(?:\.\d+)?)\s+by\s+(\d+(?:\.\d+)?)\s*%\s*$",
        expr, re.I,
    )
    if match:
        base, pct = float(match.group(2)), float(match.group(3))
        return base * (1.0 + pct / 100.0) if match.group(1).lower() in ("increase", "raise") \
            else base * (1.0 - pct / 100.0)
    return None


# ── Date differences ──────────────────────────────────────────────────────────
_DATE = r"\d{4}-\d{2}-\d{2}"


def _try_dates(expr: str) -> float | None:
    match = re.match(
        rf"^\s*days?\s+between\s+({_DATE})\s+and\s+({_DATE})\s*$", expr, re.I)
    if match:
        start, end = date.fromisoformat(match.group(1)), date.fromisoformat(match.group(2))
        return float(abs((end - start).days))
    match = re.match(rf"^\s*days?\s+until\s+({_DATE})\s*$", expr, re.I)
    if match:
        target = date.fromisoformat(match.group(1))
        return float((target - date.today()).days)
    return None


def _safe_eval(expr: str) -> float:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError("that is not plain arithmetic") from exc
    return _eval_node(tree)


# ── Handler ───────────────────────────────────────────────────────────────────
_HELP = ("calculator accepts: arithmetic (17*23.5), '20% of 80', '15% off 60', "
         "'increase 250 by 12%', unit conversions ('5 km to miles', '72 f to c'), "
         "and 'days between 2026-12-24 and 2027-01-02'.")


def calculator(parameters: dict) -> str:
    expr = str((parameters or {}).get("expression", "")).strip()
    if not expr:
        return f"No expression given. {_HELP}"

    original = expr
    try:
        result = _try_dates(expr)
        label = original
        if result is None:
            result = _try_percent(expr)
            label = original
        if result is None:
            result = _try_units(expr)
            label = original
        if result is None:
            cleaned = _clean_expression(expr)
            result = _safe_eval(cleaned)
            label = cleaned
        return f"{label} = {_format_number(result)}"
    except Exception as exc:
        return f"Could not compute '{original}': {exc}. {_HELP}"


TOOL = {
    "name": "calculator",
    "description": (
        "Exact on-device calculator. Use for ANY arithmetic (add, subtract, "
        "multiply, divide, powers, '17*23.5'), percentages ('20% of 80', "
        "'15% off 60', 'increase 250 by 12%'), unit conversions ('5 km to "
        "miles', '72 f to c', '3 kg to lb') and date differences ('days "
        "between 2026-12-24 and 2027-01-02'). Instant and exact — never do "
        "these sums in your head. Not for questions that need live data."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "expression": {
                "type": "STRING",
                "description": ("The math to compute: '17*23.5', '20% of 80', "
                                "'15% off 60', '5 km to miles', '72 f to c', "
                                "'days between 2026-12-24 and 2027-01-02'")
            },
        },
        "required": ["expression"],
    },
    "handler": calculator,
}
