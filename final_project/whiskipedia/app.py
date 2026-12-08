import os
import sys
import webbrowser
from PySide6.QtCore import Slot
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QTextEdit, QListWidget, QLabel,
    QInputDialog, QMessageBox
)

from database import init_db, create_folder, save_recipe, get_recipe
from recipe_ingestion import run_ingestion
from recipe_tools import search_recipes, scale_recipe, get_nutrition
from grocery_map import load_stores, find_nearby_stores, create_grocery_map


class WhiskipediaApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Whiskipedia")
        self.resize(800, 500)
        self.current_recipe_id = None

        # --- MAIN LAYOUT ---
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)

        # Left Panel: Search & Saved Recipes List
        left_panel = QVBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search recipes (keyword or regex)...")
        self.search_btn = QPushButton("Search")
        self.recipe_list = QListWidget()

        left_panel.addWidget(QLabel("Saved Recipes"))
        left_panel.addWidget(self.search_input)
        left_panel.addWidget(self.search_btn)
        left_panel.addWidget(self.recipe_list)

        # Right Panel: Action Buttons & Recipe Viewer
        right_panel = QVBoxLayout()
        btn_row = QHBoxLayout()
        self.import_btn = QPushButton("Import URL")
        self.scale_btn = QPushButton("Scale Servings")
        self.nutrition_btn = QPushButton("Nutrition")
        self.map_btn = QPushButton("Grocery Map")

        for btn in (self.import_btn, self.scale_btn, self.nutrition_btn, self.map_btn):
            btn_row.addWidget(btn)

        self.viewer = QTextEdit()
        self.viewer.setReadOnly(True)

        right_panel.addLayout(btn_row)
        right_panel.addWidget(self.viewer)

        main_layout.addLayout(left_panel, 1)
        main_layout.addLayout(right_panel, 2)

        # --- CONNECT SIGNALS & SLOTS ---
        self.search_btn.clicked.connect(self.on_search)
        self.recipe_list.currentRowChanged.connect(self.on_select_recipe)
        self.import_btn.clicked.connect(self.on_import_url)
        self.scale_btn.clicked.connect(self.on_scale)
        self.nutrition_btn.clicked.connect(self.on_nutrition)
        self.map_btn.clicked.connect(self.on_open_map)

        # Load initial recipes
        self.recipes_cache = []
        self.on_search()

    @Slot()
    def on_search(self):
        pattern = self.search_input.text().strip() or ".*"
        self.recipes_cache = search_recipes(pattern)
        self.recipe_list.clear()
        for r in self.recipes_cache:
            self.recipe_list.addItem(r["title"])

    @Slot(int)
    def on_select_recipe(self, row):
        if row < 0 or row >= len(self.recipes_cache):
            return
        self.current_recipe_id = self.recipes_cache[row]["id"]
        self.display_recipe(self.current_recipe_id)

    def display_recipe(self, recipe_id, scaled_ingredients=None):
        data = get_recipe(recipe_id)
        if not data:
            return
        r = data["recipe"]
        ings = scaled_ingredients if scaled_ingredients is not None else data["ingredients"]
        ing_lines = "\n".join(f"- {i['quantity']} {i['unit']} {i['name']}" for i in ings)
        self.viewer.setText(
            f"TITLE: {r['title']}\n"
            f"SERVINGS: {r['servings']}\n\n"
            f"INGREDIENTS:\n{ing_lines}\n\n"
            f"INSTRUCTIONS:\n{r['instructions']}"
        )

    @Slot()
    def on_import_url(self):
        url, ok = QInputDialog.getText(self, "Import Recipe", "Enter recipe URL:")
        if not ok or not url.strip():
            return

        draft = run_ingestion(url.strip(), is_url=True)

        # Stage 4: User Verification before saving
        confirm = QMessageBox.question(
            self,
            "Verify Recipe",
            f"Save '{draft['title']}' ({len(draft['ingredients'])} ingredients)?",
        )
        if confirm == QMessageBox.StandardButton.Yes:
            folder_id = create_folder("Imported")
            save_recipe(
                title=draft["title"],
                source_url=draft["source_url"],
                servings=draft["servings"],
                raw_text=draft["raw_text"],
                cleaned_text=draft["cleaned_text"],
                instructions=draft["instructions"],
                ingredients=draft["ingredients"],
                nutrition=draft["nutrition"],
                folder_id=folder_id,
            )
            self.on_search()

    @Slot()
    def on_scale(self):
        if not self.current_recipe_id:
            return
        servings, ok = QInputDialog.getDouble(self, "Scale Servings", "Target servings:", 4.0, 0.5, 100.0, 1)
        if ok:
            scaled = scale_recipe(self.current_recipe_id, servings)
            self.display_recipe(self.current_recipe_id, scaled_ingredients=scaled)

    @Slot()
    def on_nutrition(self):
        if not self.current_recipe_id:
            return
        nut = get_nutrition(self.current_recipe_id)
        msg = (
            f"Calories: {nut['calories']}\nProtein: {nut['protein_g']}g\n"
            f"Carbs: {nut['carbs_g']}g\nFat: {nut['fat_g']}g"
            if nut else "No nutrition data stored for this recipe."
        )
        QMessageBox.information(self, "Nutrition Facts", msg)

    @Slot()
    def on_open_map(self):
        stores = load_stores()
        nearby = find_nearby_stores(-96.8, 32.8, 5000, stores)
        map_path = create_grocery_map(-96.8, 32.8, 5000, nearby)
        webbrowser.open(f"file://{os.path.abspath(map_path)}")


if __name__ == "__main__":
    init_db()
    app = QApplication(sys.argv)
    window = WhiskipediaApp()
    window.show()
    sys.exit(app.exec())