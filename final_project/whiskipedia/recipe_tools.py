import re
from database import connect, get_recipe
from nutrition import LABELS, NUTRIENT_KEYS, effective_nutrition, format_value

_WEIGHT_TO_GRAMS = {
    "mg": 0.001,
    "g": 1,
    "kg": 1000,
    "oz": 28.349523125,
    "lb": 453.59237,
}
_VOLUME_TO_ML = {
    "ml": 1,
    "l": 1000,
    "tsp": 4.92892159375,
    "tbsp": 14.78676478125,
    "fl oz": 29.5735295625,
    "cup": 236.5882365,
    "pt": 473.176473,
    "qt": 946.352946,
    "gal": 3785.411784,
}
_UNIT_ALIASES = {
    "milligram": "mg", "milligrams": "mg",
    "gram": "g", "grams": "g",
    "kilogram": "kg", "kilograms": "kg",
    "ounce": "oz", "ounces": "oz",
    "pound": "lb", "pounds": "lb", "lbs": "lb",
    "milliliter": "ml", "milliliters": "ml",
    "millilitre": "ml", "millilitres": "ml",
    "liter": "l", "liters": "l", "litre": "l", "litres": "l",
    "teaspoon": "tsp", "teaspoons": "tsp",
    "tablespoon": "tbsp", "tablespoons": "tbsp",
    "fluid ounce": "fl oz", "fluid ounces": "fl oz",
    "fl ozs": "fl oz",
    "cups": "cup",
    "pint": "pt", "pints": "pt",
    "quart": "qt", "quarts": "qt",
    "gallon": "gal", "gallons": "gal",
}
_METRIC_UNITS = {"mg", "g", "kg", "ml", "l"}
_IMPERIAL_UNITS = {"oz", "lb", "tsp", "tbsp", "fl oz", "cup", "pt", "qt", "gal"}


def _normalize_unit(unit: str) -> str:
    unit = " ".join(unit.lower().replace(".", "").split())
    return _UNIT_ALIASES.get(unit, unit)


