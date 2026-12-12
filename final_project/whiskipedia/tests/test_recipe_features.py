import sqlite3
import tempfile
import unittest
from pathlib import Path

import database
from recipe_ingestion import parse_ingredient
from recipe_tools import nutrition_report


class RecipeFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_name = database.DB_NAME
        database.DB_NAME = str(Path(self.temp_dir.name) / "test.db")

    def tearDown(self):
        database.DB_NAME = self.original_db_name
        self.temp_dir.cleanup()

    def test_fractional_ingredient_quantities_are_parsed(self):
        self.assertEqual(parse_ingredient("1/2 cup flour"), ("flour", 0.5, "cup"))
        self.assertEqual(parse_ingredient("1 ½ cups flour"), ("flour", 1.5, "cup"))

    def test_legacy_nutrition_schema_is_migrated_and_estimates_are_used(self):
        with sqlite3.connect(database.DB_NAME) as connection:
            connection.execute(
                """CREATE TABLE nutrition (
                       recipe_id INTEGER PRIMARY KEY,
                       calories REAL,
                       protein_g REAL,
                       carbs_g REAL,
                       fat_g REAL
                   )"""
            )

        database.init_db()
        with database.connect() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(nutrition)")
            }
        self.assertTrue(
            {"fiber_g", "sugar_g", "cholesterol_mg", "sodium_mg"}.issubset(columns)
        )

        recipe_id = database.save_recipe(
            title="Flour recipe",
            source_url="",
            servings=1,
            raw_text="1 cup all-purpose flour",
            cleaned_text="flour",
            instructions="",
            ingredients=[parse_ingredient("1 cup all-purpose flour")],
        )
        report = nutrition_report(recipe_id)

        self.assertIsNotNone(report)
        self.assertGreater(report["values"]["calories"], 0)
        self.assertIn("calories", report["estimated"])

    def test_stored_macros_are_preserved(self):
        database.init_db()
        recipe_id = database.save_recipe(
            title="Stored nutrition",
            source_url="",
            servings=1,
            raw_text="1 cup flour",
            cleaned_text="flour",
            instructions="",
            ingredients=[parse_ingredient("1 cup all-purpose flour")],
            nutrition={
                "calories": 100,
                "protein_g": 10,
                "carbs_g": 20,
                "fat_g": 2,
            },
        )

        report = nutrition_report(recipe_id)

        self.assertEqual(report["values"]["calories"], 100)
        self.assertIn("fiber_g", report["estimated"])


if __name__ == "__main__":
    unittest.main()
