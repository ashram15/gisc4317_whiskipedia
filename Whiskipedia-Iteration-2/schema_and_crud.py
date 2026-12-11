import asyncio
import os
import sqlite3

DB_FILENAME = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipes.db")


async def get_recipe_by_url(url):
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM recipes WHERE url = ?", (url,))
        return cursor.fetchone()
    finally:
        conn.close()


# end get_recipe_by_url


async def get_recipe_by_id(recipe_id):
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,))
        return cursor.fetchone()
    finally:
        conn.close()


# end get_recipe_by_id


async def delete_recipe(recipe_id):
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


# end delete_recipe


async def list_recipes():
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM recipes")
        return cursor.fetchall()
    finally:
        conn.close()


# end list_recipes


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
):
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE recipes
            SET name = ?, description = ?, prep_time = ?, cook_time = ?,
                instructions = json(?), ingredients = json(?), url = ?,
                nutrition_info = json(?)
            WHERE id = ?
        """,
            (
                name,
                description,
                prep_time,
                cook_time,
                instructions,
                ingredients,
                url,
                nutrition_info,
                recipe_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


# end update_recipe


async def insert_recipe(
    name,
    description,
    prep_time,
    cook_time,
    instructions,
    ingredients,
    url,
    nutrition_info,
):
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO recipes (name, description, prep_time, cook_time, instructions, ingredients, url, nutrition_info)
            VALUES (?, ?, ?, ?, json(?), json(?), ?, json(?))
        """,
            (
                name,
                description,
                prep_time,
                cook_time,
                instructions,
                ingredients,
                url,
                nutrition_info,
            ),
        )
        recipe_id = cursor.lastrowid
        conn.commit()
        return recipe_id
    finally:
        conn.close()


# end insert_recipe


async def create_recipe_table():
    conn = sqlite3.connect(DB_FILENAME)
    try:
        cursor = conn.cursor()
        print("Database connected/created successfully!")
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
        conn.commit()
    finally:
        conn.close()


# end create_recipe_table
