import sqlite3

DB_NAME = "whiskipedia.db"

def connect():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL
            );
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                source_url TEXT,
                servings REAL DEFAULT 1.0,
                raw_text TEXT,
                cleaned_text TEXT,
                instructions TEXT
            );
            CREATE TABLE IF NOT EXISTS ingredients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                quantity REAL,
                unit TEXT
            );
            CREATE TABLE IF NOT EXISTS nutrition (
                recipe_id INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE,
                calories REAL,
                protein_g REAL,
                carbs_g REAL,
                fat_g REAL,
                fiber_g REAL,
                sugar_g REAL,
                cholesterol_mg REAL,
                sodium_mg REAL
            );
        """)
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(nutrition)")
        }
        for column in (
            "fiber_g", "sugar_g", "cholesterol_mg", "sodium_mg",
        ):
            if column not in columns:
                conn.execute(f"ALTER TABLE nutrition ADD COLUMN {column} REAL")

def create_folder(name):
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO folders (name) VALUES (?)", (name,))
        return conn.execute("SELECT id FROM folders WHERE name = ?", (name,)).fetchone()["id"]

def save_recipe(title, source_url, servings, raw_text, cleaned_text, instructions,
                ingredients, nutrition=None, folder_id=None):
    with connect() as conn:
        rid = conn.execute(
            """INSERT INTO recipes (folder_id, title, source_url, servings, raw_text, cleaned_text, instructions)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (folder_id, title, source_url, servings, raw_text, cleaned_text, instructions),
        ).lastrowid

        conn.executemany(
            "INSERT INTO ingredients (recipe_id, name, quantity, unit) VALUES (?, ?, ?, ?)",
            [(rid, n, q, u) for n, q, u in ingredients],
        )

        if nutrition:
            conn.execute(
                """INSERT INTO nutrition (
                       recipe_id, calories, protein_g, carbs_g, fat_g,
                       fiber_g, sugar_g, cholesterol_mg, sodium_mg
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (rid, nutrition.get("calories"), nutrition.get("protein_g"),
                 nutrition.get("carbs_g"), nutrition.get("fat_g"),
                 nutrition.get("fiber_g"), nutrition.get("sugar_g"),
                 nutrition.get("cholesterol_mg"), nutrition.get("sodium_mg")),
            )
        return rid

def get_recipe(recipe_id):
    with connect() as conn:
        recipe = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        if not recipe:
            return None
        ingredients = conn.execute(
            "SELECT name, quantity, unit FROM ingredients WHERE recipe_id = ?", (recipe_id,)
        ).fetchall()
        nutrition = conn.execute(
            """SELECT calories, protein_g, carbs_g, fat_g, fiber_g, sugar_g,
                      cholesterol_mg, sodium_mg
               FROM nutrition WHERE recipe_id = ?""",
            (recipe_id,),
        ).fetchone()
        return {
            "recipe": dict(recipe),
            "ingredients": [dict(r) for r in ingredients],
            "nutrition": dict(nutrition) if nutrition else None,
        }