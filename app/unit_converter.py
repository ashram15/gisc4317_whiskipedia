from __future__ import annotations

import re

# Cooking units offered in the filterable dropdown
COOKING_UNITS: tuple[str, ...] = (
    "",
    "tsp",
    "tbsp",
    "fl oz",
    "cup",
    "pt",
    "qt",
    "gal",
    "ml",
    "l",
    "oz",
    "lb",
    "g",
    "kg",
    "pinch",
    "dash",
    "clove",
    "slice",
    "can",
    "pkg",
    "stick",
    "bunch",
    "sprig",
    "stalk",
    "head",
    "piece",
    "whole",
)

# Unicode fraction glyphs mapped to decimal values
_UNICODE_FRACS: dict[str, float] = {
    "¼": 0.25,
    "½": 0.5,
    "¾": 0.75,
    "⅐": 1 / 7,
    "⅑": 1 / 9,
    "⅒": 0.1,
    "⅓": 1 / 3,
    "⅔": 2 / 3,
    "⅕": 0.2,
    "⅖": 0.4,
    "⅗": 0.6,
    "⅘": 0.8,
    "⅙": 1 / 6,
    "⅚": 5 / 6,
    "⅛": 0.125,
    "⅜": 0.375,
    "⅝": 0.625,
    "⅞": 0.875,
}

# Unit aliases normalized to canonical unit keys
_UNIT_ALIASES: dict[str, str] = {
    "tsp": "tsp",
    "t": "tsp",
    "teaspoon": "tsp",
    "teaspoons": "tsp",
    "tbsp": "tbsp",
    "tbs": "tbsp",
    "tablespoon": "tbsp",
    "tablespoons": "tbsp",
    "floz": "fl oz",
    "fl oz": "fl oz",
    "fluid ounce": "fl oz",
    "fluid ounces": "fl oz",
    "cup": "cup",
    "cups": "cup",
    "c": "cup",
    "pt": "pt",
    "pint": "pt",
    "pints": "pt",
    "qt": "qt",
    "quart": "qt",
    "quarts": "qt",
    "gal": "gal",
    "gallon": "gal",
    "gallons": "gal",
    "ml": "ml",
    "milliliter": "ml",
    "milliliters": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "l": "l",
    "liter": "l",
    "liters": "l",
    "litre": "l",
    "litres": "l",
    "oz": "oz",
    "ounce": "oz",
    "ounces": "oz",
    "lb": "lb",
    "lbs": "lb",
    "pound": "lb",
    "pounds": "lb",
    "g": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "in": "in",
    "inch": "in",
    "inches": "in",
    "cm": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "centimetre": "cm",
    "centimetres": "cm",
}

# Volume and weight conversion factors
_IMPERIAL_VOLUME_TO_ML: dict[str, float] = {
    "tsp": 4.92892,
    "tbsp": 14.78676,
    "fl oz": 29.57353,
    "cup": 236.58824,
    "pt": 473.17647,
    "qt": 946.35295,
    "gal": 3785.41178,
}
_IMPERIAL_WEIGHT_TO_G: dict[str, float] = {
    "oz": 28.34952,
    "lb": 453.59237,
}
_METRIC_VOLUME_TO_ML: dict[str, float] = {
    "ml": 1.0,
    "l": 1000.0,
}
_METRIC_WEIGHT_TO_G: dict[str, float] = {
    "g": 1.0,
    "kg": 1000.0,
}


# Normalizes raw unit text into a canonical key
def normalize_unit(unit: str) -> str:
    cleaned = re.sub(r"[.\s]+", " ", str(unit or "").strip().lower())
    return _UNIT_ALIASES.get(cleaned, cleaned)


# Parses decimals, ASCII fractions, and unicode fractions into floats
def parse_quantity(text: str) -> float:
    raw = str(text or "").strip()
    if not raw:
        return 0.0

    # Handle standalone or mixed unicode fraction glyphs
    for glyph, value in _UNICODE_FRACS.items():
        if glyph in raw:
            prefix = raw.replace(glyph, "").strip()
            if not prefix:
                return value
            try:
                return float(prefix) + value
            except ValueError:
                return value

    # Handle mixed numbers like 1 1/2
    mixed = re.fullmatch(r"(\d+)\s+(\d+)\s*/\s*(\d+)", raw)
    if mixed:
        whole, num, den = int(mixed.group(1)), int(mixed.group(2)), int(mixed.group(3))
        return whole + (num / den if den else 0.0)

    # Handle simple fractions like 3/4
    frac = re.fullmatch(r"(\d+)\s*/\s*(\d+)", raw)
    if frac:
        num, den = int(frac.group(1)), int(frac.group(2))
        return num / den if den else 0.0

    # Fall back to decimal float parsing
    try:
        return float(raw)
    except ValueError:
        match = re.search(r"\d+(?:\.\d+)?", raw)
        return float(match.group()) if match else 0.0


# Rounds metric values for practical kitchen display
def _round_metric(value: float, unit: str) -> float:
    if unit in ("l", "kg"):
        return round(value, 2)
    if value >= 10.0:
        return float(round(value))
    return round(value, 1)


# Converts a quantity and unit pair into metric or imperial
def convert_unit(qty: float, unit: str, target_system: str) -> tuple[float, str]:
    system = str(target_system or "").strip().lower()
    raw_unit = str(unit or "").strip()
    if not raw_unit or qty <= 0 or system not in ("metric", "imperial"):
        return qty, raw_unit

    canon = normalize_unit(raw_unit)

    # Convert imperial volume, weight, or length into metric
    if system == "metric":
        if canon in _IMPERIAL_VOLUME_TO_ML:
            ml = qty * _IMPERIAL_VOLUME_TO_ML[canon]
            if ml >= 1000.0:
                return _round_metric(ml / 1000.0, "l"), "l"
            return _round_metric(ml, "ml"), "ml"
        if canon in _IMPERIAL_WEIGHT_TO_G:
            grams = qty * _IMPERIAL_WEIGHT_TO_G[canon]
            if grams >= 1000.0:
                return _round_metric(grams / 1000.0, "kg"), "kg"
            return _round_metric(grams, "g"), "g"
        if canon == "in":
            return _round_metric(qty * 2.54, "cm"), "cm"
        return qty, raw_unit

    # Convert metric volume, weight, or length into readable imperial units
    if canon in _METRIC_VOLUME_TO_ML:
        ml = qty * _METRIC_VOLUME_TO_ML[canon]
        if ml < 14.78676:
            return round(ml / 4.92892, 2), "tsp"
        if ml < 59.14706:
            return round(ml / 14.78676, 2), "tbsp"
        if ml < 946.35295:
            return round(ml / 236.58824, 2), "cup"
        if ml < 3785.41178:
            return round(ml / 946.35295, 2), "qt"
        return round(ml / 3785.41178, 2), "gal"
    if canon in _METRIC_WEIGHT_TO_G:
        grams = qty * _METRIC_WEIGHT_TO_G[canon]
        if grams < 453.59237:
            return round(grams / 28.34952, 2), "oz"
        return round(grams / 453.59237, 2), "lb"
    if canon == "cm":
        return round(qty / 2.54, 2), "in"

    return qty, raw_unit