# --- 1. SEARCH & FILTER (REGEX + FOLDER FILTER) ---
def search_recipes(pattern: str, folder_id: int = None) -> list[dict]:
    """Filter by folder and match recipes using re.search()."""
    with connect() as conn:
        if folder_id is not None:
            rows = conn.execute("SELECT * FROM recipes WHERE folder_id = ?", (folder_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM recipes").fetchall()

    matches = []
    for row in rows:
        text = f"{row['title']} {row['cleaned_text']} {row['raw_text']}"
        if re.search(pattern, text, re.IGNORECASE):
            matches.append(dict(row))
    return matches


# --- 2. BAG-OF-WORDS & DOCUMENT-TERM MATRIX (DTM) ---
def build_dtm() -> tuple[list[str], dict[int, list[int]]]:
    """
    Build a vocabulary and Document-Term Matrix from all saved recipes.
    Each recipe's cleaned_text is a unit of analysis in the corpus.
    Returns (vocabulary, {recipe_id: count_vector}).
    """
    with connect() as conn:
        rows = conn.execute("SELECT id, cleaned_text FROM recipes").fetchall()

    # Create sorted vocabulary of unique terms across the corpus
    vocab = sorted({word for row in rows for word in (row["cleaned_text"] or "").split()})

    # Build a count vector for each document (row = document, col = term)
    dtm = {}
    for row in rows:
        words = (row["cleaned_text"] or "").split()
        dtm[row["id"]] = [words.count(term) for term in vocab]

    return vocab, dtm


# --- 3. SERVING SCALER (REGEX + STRUCTURED) ---
def scale_text_quantities(text: str, factor: float) -> str:
    """Use re.sub() to find numbers (\d+ with optional decimals) and multiply by factor."""
    def multiply(match):
        val = float(match.group()) * factor
        return f"{val:g}"  # Drops unnecessary trailing zeros (e.g., 4.0 -> '4')

    return re.sub(r"\d+(\.\d+)?", multiply, text)


def scale_recipe(recipe_id: int, target_servings: float) -> list[dict]:
    """Scale stored ingredient quantities for a recipe based on target servings."""
    data = get_recipe(recipe_id)
    if not data:
        return []

    base_servings = data["recipe"]["servings"] or 1.0
    factor = target_servings / base_servings

    return [
        {
            "name": ing["name"],
            "quantity": round(ing["quantity"] * factor, 2),
            "unit": ing["unit"],
        }
        for ing in data["ingredients"]
    ]


def detect_unit_system(ingredients: list[dict]) -> str | None:
    """Guess a recipe's unit system from the units used most often."""
    metric_count = 0
    imperial_count = 0
    for ingredient in ingredients:
        unit = _normalize_unit(str(ingredient.get("unit") or ""))
        if unit in _METRIC_UNITS:
            metric_count += 1
        elif unit in _IMPERIAL_UNITS:
            imperial_count += 1

    if metric_count > imperial_count:
        return "metric"
    if imperial_count > metric_count:
        return "imperial"
    if metric_count or imperial_count:
        return "mixed"
    return None


def convert_ingredient_units(ingredients: list[dict], target_system: str) -> list[dict]:
    """Convert recognized ingredient units to metric or imperial units."""
    if target_system not in {"metric", "imperial"}:
        raise ValueError("target_system must be 'metric' or 'imperial'")

    converted = []
    for ingredient in ingredients:
        item = dict(ingredient)
        unit = _normalize_unit(str(item.get("unit") or ""))
        quantity = item.get("quantity")

        if not isinstance(quantity, (int, float)):
            converted.append(item)
            continue

        if unit in _WEIGHT_TO_GRAMS:
            is_metric = unit in {"mg", "g", "kg"}
            if (target_system == "metric") != is_metric:
                grams = quantity * _WEIGHT_TO_GRAMS[unit]
                if target_system == "metric":
                    item["quantity"], item["unit"] = (
                        round(grams / 1000, 2), "kg"
                    ) if grams >= 1000 else (round(grams, 2), "g")
                else:
                    item["quantity"], item["unit"] = (
                        round(grams / _WEIGHT_TO_GRAMS["lb"], 2), "lb"
                    ) if grams >= _WEIGHT_TO_GRAMS["lb"] else (
                        round(grams / _WEIGHT_TO_GRAMS["oz"], 2), "oz"
                    )

        elif unit in _VOLUME_TO_ML:
            is_metric = unit in {"ml", "l"}
            if (target_system == "metric") != is_metric:
                milliliters = quantity * _VOLUME_TO_ML[unit]
                if target_system == "metric":
                    item["quantity"], item["unit"] = (
                        round(milliliters / 1000, 2), "L"
                    ) if milliliters >= 1000 else (round(milliliters, 2), "ml")
                elif milliliters >= _VOLUME_TO_ML["cup"] / 4:
                    item["quantity"] = round(milliliters / _VOLUME_TO_ML["cup"], 2)
                    item["unit"] = "cup"
                elif milliliters >= _VOLUME_TO_ML["tbsp"]:
                    item["quantity"] = round(milliliters / _VOLUME_TO_ML["tbsp"], 2)
                    item["unit"] = "tbsp"
                else:
                    item["quantity"] = round(milliliters / _VOLUME_TO_ML["tsp"], 2)
                    item["unit"] = "tsp"

        converted.append(item)

    return converted


# --- 4. NUTRITION VIEWER ---
def get_nutrition(recipe_id: int) -> dict | None:
    """Retrieve stored or estimated nutrition facts for a recipe."""
    data = get_recipe(recipe_id)
    if not data:
        return None
    ingredients = [
        (ing["quantity"] or 0, ing["unit"] or "", ing["name"])
        for ing in data["ingredients"]
    ]
    values, _ = effective_nutrition(
        data["nutrition"] or {}, ingredients, data["recipe"]["servings"] or 1
    )
    return values


def nutrition_report(recipe_id: int) -> dict | None:
    """Return per-serving nutrition values and identify estimated values."""
    data = get_recipe(recipe_id)
    if not data:
        return None
    ingredients = [
        (ing["quantity"] or 0, ing["unit"] or "", ing["name"])
        for ing in data["ingredients"]
    ]
    values, estimated = effective_nutrition(
        data["nutrition"] or {}, ingredients, data["recipe"]["servings"] or 1
    )
    return {"values": values, "estimated": estimated}


def format_nutrition(report: dict) -> str:
    """Format nutrition values and mark estimates."""
    lines = []
    for key in NUTRIENT_KEYS:
        label = LABELS[key][0]
        suffix = " (estimated)" if key in report["estimated"] else ""
        lines.append(
            f"{label}: {format_value(key, report['values'][key])}{suffix}"
        )
    return "Per serving:\n" + "\n".join(lines)


# --- QUICK STANDALONE TEST ---
if __name__ == "__main__":
    print("Regex search for 'garlic':", [r["title"] for r in search_recipes(r"garlic")])

    vocab, dtm = build_dtm()
    print("Vocabulary:", vocab)
    print("DTM:", dtm)

    print("Scaled text (2x):", scale_text_quantities("2.5 cups flour and 1 tsp salt", 2))
    print("Scaled recipe #1 (4 servings):", scale_recipe(1, 4))
    print("Nutrition #1:", get_nutrition(1))