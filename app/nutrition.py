from __future__ import annotations

from functools import lru_cache

from app.ingredient_data import estimate_nutrition

# Nutrient key groupings and display labels with units
HEADLINE_KEYS = ("calories", "protein_g", "carbs_g", "fat_g")
EXTRA_KEYS = ("fiber_g", "sugar_g", "cholesterol_mg", "sodium_mg")
NUTRIENT_KEYS = HEADLINE_KEYS + EXTRA_KEYS

LABELS = {
    "calories": ("Calories", "kcal"),
    "protein_g": ("Protein", "g"),
    "carbs_g": ("Carbs", "g"),
    "fat_g": ("Fat", "g"),
    "fiber_g": ("Fiber", "g"),
    "sugar_g": ("Sugar", "g"),
    "cholesterol_mg": ("Cholesterol", "mg"),
    "sodium_mg": ("Sodium", "mg"),
}


# Caches ingredient based nutrition estimates per serving
@lru_cache(maxsize=512)
def _estimate(ingredients: tuple, servings: int) -> dict:
    est = estimate_nutrition(list(ingredients), servings)
    return {k: float(est.get(k) or 0) for k in NUTRIENT_KEYS}


# Merges stored nutrition values with ingredient estimates for missing fields
def effective_nutrition(stored, ingredients, servings) -> tuple[dict, set[str]]:
    stored = stored or {}
    values = {k: float(stored.get(k) or 0) if k in stored.keys() else 0.0
              for k in NUTRIENT_KEYS}
    has_facts = any(values[k] for k in HEADLINE_KEYS)
    wanted = EXTRA_KEYS if has_facts else NUTRIENT_KEYS
    missing = [k for k in wanted if not values[k]]
    if not missing:
        return values, set()
    est = _estimate(tuple((float(q or 0), u or "", i) for q, u, i in ingredients),
                    max(1, int(servings or 1)))
    estimated: set[str] = set()
    for k in missing:
        if est[k]:
            values[k] = est[k]
            estimated.add(k)
    if not has_facts:
        estimated = set(NUTRIENT_KEYS)
    return values, estimated


# Formats a nutrient value with its display unit
def format_value(key: str, value: float) -> str:
    unit = LABELS[key][1]
    if key == "calories" or unit == "mg":
        return f"{int(round(value))} {unit}"
    return f"{round(value, 1):g} {unit}"
