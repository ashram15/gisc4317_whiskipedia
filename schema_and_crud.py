import sqlite3
import asyncio


async def get_recipe(recipe_id):
    conn = sqlite3.connect("recipes.db")
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,))
    recipe = cursor.fetchone()

    conn.close()
    return recipe


# end get_recipe


async def list_recipes():
    conn = sqlite3.connect("recipes.db")
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM recipes")
    recipes = cursor.fetchall()

    conn.close()
    return recipes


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
    conn = sqlite3.connect("recipes.db")
    cursor = conn.cursor()

    cursor.execute(
        """
        UPDATE recipes
        SET name = ?, description = ?, prep_time = ?, cook_time = ?, instructions = json_valid(?), ingredients = json_valid(?), url = ?, json_valid(nutrition_info) = ?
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

    conn = sqlite3.connect("recipes.db")
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT INTO recipes (name, description, prep_time, cook_time, instructions, ingredients, url, nutrition_info)
        VALUES (?, ?, ?, ?, json_valid(?), json_valid(?), ?, json_valid(?))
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

    conn.commit()
    conn.close()


# end insert_recipe


async def create_recipe_table():
    conn = sqlite3.connect("recipes.db")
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
            url TEXT,
            nutrition_info TEXT
        )
    """)

    conn.commit()
    conn.close()


# end create_recipe_table
