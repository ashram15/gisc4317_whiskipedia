import asyncio
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import schema_and_crud
from schema_parser import split_ingredient

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(HERE, "recipes.db")
LEGACY_DB_PATH = os.path.join(HERE, "whiskipedia.db")

NUTRIENT_KEYS = (
    "calories",
    "protein_g",
    "carbs_g",
    "fat_g",
    "fiber_g",
    "sugar_g",
    "cholesterol_mg",
    "sodium_mg",
)

RECIPE_COLUMNS = (
    "id",
    "name",
    "description",
    "prep_time",
    "cook_time",
    "instructions",
    "ingredients",
    "url",
    "nutrition_info",
)


def _run(coro):
    """Run one of schema_and_crud's async CRUD functions from synchronous code."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _normalize_url(url) -> str | None:
    text = (url or "").strip()
    return text or None


def _to_float_or_none(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _serialize_instructions(instructions) -> str:
    if instructions is None:
        steps = []
    elif isinstance(instructions, list):
        steps = [str(s).strip() for s in instructions if str(s).strip()]
    else:
        steps = [line.strip() for line in str(instructions).splitlines() if line.strip()]
    return json.dumps(steps)


def _deserialize_instructions(raw) -> tuple[str, list[str]]:
    if not raw:
        return "", []
    if isinstance(raw, list):
        steps = [str(s).strip() for s in raw if str(s).strip()]
        return "\n".join(steps), steps
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        text = str(raw).strip()
        steps = [line.strip() for line in text.splitlines() if line.strip()]
        return text, steps

    if isinstance(parsed, list):
        steps = [str(s).strip() for s in parsed if str(s).strip()]
        return "\n".join(steps), steps
    if isinstance(parsed, str):
        text = parsed.strip()
        steps = [line.strip() for line in text.splitlines() if line.strip()]
        return text, steps
    text = str(parsed)
    return text, [text] if text else []


def _serialize_ingredients(ingredients) -> str:
    normalized = []
    for ing in ingredients or []:
        if isinstance(ing, dict):
            name = str(ing.get("name") or ing.get("item") or "").strip()
            qty = _to_float_or_none(ing.get("quantity", ing.get("qty")))
            unit = str(ing.get("unit") or "").strip()
        elif isinstance(ing, (list, tuple)) and len(ing) == 3:
            name = str(ing[0] or "").strip()
            qty = _to_float_or_none(ing[1])
            unit = str(ing[2] or "").strip()
        elif isinstance(ing, str):
            qty, unit, name = split_ingredient(ing)
            name = (name or ing).strip()
        else:
            continue
        if name:
            normalized.append({"name": name, "quantity": qty, "unit": unit})
    return json.dumps(normalized)


def _deserialize_ingredients(raw) -> list[dict]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []

    out = []
    for item in parsed:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("item") or "").strip()
            qty = _to_float_or_none(item.get("quantity", item.get("qty")))
            unit = str(item.get("unit") or "").strip()
        elif isinstance(item, (list, tuple)) and len(item) == 3:
            name = str(item[0] or "").strip()
            qty = _to_float_or_none(item[1])
            unit = str(item[2] or "").strip()
        elif isinstance(item, str):
            qty, unit, name = split_ingredient(item)
            name = (name or item).strip()
        else:
            continue
        if name:
            out.append({"name": name, "quantity": qty, "unit": unit})
    return out


def _serialize_nutrition(nutrition, servings: float = 1.0) -> str:
    payload = {}
    if isinstance(nutrition, dict):
        for key in NUTRIENT_KEYS:
            val = _to_float_or_none(nutrition.get(key))
            if val is not None:
                payload[key] = val
    serv = _to_float_or_none(servings)
    payload["servings"] = serv if serv and serv > 0 else 1.0
    return json.dumps(payload)


def _deserialize_nutrition(raw) -> tuple[dict | None, float]:
    servings = 1.0
    if not raw:
        return None, servings
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, json.JSONDecodeError):
        return None, servings
    if not isinstance(parsed, dict):
        return None, servings

    serv = _to_float_or_none(parsed.get("servings"))
    if serv and serv > 0:
        servings = serv

    nutrients = {}
    for key in NUTRIENT_KEYS:
        val = _to_float_or_none(parsed.get(key))
        if val is not None:
            nutrients[key] = val
    return (nutrients if nutrients else None), servings


def _decode_row(row) -> dict | None:
    if not row:
        return None
    record = dict(zip(RECIPE_COLUMNS, row))
    instructions_text, instructions_list = _deserialize_instructions(record["instructions"])
    ingredients = _deserialize_ingredients(record["ingredients"])
    nutrition, servings = _deserialize_nutrition(record["nutrition_info"])
    name = record["name"] or ""
    url = record["url"] or ""

    return {
        "recipe": {
            "id": record["id"],
            "name": name,
            "title": name,
            "description": record["description"] or "",
            "prep_time": _to_float_or_none(record["prep_time"]),
            "cook_time": _to_float_or_none(record["cook_time"]),
            "instructions": instructions_text,
            "instructions_list": instructions_list,
            "url": url,
            "source_url": url,
            "servings": servings,
        },
        "ingredients": ingredients,
        "nutrition": nutrition,
    }


def _migrate_legacy_db() -> int:
    """One-time migration from legacy whiskipedia.db into schema_and_crud's recipes.db."""
    if not os.path.exists(LEGACY_DB_PATH):
        return 0
    if os.path.abspath(schema_and_crud.DB_FILENAME) != os.path.abspath(DEFAULT_DB_PATH):
        return 0
    if _run(schema_and_crud.list_recipes()):
        return 0

    conn = sqlite3.connect(LEGACY_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "recipes" not in tables:
            return 0
        legacy_recipes = conn.execute("SELECT * FROM recipes ORDER BY id").fetchall()
        migrated = 0
        for rec in legacy_recipes:
            rid = rec["id"]
            ings = []
            if "ingredients" in tables:
                ings = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT name, quantity, unit FROM ingredients WHERE recipe_id = ? ORDER BY id",
                        (rid,),
                    ).fetchall()
                ]
            nut = None
            if "nutrition" in tables:
                nut_row = conn.execute(
                    "SELECT * FROM nutrition WHERE recipe_id = ?", (rid,)
                ).fetchone()
                if nut_row:
                    nut = {k: nut_row[k] for k in NUTRIENT_KEYS if k in nut_row.keys()}

            url = _normalize_url(rec["source_url"] if "source_url" in rec.keys() else None)
            if url and _run(schema_and_crud.get_recipe_by_url(url)):
                url = None

            save_recipe(
                name=rec["title"],
                description="",
                prep_time=None,
                cook_time=None,
                instructions=rec["instructions"] or "",
                ingredients=ings,
                url=url,
                nutrition=nut,
                servings=rec["servings"] if "servings" in rec.keys() else 1.0,
            )
            migrated += 1
        return migrated
    finally:
        conn.close()


