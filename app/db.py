from __future__ import annotations

import asyncio
import json
import math
import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import schema_and_crud
from app.schema_parser import split_ingredient

# Database paths and top level pseudo folder name
DB_PATH = Path(schema_and_crud.DB_FILENAME)
STORES_JSON = PROJECT_ROOT / "data" / "dallas_stores.json"

ALL_FOLDERS = "All recipes"

# Companion tables for folders, UI metadata, and grocery stores
AUX_SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS recipe_meta (
    recipe_id     INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE,
    category      TEXT DEFAULT '',
    tags          TEXT DEFAULT '',
    base_servings INTEGER NOT NULL DEFAULT 4,
    favorite      INTEGER DEFAULT 0,
    rating        INTEGER DEFAULT 0,
    folder_id     INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    created_at    TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS stores (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    osm_id  TEXT UNIQUE,                 -- e.g. "node/123" (OpenStreetMap)
    name    TEXT NOT NULL,
    brand   TEXT DEFAULT '',
    kind    TEXT DEFAULT '',             -- supermarket | grocery
    address TEXT DEFAULT '',
    lat     REAL NOT NULL,
    lng     REAL NOT NULL
);
"""

PIPELINE_STAGES = [
    "Recipe schema markup",
    "AI fallback",
    "User verification",
    "Backend data cleaning",
    "Database storage",
]

NUTRIENT_KEYS = ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g",
                 "sugar_g", "cholesterol_mg", "sodium_mg")

_NUTRITION_ALIASES = {
    "calories": "calories",
    "protein": "protein_g",
    "protein_g": "protein_g",
    "proteincontent": "protein_g",
    "carbs": "carbs_g",
    "carbs_g": "carbs_g",
    "carbohydratecontent": "carbs_g",
    "fat": "fat_g",
    "fat_g": "fat_g",
    "fatcontent": "fat_g",
    "fiber": "fiber_g",
    "fiber_g": "fiber_g",
    "fibercontent": "fiber_g",
    "sugar": "sugar_g",
    "sugar_g": "sugar_g",
    "sugarcontent": "sugar_g",
    "cholesterol": "cholesterol_mg",
    "cholesterol_mg": "cholesterol_mg",
    "cholesterolcontent": "cholesterol_mg",
    "sodium": "sodium_mg",
    "sodium_mg": "sodium_mg",
    "sodiumcontent": "sodium_mg",
}

_FOLDERS = ["Breakfast", "Weeknight dinners", "Baking", "Desserts"]

_RECIPES = [
    dict(title="Classic Chocolate Chip Cookies", folder="Baking",
         description="Crisp-edged, chewy chocolate chip cookies with brown sugar and vanilla.",
         url="https://www.allrecipes.com/recipe/10813/best-chocolate-chip-cookies/",
         category="Baking", tags="dessert,kids,crowd-pleaser",
         servings=12, prep=15, cook=12, rating=5, favorite=True,
         thumb_emoji="\U0001F36A",
         ingredients=[
             (2.25, "cup", "all-purpose flour"), (1.0, "tsp", "baking soda"),
             (0.5, "tsp", "salt"), (1.0, "cup", "unsalted butter, softened"),
             (0.75, "cup", "granulated sugar"), (0.75, "cup", "packed brown sugar"),
             (2, "", "large eggs"), (1.5, "tsp", "vanilla extract"),
             (2.0, "cup", "semisweet chocolate chips"),
         ],
         steps=[
             "Preheat oven to 375\u00B0F (190\u00B0C). Line two baking sheets with parchment.",
             "Whisk flour, baking soda and salt in a bowl; set aside.",
             "Cream butter and both sugars until light and fluffy, about 3 minutes.",
             "Beat in eggs one at a time, then vanilla.",
             "Fold dry mixture into the wet ingredients, then stir in chocolate chips.",
             "Drop rounded tablespoons of dough 2 inches apart onto the sheets.",
             "Bake 9\u201312 minutes until golden at the edges. Cool 5 minutes before transferring.",
         ],
         nutrition=dict(calories=226, protein_g=2.8, carbs_g=31, fat_g=10.5,
                        fiber_g=1.2, sugar_g=19, cholesterol_mg=35,
                        sodium_mg=148)),
    dict(title="Fluffy Buttermilk Pancakes", folder="Breakfast",
         description="Light, tender buttermilk griddle pancakes.",
         url="https://www.youtube.com/watch?v=pancake-video-example",
         category="Breakfast", tags="quick,morning,sunday brunch",
         servings=4, prep=10, cook=15, rating=5, favorite=True,
         thumb_emoji="\U0001F95E",
         ingredients=[
             (2.0, "cup", "all-purpose flour"), (2.0, "tbsp", "sugar"),
             (1.0, "tsp", "baking powder"), (0.5, "tsp", "baking soda"),
             (0.5, "tsp", "salt"), (2.0, "cup", "buttermilk"),
             (2, "", "large eggs"), (3.0, "tbsp", "melted butter"),
         ],
         steps=[
             "Whisk dry ingredients together in a large bowl.",
             "In another bowl, whisk buttermilk, eggs and melted butter.",
             "Pour wet into dry and stir until just combined \u2014 lumps are fine.",
             "Rest the batter 10 minutes while a griddle heats to medium.",
             "Ladle 1/3-cup portions onto the griddle; flip when bubbles pop on top.",
             "Cook second side 1\u20132 minutes; keep warm and serve with maple syrup.",
         ],
         nutrition=dict(calories=430, protein_g=13, carbs_g=58, fat_g=15,
                        fiber_g=1.8, sugar_g=12, cholesterol_mg=85,
                        sodium_mg=620)),
    dict(title="One-Pot Beef Stroganoff", folder="Weeknight dinners",
         description="Savory seared beef and mushrooms simmered with egg noodles and sour cream.",
         url="https://www.foodnetwork.com/recipes/beef-stroganoff-example",
         category="Weeknight dinners", tags="one-pot,comfort food,30 minutes",
         servings=4, prep=10, cook=25, rating=4, favorite=False,
         thumb_emoji="\U0001F372",
         ingredients=[
             (1.0, "lb", "beef sirloin, thinly sliced"), (8.0, "oz", "egg noodles"),
             (1, "", "yellow onion, diced"), (8.0, "oz", "cremini mushrooms, sliced"),
             (2.0, "tbsp", "flour"), (2.0, "cup", "beef broth"),
             (1.0, "tbsp", "Dijon mustard"), (0.66, "cup", "sour cream"),
             (2.0, "tbsp", "chopped fresh dill"),
         ],
         steps=[
             "Sear the beef in a wide pot over high heat; set aside.",
             "Cook onion and mushrooms until browned, 6\u20138 minutes.",
             "Stir in flour, then broth and Dijon; simmer until slightly thickened.",
             "Return beef, add noodles and enough water to cover; simmer 10 minutes.",
             "Off heat, fold in sour cream and dill. Season and serve.",
         ],
         nutrition=dict(calories=610, protein_g=38, carbs_g=62, fat_g=24,
                        fiber_g=3.4, sugar_g=6, cholesterol_mg=115,
                        sodium_mg=780)),
    dict(title="Smoky Three-Bean Chili", folder="Weeknight dinners",
         description="Hearty vegan chili packed with three beans and smoked paprika.",
         url="https://www.budgetbytes.com/three-bean-chili-example/",
         category="Weeknight dinners", tags="vegan,meal prep,freezer-friendly",
         servings=6, prep=10, cook=35, rating=4, favorite=True,
         thumb_emoji="\U0001F372",
         ingredients=[
             (1.0, "tbsp", "olive oil"), (2, "", "red bell peppers, diced"),
             (1, "", "yellow onion, diced"), (3, "", "garlic cloves, minced"),
             (2.0, "tbsp", "chili powder"), (1.0, "tbsp", "smoked paprika"),
             (2.0, "tsp", "ground cumin"), (28.0, "oz", "crushed tomatoes"),
             (15.5, "oz", "black beans, drained"), (15.5, "oz", "pinto beans, drained"),
             (15.5, "oz", "kidney beans, drained"), (2.0, "cup", "vegetable broth"),
         ],
         steps=[
             "Sweat onion and peppers in oil until soft, about 6 minutes.",
             "Add garlic and all spices; toast 1 minute until fragrant.",
             "Add tomatoes, beans and broth; simmer uncovered 30 minutes.",
             "Season to taste and top with avocado, lime or tortilla chips.",
         ],
         nutrition=dict(calories=310, protein_g=14, carbs_g=52, fat_g=6,
                        fiber_g=15, sugar_g=9, cholesterol_mg=0,
                        sodium_mg=520)),
    dict(title="Banana Bread with Walnuts", folder="Baking",
         description="Moist cinnamon-spiced banana loaf studded with toasted walnuts.",
         url="https://www.simplyrecipes.com/recipes/banana_bread_example/",
         category="Baking", tags="freezer-friendly,ripened bananas",
         servings=10, prep=15, cook=60, rating=5, favorite=False,
         thumb_emoji="\U0001F34C",
         ingredients=[
             (3, "", "very ripe bananas"), (0.75, "cup", "brown sugar"),
             (2, "", "large eggs"), (0.5, "cup", "vegetable oil"),
             (1.75, "cup", "all-purpose flour"), (1.0, "tsp", "baking soda"),
             (0.5, "tsp", "salt"), (0.75, "cup", "chopped walnuts"),
             (1.0, "tsp", "cinnamon"),
         ],
         steps=[
             "Preheat oven to 350\u00B0F; butter a 9x5-inch loaf pan.",
             "Mash bananas, then whisk in sugar, eggs and oil.",
             "Fold in flour, baking soda, salt and cinnamon until just combined.",
             "Stir in walnuts and scrape the batter into the pan.",
             "Bake 55\u201365 minutes until a skewer comes out clean; cool before slicing.",
         ],
         nutrition=dict(calories=342, protein_g=5.2, carbs_g=45, fat_g=16,
                        fiber_g=2.3, sugar_g=24, cholesterol_mg=45,
                        sodium_mg=230)),
    dict(title="Margherita Flatbread Pizza", folder="Weeknight dinners",
         description="Blistered flatbread topped with San Marzano tomatoes, fresh mozzarella and basil.",
         url="https://www.seriouseats.com/margherita-flatbread-example",
         category="Weeknight dinners", tags="quick,five ingredients,meatless",
         servings=4, prep=10, cook=12, rating=3, favorite=False,
         thumb_emoji="\U0001F355",
         ingredients=[
             (2, "", "flatbreads or naan"), (0.5, "cup", "crushed San Marzano tomatoes"),
             (8.0, "oz", "fresh mozzarella, torn"), (1.0, "tbsp", "olive oil"),
             (6, "", "basil leaves"), (0.5, "tsp", "flaky salt"),
         ],
         steps=[
             "Heat oven (with a steel or stone inside) to 500\u00B0F.",
             "Spread crushed tomatoes thinly over each flatbread.",
             "Scatter mozzarella and drizzle with olive oil.",
             "Bake 10\u201312 minutes until blistered at the edges.",
             "Finish with basil and flaky salt; slice and serve hot.",
         ],
         nutrition=dict(calories=445, protein_g=19, carbs_g=41, fat_g=23,
                        fiber_g=2.6, sugar_g=5, cholesterol_mg=45,
                        sodium_mg=690)),
]


# Runs an async CRUD coroutine synchronously
def _run(coro):
    return asyncio.run(coro)


# Parses numeric or numeric string values into floats
def _to_float(value) -> float:
    if value in (None, ""):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"-?\d+(?:\.\d+)?", str(value))
        return float(m.group()) if m else 0.0


# Deserializes stored ingredient JSON or lines into dicts
def _parse_ingredients(raw) -> list[dict]:
    if not raw:
        return []
    data = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = [line.strip() for line in text.splitlines() if line.strip()]
    if isinstance(data, str):
        data = [line.strip() for line in data.splitlines() if line.strip()]
    if not isinstance(data, list):
        return []

    out: list[dict] = []
    for entry in data:
        if isinstance(entry, dict):
            qty = _to_float(entry.get("quantity", entry.get("qty", entry.get("amount", 0))))
            unit = str(entry.get("unit") or "").strip()
            item = str(entry.get("item") or entry.get("name") or entry.get("ingredient") or "").strip()
            if item or qty:
                out.append({"quantity": qty, "unit": unit, "item": item})
        elif isinstance(entry, (list, tuple)) and len(entry) >= 3:
            out.append({
                "quantity": _to_float(entry[0]),
                "unit": str(entry[1] or "").strip(),
                "item": str(entry[2] or "").strip(),
            })
        elif isinstance(entry, str) and entry.strip():
            qty, unit, item = split_ingredient(entry)
            out.append({
                "quantity": float(qty or 0.0),
                "unit": unit,
                "item": item,
            })
    return out


# Serializes ingredient tuples, dicts, or strings to JSON
def _serialize_ingredients(items) -> str:
    rows: list[dict] = []
    for entry in items or []:
        if isinstance(entry, dict):
            rows.append({
                "quantity": _to_float(entry.get("quantity", entry.get("qty", 0))),
                "unit": str(entry.get("unit") or "").strip(),
                "item": str(entry.get("item") or entry.get("name") or "").strip(),
            })
        elif isinstance(entry, (list, tuple)):
            padded = (list(entry) + [0, "", ""])[:3]
            rows.append({
                "quantity": _to_float(padded[0]),
                "unit": str(padded[1] or "").strip(),
                "item": str(padded[2] or "").strip(),
            })
        elif isinstance(entry, str) and entry.strip():
            qty, unit, item = split_ingredient(entry)
            rows.append({
                "quantity": float(qty or 0.0),
                "unit": unit,
                "item": item,
            })
    return json.dumps(rows)


# Deserializes stored instruction steps into a string list
def _parse_instructions(raw) -> list[str]:
    if not raw:
        return []
    data = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return [line.strip() for line in text.splitlines() if line.strip()]
    if isinstance(data, str):
        return [line.strip() for line in data.splitlines() if line.strip()]
    if not isinstance(data, list):
        return []

    steps: list[str] = []
    for entry in data:
        if isinstance(entry, dict):
            text = str(entry.get("text") or entry.get("step") or "").strip()
            if text:
                steps.append(text)
        elif entry is not None:
            text = str(entry).strip()
            if text:
                steps.append(text)
    return steps


# Serializes step strings into a JSON list
def _serialize_instructions(steps) -> str:
    if isinstance(steps, str):
        items = [line.strip() for line in steps.splitlines() if line.strip()]
    else:
        items = [str(s).strip() for s in (steps or []) if str(s).strip()]
    return json.dumps(items)


# Parses stored nutrition JSON into canonical keys
def _parse_nutrition(raw) -> dict[str, float]:
    if not raw:
        return {}
    data = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {}
    if not isinstance(data, dict):
        return {}

    out: dict[str, float] = {}
    for k, v in data.items():
        canonical = _NUTRITION_ALIASES.get(str(k).strip().lower())
        if canonical is not None and v not in (None, ""):
            out[canonical] = _to_float(v)
    return out


# Serializes nutrition values into JSON
def _serialize_nutrition(nut) -> str:
    parsed = _parse_nutrition(nut)
    return json.dumps(parsed)


# Normalizes a raw recipe row into a dictionary
def _unpack_recipe_row(row) -> dict:
    if isinstance(row, sqlite3.Row):
        rid = row["id"]
        name = row["name"]
        description = row["description"]
        prep_time = row["prep_time"]
        cook_time = row["cook_time"]
        instructions_raw = row["instructions"]
        ingredients_raw = row["ingredients"]
        url = row["url"]
        nutrition_raw = row["nutrition_info"]
    else:
        (rid, name, description, prep_time, cook_time,
         instructions_raw, ingredients_raw, url, nutrition_raw) = row

    ingredients = _parse_ingredients(ingredients_raw)
    steps = _parse_instructions(instructions_raw)
    nutrition = _parse_nutrition(nutrition_raw)
    prep_val = float(prep_time or 0)
    cook_val = float(cook_time or 0)
    url_str = url or ""
    desc_str = description or ""

    return {
        "id": int(rid),
        "name": name,
        "title": name,
        "description": desc_str,
        "notes": desc_str,
        "url": url_str,
        "source_url": url_str,
        "prep_time": prep_val,
        "cook_time": cook_val,
        "prep_minutes": int(round(prep_val)),
        "cook_minutes": int(round(cook_val)),
        "instructions": steps,
        "steps": steps,
        "ingredients": ingredients,
        "nutrition_info": nutrition,
        "nutrition": nutrition,
    }


# Loads UI metadata keyed by recipe id
def _meta_map(conn) -> dict[int, dict]:
    rows = conn.execute(
        """SELECT m.recipe_id, m.category, m.tags, m.base_servings,
                  m.favorite, m.rating, m.folder_id, m.created_at,
                  f.name AS folder_name
           FROM recipe_meta m
           LEFT JOIN folders f ON f.id = m.folder_id"""
    ).fetchall()
    return {int(r["recipe_id"]): dict(r) for r in rows}


# Combines core recipe columns with UI metadata and counts
def _merge_recipe(base: dict, meta: dict | None) -> dict:
    meta = meta or {}
    merged = dict(base)
    folder_name = meta.get("folder_name") or ""
    merged.update({
        "category": meta.get("category") or "",
        "tags": meta.get("tags") or "",
        "base_servings": int(meta.get("base_servings") or 4),
        "favorite": int(meta.get("favorite") or 0),
        "rating": int(meta.get("rating") or 0),
        "folder_id": meta.get("folder_id"),
        "folder_name": folder_name,
        "folder": folder_name,
        "created_at": meta.get("created_at") or "",
        "step_count": len(base["steps"]),
        "ingredient_count": len(base["ingredients"]),
    })
    nut = base["nutrition"]
    for k in NUTRIENT_KEYS:
        merged[k] = float(nut.get(k) or 0)
    return merged


# Inserts or updates a recipe metadata row
def _ensure_meta(conn, rid: int, *, category: str = "", tags: str = "",
                 base_servings: int = 4, favorite: int = 0, rating: int = 0,
                 folder_id: int | None = None) -> None:
    conn.execute(
        """INSERT INTO recipe_meta
               (recipe_id, category, tags, base_servings, favorite, rating, folder_id)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(recipe_id) DO UPDATE SET
               category = excluded.category,
               tags = excluded.tags,
               base_servings = excluded.base_servings,
               favorite = excluded.favorite,
               rating = excluded.rating,
               folder_id = excluded.folder_id""",
        (rid, category, tags, int(base_servings), int(bool(favorite)),
         int(rating), folder_id),
    )


# Opens the database, applies schemas, and seeds starter data once
def connect(path=None) -> sqlite3.Connection:
    if path is None:
        path = Path(schema_and_crud.DB_FILENAME)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _run(schema_and_crud.create_recipe_table(conn=conn))
    conn.executescript(AUX_SCHEMA)
    _migrate_stores(conn)
    if _is_empty(conn):
        _seed(conn)
    if conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0] == 0:
        import_stores(conn)
    return conn


# Opens an in memory database for headless verification
def connect_memory() -> sqlite3.Connection:
    return connect(":memory:")


# Rebuilds legacy stores tables lacking an osm_id column
def _migrate_stores(conn) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(stores)")}
    if "osm_id" not in cols:
        conn.execute("DROP TABLE stores")
        conn.executescript(AUX_SCHEMA)
        conn.commit()


# Imports bundled Dallas grocery stores from JSON
def import_stores(conn, path=None) -> int:
    path = STORES_JSON if path is None else path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    return upsert_stores(conn, data["stores"])


# Inserts or updates store rows keyed by osm_id
def upsert_stores(conn, stores: list[dict]) -> int:
    before = conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
    conn.executemany(
        """INSERT INTO stores(osm_id, name, brand, kind, address, lat, lng)
           VALUES (:osm_id, :name, :brand, :kind, :address, :lat, :lng)
           ON CONFLICT(osm_id) DO UPDATE SET
               name = excluded.name, brand = excluded.brand,
               kind = excluded.kind, address = excluded.address,
               lat = excluded.lat, lng = excluded.lng""",
        stores)
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0] - before


# Checks whether the recipes table has no rows
def _is_empty(conn) -> bool:
    return len(_run(schema_and_crud.list_recipes(conn=conn))) == 0


# Seeds default folders and sample recipes into an empty database
def _seed(conn) -> None:
    folder_ids: dict[str, int] = {}
    for name in _FOLDERS:
        row = conn.execute("SELECT id FROM folders WHERE name = ?", (name,)).fetchone()
        if row is not None:
            folder_ids[name] = int(row["id"])
        else:
            cur = conn.execute("INSERT INTO folders(name) VALUES (?)", (name,))
            folder_ids[name] = int(cur.lastrowid)
    for r in _RECIPES:
        rid = _run(schema_and_crud.insert_recipe(
            r["title"],
            r.get("description", ""),
            float(r["prep"]),
            float(r["cook"]),
            _serialize_instructions(r["steps"]),
            _serialize_ingredients(r["ingredients"]),
            r["url"],
            _serialize_nutrition(r["nutrition"]),
            conn=conn,
        ))
        _ensure_meta(
            conn,
            int(rid),
            category=r["category"],
            tags=r["tags"],
            base_servings=int(r["servings"]),
            favorite=int(bool(r["favorite"])),
            rating=int(r["rating"]),
            folder_id=folder_ids[r["folder"]],
        )
    conn.commit()


# Returns All recipes followed by sorted folder names
def folders(conn) -> list[str]:
    return [ALL_FOLDERS] + [r["name"] for r in
                            conn.execute("SELECT name FROM folders ORDER BY name")]


# Returns sorted user folder names
def folder_names(conn) -> list[str]:
    return [r["name"] for r in conn.execute("SELECT name FROM folders ORDER BY name")]


# Returns distinct recipe categories sorted alphabetically
def categories(conn) -> list[str]:
    rows = conn.execute(
        """SELECT DISTINCT m.category FROM recipe_meta m
           JOIN recipes r ON r.id = m.recipe_id"""
    ).fetchall()
    cats = {(r["category"] or "").strip() for r in rows}
    return sorted((c for c in cats if c), key=str.casefold)


# Creates a validated user folder and returns its id
def create_folder(conn, name: str) -> int:
    name = name.strip()
    if not name:
        raise ValueError("Folder name can't be empty.")
    if name.casefold() == ALL_FOLDERS.casefold():
        raise ValueError(f'"{ALL_FOLDERS}" is a built-in view, not a folder.')
    if conn.execute("SELECT 1 FROM folders WHERE name = ? COLLATE NOCASE",
                    (name,)).fetchone() is not None:
        raise ValueError(f'A folder named "{name}" already exists.')
    cur = conn.execute("INSERT INTO folders(name) VALUES (?)", (name,))
    conn.commit()
    return int(cur.lastrowid)


# Renames an existing folder after checking for conflicts
def rename_folder(conn, old_name: str, new_name: str) -> None:
    new_name = new_name.strip()
    row = conn.execute("SELECT id FROM folders WHERE name = ?",
                       (old_name,)).fetchone()
    if row is None:
        raise ValueError(f'Folder "{old_name}" no longer exists.')
    if not new_name:
        raise ValueError("Folder name can't be empty.")
    if new_name.casefold() == ALL_FOLDERS.casefold():
        raise ValueError(f'"{ALL_FOLDERS}" is a built-in view, not a folder.')
    clash = conn.execute(
        "SELECT id FROM folders WHERE name = ? COLLATE NOCASE AND id <> ?",
        (new_name, row["id"])).fetchone()
    if clash is not None:
        raise ValueError(f'A folder named "{new_name}" already exists.')
    conn.execute("UPDATE folders SET name=? WHERE id=?", (new_name, row["id"]))
    conn.commit()


# Deletes a folder while leaving its recipes unfiled
def delete_folder(conn, name: str) -> None:
    row = conn.execute("SELECT id FROM folders WHERE name = ?",
                       (name,)).fetchone()
    if row is None:
        return
    conn.execute("UPDATE recipe_meta SET folder_id=NULL WHERE folder_id=?",
                 (row["id"],))
    conn.execute("DELETE FROM folders WHERE id=?", (row["id"],))
    conn.commit()


# Counts recipes assigned to a folder
def folder_recipe_count(conn, name: str) -> int:
    row = conn.execute(
        """SELECT COUNT(*) FROM recipe_meta m
           JOIN recipes r ON r.id = m.recipe_id
           JOIN folders f ON f.id = m.folder_id
           WHERE f.name = ?""",
        (name,)).fetchone()
    return int(row[0]) if row is not None else 0


# Queries recipes with optional search, folder, favorites, and sort
def recipes(conn, query: str = "", folder: str = "All recipes",
            favorites_only: bool = False, sort: str = "newest") -> list[dict]:
    raw_rows = _run(schema_and_crud.list_recipes(conn=conn))
    metas = _meta_map(conn)
    needle = (query or "").strip().casefold()

    out: list[dict] = []
    for raw in raw_rows:
        base = _unpack_recipe_row(raw)
        rec = _merge_recipe(base, metas.get(base["id"]))
        if folder and folder != ALL_FOLDERS and rec["folder_name"] != folder:
            continue
        if favorites_only and not rec["favorite"]:
            continue
        if needle:
            haystack_parts = [
                rec["title"],
                rec["description"],
                rec["tags"],
                rec["category"],
                *(ing["item"] for ing in base["ingredients"]),
            ]
            if not any(needle in (part or "").casefold() for part in haystack_parts):
                continue
        out.append(rec)

    if sort == "title":
        out.sort(key=lambda r: (r["title"] or "").casefold())
    else:
        out.sort(key=lambda r: (r["created_at"] or "", r["id"]), reverse=True)
    return out


# Maps each requested recipe id to its ingredient tuples
def ingredients_by_recipe(conn, recipe_ids) -> dict[int, list[tuple]]:
    ids = [int(rid) for rid in recipe_ids]
    out: dict[int, list[tuple]] = {rid: [] for rid in ids}
    if not ids:
        return out
    wanted = set(ids)
    for raw in _run(schema_and_crud.list_recipes(conn=conn)):
        base = _unpack_recipe_row(raw)
        rid = base["id"]
        if rid in wanted:
            out[rid] = [
                (float(ing["quantity"] or 0), ing["unit"] or "", ing["item"])
                for ing in base["ingredients"]
            ]
    return out


# Fetches one merged recipe record by id
def get_recipe(conn, recipe_id: int) -> dict | None:
    raw = _run(schema_and_crud.get_recipe_by_id(recipe_id, conn=conn))
    if raw is None:
        return None
    base = _unpack_recipe_row(raw)
    meta = _meta_map(conn).get(base["id"])
    return _merge_recipe(base, meta)


# Fetches one merged recipe record by source URL
def get_recipe_by_url(conn, url: str) -> dict | None:
    raw = _run(schema_and_crud.get_recipe_by_url(url, conn=conn))
    if raw is None:
        return None
    base = _unpack_recipe_row(raw)
    meta = _meta_map(conn).get(base["id"])
    return _merge_recipe(base, meta)


# Deletes a recipe by id
def delete_recipe(conn, recipe_id: int) -> None:
    _run(schema_and_crud.delete_recipe(recipe_id, conn=conn))


# Inserts or updates a recipe and its UI metadata
def save_recipe(conn, d: dict) -> int:
    folder_name = (d.get("folder") or "").strip()
    folder_id = None
    if folder_name and folder_name.casefold() != ALL_FOLDERS.casefold():
        row = conn.execute("SELECT id FROM folders WHERE name = ? COLLATE NOCASE",
                           (folder_name,)).fetchone()
        if row is None:
            folder_id = int(conn.execute("INSERT INTO folders(name) VALUES (?)",
                                         (folder_name,)).lastrowid)
        else:
            folder_id = int(row["id"])

    title = d.get("title") or d.get("name") or ""
    url = (d.get("source_url") if "source_url" in d else d.get("url", "")) or ""
    url = url.strip()
    prep_time = float(d.get("prep_minutes", d.get("prep_time", 0)) or 0)
    cook_time = float(d.get("cook_minutes", d.get("cook_time", 0)) or 0)
    instructions_json = _serialize_instructions(
        d.get("steps") if "steps" in d else d.get("instructions", []))
    ingredients_json = _serialize_ingredients(d.get("ingredients", []))

    rid = d.get("id")
    # Update the matching row if this URL already exists
    if not rid and url:
        existing_by_url = _run(schema_and_crud.get_recipe_by_url(url, conn=conn))
        if existing_by_url is not None:
            rid = _unpack_recipe_row(existing_by_url)["id"]

    if rid:
        rid = int(rid)
        existing_raw = _run(schema_and_crud.get_recipe_by_id(rid, conn=conn))
        existing_base = _unpack_recipe_row(existing_raw) if existing_raw is not None else None
        existing_meta = _meta_map(conn).get(rid, {})

        if url:
            clash = _run(schema_and_crud.get_recipe_by_url(url, conn=conn))
            if clash is not None and _unpack_recipe_row(clash)["id"] != rid:
                raise ValueError("Another recipe already uses that source URL.")

        description = d.get("description")
        if description is None:
            description = d.get("notes")
        if description is None:
            description = existing_base["description"] if existing_base is not None else ""

        if "nutrition" in d and d["nutrition"] is not None:
            nutrition_json = _serialize_nutrition(d["nutrition"])
        elif "nutrition_info" in d and d["nutrition_info"] is not None:
            nutrition_json = _serialize_nutrition(d["nutrition_info"])
        else:
            existing_nut = existing_base["nutrition"] if existing_base is not None else {}
            nutrition_json = _serialize_nutrition(existing_nut)

        category = d.get("category")
        if category is None:
            category = existing_meta.get("category", "")
        favorite = d.get("favorite")
        if favorite is None:
            favorite = existing_meta.get("favorite", 0)
        rating = d.get("rating")
        if rating is None:
            rating = existing_meta.get("rating", 0)

        _run(schema_and_crud.update_recipe(
            rid,
            title,
            description,
            prep_time,
            cook_time,
            instructions_json,
            ingredients_json,
            url,
            nutrition_json,
            conn=conn,
        ))
        _ensure_meta(
            conn,
            rid,
            category=category,
            tags=d.get("tags", existing_meta.get("tags", "")),
            base_servings=int(d.get("base_servings", existing_meta.get("base_servings", 4))),
            favorite=int(bool(favorite)),
            rating=int(rating),
            folder_id=folder_id,
        )
    else:
        description = d.get("description")
        if description is None:
            description = d.get("notes") or ""
        nut = d.get("nutrition") if "nutrition" in d else d.get("nutrition_info")
        nutrition_json = _serialize_nutrition(nut or {})

        rid = int(_run(schema_and_crud.insert_recipe(
            title,
            description,
            prep_time,
            cook_time,
            instructions_json,
            ingredients_json,
            url,
            nutrition_json,
            conn=conn,
        )))
        _ensure_meta(
            conn,
            rid,
            category=d.get("category", ""),
            tags=d.get("tags", ""),
            base_servings=int(d.get("base_servings", 4)),
            favorite=int(bool(d.get("favorite"))),
            rating=int(d.get("rating", 0)),
            folder_id=folder_id,
        )

    conn.commit()
    return rid


# Updates the star rating for a recipe
def set_rating(conn, recipe_id: int, stars: int) -> None:
    conn.execute(
        """INSERT INTO recipe_meta(recipe_id, rating) VALUES (?, ?)
           ON CONFLICT(recipe_id) DO UPDATE SET rating = excluded.rating""",
        (int(recipe_id), int(stars)),
    )
    conn.commit()


# Toggles the favorite flag for a recipe
def set_favorite(conn, recipe_id: int, favorite: bool) -> None:
    conn.execute(
        """INSERT INTO recipe_meta(recipe_id, favorite) VALUES (?, ?)
           ON CONFLICT(recipe_id) DO UPDATE SET favorite = excluded.favorite""",
        (int(recipe_id), int(bool(favorite))),
    )
    conn.commit()


# Computes great circle distance in kilometres between two points
def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


# Returns the total number of saved grocery stores
def store_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0]


# Returns stores sorted by distance from a coordinate
def nearest_stores(conn, lat: float, lng: float,
                   limit: int = 20, offset: int = 0) -> list[dict]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM stores")]
    for r in rows:
        r["distance_km"] = distance_km(lat, lng, r["lat"], r["lng"])
    rows.sort(key=lambda r: (r["distance_km"], r["name"].casefold()))
    return rows[offset:offset + limit]


# Serializes a recipe nutrition mapping to JSON
def nutrition_json(data: dict) -> str:
    return json.dumps(data.get("nutrition", {}))
