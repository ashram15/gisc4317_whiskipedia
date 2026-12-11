import math
import re

from database import get_recipe, list_recipes
from nutrition import LABELS, NUTRIENT_KEYS, effective_nutrition, format_value
from recipe_ingestion import preprocess_nlp

_FRAC = ((0.25, "¼"), (0.50, "½"), (0.75, "¾"))


def fmt_qty(x: float) -> str:
    """Format a quantity with cooking fractions (0.5 -> ½, 1.25 -> 1 ¼)."""
    if x is None or x <= 0:
        return ""
    whole = int(math.floor(x + 1e-9))
    frac = x - whole
    for value, glyph in _FRAC:
        if abs(frac - value) < 0.04:
            return glyph if whole == 0 else f"{whole} {glyph}"
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _searchable_text(entry: dict) -> str:
    """Combine a recipe's fields into searchable text."""
    rec = entry["recipe"]
    ing_names = " ".join(ing["name"] for ing in entry["ingredients"] if ing.get("name"))
    return " ".join(
        part for part in (
            rec.get("name") or "",
            rec.get("description") or "",
            ing_names,
            rec.get("instructions") or "",
        )
        if part
    )


# --- 1. SEARCH & FILTER (REGEX) ---
def search_recipes(pattern: str) -> list[dict]:
    """Match saved recipes using re.search() over raw and NLP-stemmed text."""
    entries = list_recipes()

    matches = []
    for entry in entries:
        raw_text = _searchable_text(entry)
        cleaned_text = preprocess_nlp(raw_text)
        text = f"{raw_text} {cleaned_text}"
        try:
            hit = re.search(pattern, text, re.IGNORECASE)
        except re.error:
            hit = pattern.casefold() in text.casefold()
        if hit:
            matches.append(dict(entry["recipe"]))
    return matches


# --- 2. BAG-OF-WORDS & DOCUMENT-TERM MATRIX (DTM) ---
def build_dtm() -> tuple[list[str], dict[int, list[int]]]:
    """Build a vocabulary and Document-Term Matrix from all saved recipes."""
    entries = list_recipes()
    docs = {
        entry["recipe"]["id"]: preprocess_nlp(_searchable_text(entry)).split()
        for entry in entries
    }

    vocab = sorted({word for words in docs.values() for word in words})
    dtm = {
        rid: [words.count(term) for term in vocab]
        for rid, words in docs.items()
    }
    return vocab, dtm


# --- 3. SERVING SCALER (REGEX + STRUCTURED) ---
def scale_text_quantities(text: str, factor: float) -> str:
    """Use re.sub() to find numbers (\\d+ with optional decimals) and multiply by factor."""
    def multiply(match):
        val = float(match.group()) * factor
        return f"{val:g}"

    return re.sub(r"\d+(\.\d+)?", multiply, text)


def scale_recipe(recipe_id: int, target_servings: float) -> list[dict]:
    """Scale stored ingredient quantities for a recipe based on target servings."""
    data = get_recipe(recipe_id)
    if not data:
        return []

    base_servings = data["recipe"]["servings"] or 1.0
    factor = target_servings / base_servings

    scaled = []
    for ing in data["ingredients"]:
        quantity = None
        if ing["quantity"] is not None:
            quantity = round(ing["quantity"] * factor, 3)
        scaled.append({
            "name": ing["name"],
            "quantity": quantity,
            "unit": ing["unit"],
            "display": " ".join(part for part in (
                fmt_qty(quantity) if quantity is not None else "",
                ing["unit"] or "", ing["name"]) if part),
        })
    return scaled


# --- 4. NUTRITION VIEWER (stored facts + estimate from the ingredient table) ---
def nutrition_report(recipe_id: int) -> dict | None:
    """Return per-serving values and which of them were estimated."""
    data = get_recipe(recipe_id)
    if not data:
        return None
    ingredients = [(ing["quantity"] or 0, ing["unit"] or "", ing["name"])
                   for ing in data["ingredients"]]
    values, estimated = effective_nutrition(
        data["nutrition"] or {}, ingredients,
        data["recipe"]["servings"] or 1)
    return {"values": values, "estimated": estimated}


def get_nutrition(recipe_id: int) -> dict | None:
    """Retrieve (or estimate) nutrition facts for a recipe."""
    report = nutrition_report(recipe_id)
    return report["values"] if report else None


def format_nutrition(report: dict) -> str:
    """Human-readable summary, marking the values that were estimated."""
    lines = []
    estimated = report["estimated"]
    for key in NUTRIENT_KEYS:
        label, _unit = LABELS[key]
        suffix = " (estimated)" if key in estimated else ""
        lines.append(f"{label}: {format_value(key, report['values'][key])}{suffix}")
    return "\n".join(lines)


# --- QUICK STANDALONE TEST ---
if __name__ == "__main__":
    print("Regex search for 'garlic':", [r["title"] for r in search_recipes(r"garlic")])
    vocab, dtm = build_dtm()
    print("Vocabulary:", vocab)
    print("DTM:", dtm)
    print("Scaled text (2x):", scale_text_quantities("2.5 cups flour and 1 tsp salt", 2))
    print("Scaled recipe #1 (4 servings):", scale_recipe(1, 4))
    report = nutrition_report(1)
    print("Nutrition #1:", format_nutrition(report) if report else None)