def init_db(migrate_legacy: bool = True):
    _run(schema_and_crud.create_recipe_table())
    if migrate_legacy:
        _migrate_legacy_db()


def save_recipe(
    name,
    description="",
    prep_time=None,
    cook_time=None,
    instructions="",
    ingredients=(),
    url=None,
    nutrition=None,
    servings=1.0,
    recipe_id=None,
):
    """Insert a new recipe or, with ``recipe_id``, update an existing one."""
    norm_url = _normalize_url(url)
    desc = (description or "").strip()
    prep = _to_float_or_none(prep_time)
    cook = _to_float_or_none(cook_time)
    instructions_json = _serialize_instructions(instructions)
    ingredients_json = _serialize_ingredients(ingredients)
    nutrition_json = _serialize_nutrition(nutrition, servings=servings)

    if recipe_id is None:
        return _run(
            schema_and_crud.insert_recipe(
                name,
                desc,
                prep,
                cook,
                instructions_json,
                ingredients_json,
                norm_url,
                nutrition_json,
            )
        )

    _run(
        schema_and_crud.update_recipe(
            recipe_id,
            name,
            desc,
            prep,
            cook,
            instructions_json,
            ingredients_json,
            norm_url,
            nutrition_json,
        )
    )
    return recipe_id


def delete_recipe(recipe_id):
    return _run(schema_and_crud.delete_recipe(recipe_id))


def get_recipe(recipe_id):
    return _decode_row(_run(schema_and_crud.get_recipe_by_id(recipe_id)))


def get_recipe_by_url(url):
    norm_url = _normalize_url(url)
    if not norm_url:
        return None
    return _decode_row(_run(schema_and_crud.get_recipe_by_url(norm_url)))


def list_recipes():
    return [_decode_row(row) for row in _run(schema_and_crud.list_recipes())]
