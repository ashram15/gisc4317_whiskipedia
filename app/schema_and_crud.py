import asyncio
import json
import sqlite3
from pathlib import Path

# Default SQLite database path at the project root
DB_FILENAME = str(Path(__file__).resolve().parents[1] / "recipes.db")


# Returns an active SQLite connection and whether the caller owns closing it
def _connect(conn=None):
    if conn is not None:
        return conn, False
    return sqlite3.connect(DB_FILENAME), True


# Trims optional URL strings so empty values store as NULL
def _normalize_url(url):
    if url is None:
        return None
    text = str(url).strip()
    return text or None


# Validates JSON strings or serializes Python structures for storage
def _normalize_json(value, field_name):
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{field_name} must be valid JSON") from exc
        return text
    return json.dumps(value)


# Fetches a single recipe row matching a source URL
async def get_recipe_by_url(url, *, conn=None):
    norm_url = _normalize_url(url)
    if norm_url is None:
        return None
    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM recipes WHERE url = ?", (norm_url,))
        return cursor.fetchone()
    finally:
        if owned:
            db.close()


# Fetches a single recipe row by primary key id
async def get_recipe_by_id(recipe_id, *, conn=None):
    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,))
        return cursor.fetchone()
    finally:
        if owned:
            db.close()


# Deletes a recipe row by id
async def delete_recipe(recipe_id, *, conn=None):
    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        db.commit()
    finally:
        if owned:
            db.close()


# Returns every recipe row in the recipes table
async def list_recipes(*, conn=None):
    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM recipes")
        return cursor.fetchall()
    finally:
        if owned:
            db.close()


# Updates all fields of an existing recipe row
async def update_recipe(
    recipe_id,
    name,
    description,
    prep_time,
    cook_time,
    instructions,
    ingredients,
    url,
    nutrition_info,
    *,
    conn=None,
):
    instructions_json = _normalize_json(instructions, "instructions")
    ingredients_json = _normalize_json(ingredients, "ingredients")
    nutrition_json = _normalize_json(nutrition_info, "nutrition_info")
    norm_url = _normalize_url(url)

    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute(
            """
            UPDATE recipes
            SET name = ?, description = ?, prep_time = ?, cook_time = ?,
                instructions = ?, ingredients = ?, url = ?, nutrition_info = ?
            WHERE id = ?
            """,
            (
                name,
                description,
                prep_time,
                cook_time,
                instructions_json,
                ingredients_json,
                norm_url,
                nutrition_json,
                recipe_id,
            ),
        )
        db.commit()
    finally:
        if owned:
            db.close()


# Inserts a new recipe row and returns its generated id
async def insert_recipe(
    name,
    description,
    prep_time,
    cook_time,
    instructions,
    ingredients,
    url,
    nutrition_info,
    *,
    conn=None,
):
    instructions_json = _normalize_json(instructions, "instructions")
    ingredients_json = _normalize_json(ingredients, "ingredients")
    nutrition_json = _normalize_json(nutrition_info, "nutrition_info")
    norm_url = _normalize_url(url)

    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO recipes (name, description, prep_time, cook_time,
                                 instructions, ingredients, url, nutrition_info)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                description,
                prep_time,
                cook_time,
                instructions_json,
                ingredients_json,
                norm_url,
                nutrition_json,
            ),
        )
        recipe_id = cursor.lastrowid
        db.commit()
        return recipe_id
    finally:
        if owned:
            db.close()


# Creates the core recipes table if it does not exist
async def create_recipe_table(*, conn=None):
    db, owned = _connect(conn)
    try:
        cursor = db.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                prep_time FLOAT,
                cook_time FLOAT,
                instructions TEXT,
                ingredients TEXT,
                url TEXT UNIQUE,
                nutrition_info TEXT
            )
        """)
        db.commit()
    finally:
        if owned:
            db.close()
