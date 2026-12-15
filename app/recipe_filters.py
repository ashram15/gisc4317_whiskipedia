from __future__ import annotations

from dataclasses import dataclass, field, replace

from app.nutrition import LABELS, NUTRIENT_KEYS, effective_nutrition

# Range filter field groups and display labels
TIME_FIELDS = {
    "prep_minutes": ("Prep time", "min"),
    "cook_minutes": ("Cook time", "min"),
    "total_minutes": ("Total time", "min"),
}
SIZE_FIELDS = {
    "step_count": ("Steps", ""),
    "ingredient_count": ("Ingredients", ""),
    "base_servings": ("Servings", ""),
}
NUTRITION_FIELDS = dict(LABELS)
RANGE_FIELDS = {**TIME_FIELDS, **SIZE_FIELDS, **NUTRITION_FIELDS}

# Sort options with ascending and descending labels
SORT_FIELDS = {
    "created": ("Date added", "Oldest first", "Newest first"),
    "title": ("Title", "A–Z", "Z–A"),
    **{k: (lbl, "Shortest first", "Longest first") for k, (lbl, _u) in TIME_FIELDS.items()},
    **{k: (f"Number of {lbl.lower()}" if k != "base_servings" else lbl,
           "Fewest first", "Most first") for k, (lbl, _u) in SIZE_FIELDS.items()},
    **{k: (lbl, f"Least {lbl.lower()} first", f"Most {lbl.lower()} first")
       for k, (lbl, _u) in NUTRITION_FIELDS.items()},
}


# Holds active library filter ranges, ingredient terms, category, and sort order
@dataclass
class RecipeFilters:
    ranges: dict = field(default_factory=dict)
    category: str = ""
    include: str = ""
    exclude: str = ""
    sort_key: str = "created"
    descending: bool = True

    # Returns a shallow copy with an independent ranges dict
    def copy(self) -> "RecipeFilters":
        return replace(self, ranges=dict(self.ranges))

    # Counts active narrowing criteria excluding sorting
    def active_count(self) -> int:
        n = sum(1 for lo, hi in self.ranges.values() if lo is not None or hi is not None)
        return n + sum(1 for v in (self.category, _terms(self.include),
                                   _terms(self.exclude)) if v)

    # Returns whether the default newest first sort is active
    def is_default_sort(self) -> bool:
        return self.sort_key == "created" and self.descending

    # Formats a short summary of the current sort order
    def sort_label(self) -> str:
        name, asc, desc = SORT_FIELDS[self.sort_key]
        order = desc if self.descending else asc
        if self.sort_key == "created" or self.sort_key in NUTRITION_FIELDS:
            return order
        return f"{name}: {order[0].lower()}{order[1:]}" if self.sort_key != "title" \
            else f"Title {order}"


# Splits comma separated ingredient filter terms
def _terms(text: str) -> list[str]:
    return [t.strip().casefold() for t in (text or "").split(",") if t.strip()]


# Enriches database recipe rows with computed nutrition, total time, and ingredient text
def build_records(rows, ingredients_by_recipe: dict) -> list[dict]:
    records = []
    for row in rows:
        rec = dict(row)
        ings = ingredients_by_recipe.get(rec["id"], [])
        stored = {k: rec.get(k) for k in NUTRIENT_KEYS}
        nut, _estimated = effective_nutrition(stored, ings, rec.get("base_servings"))
        rec.update(nut)
        rec["prep_minutes"] = int(rec.get("prep_minutes") or 0)
        rec["cook_minutes"] = int(rec.get("cook_minutes") or 0)
        rec["total_minutes"] = rec["prep_minutes"] + rec["cook_minutes"]
        rec["ingredient_text"] = " | ".join(str(i[2]) for i in ings).casefold()
        records.append(rec)
    return records


# Checks whether a recipe record satisfies all active filter criteria
def matches(rec: dict, f: RecipeFilters) -> bool:
    for key, (lo, hi) in f.ranges.items():
        value = float(rec.get(key) or 0)
        if lo is not None and value < lo:
            return False
        if hi is not None and value > hi:
            return False
    if f.category and (rec.get("category") or "").casefold() != f.category.casefold():
        return False
    text = rec.get("ingredient_text", "")
    if any(t not in text for t in _terms(f.include)):
        return False
    if any(t in text for t in _terms(f.exclude)):
        return False
    return True


# Filters recipe records and sorts them with title tie breaking
def apply(records: list[dict], f: RecipeFilters) -> list[dict]:
    kept = [r for r in records if matches(r, f)]
    kept.sort(key=lambda r: (r.get("title") or "").casefold())
    if f.sort_key == "created":
        kept.sort(key=lambda r: (r.get("created_at") or "", r["id"]),
                  reverse=f.descending)
    elif f.sort_key == "title":
        kept.sort(key=lambda r: (r.get("title") or "").casefold(),
                  reverse=f.descending)
    else:
        kept.sort(key=lambda r: float(r.get(f.sort_key) or 0), reverse=f.descending)
    return kept
