import os
import sys
import webbrowser
from PySide6.QtCore import Slot
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QTextEdit, QListWidget, QLabel,
    QInputDialog, QMessageBox, QDialog, QFormLayout, QDialogButtonBox,
    QPlainTextEdit, QDoubleSpinBox,
)

from database import init_db, create_folder, save_recipe, get_recipe
from recipe_ingestion import normalize_search_text, parse_ingredient, run_ingestion
from recipe_tools import (
    search_recipes, scale_recipe, convert_ingredient_units, detect_unit_system,
    format_nutrition, nutrition_report,
)
from grocery_map import load_stores, find_nearby_stores, create_grocery_map

APP_STYLE = """
QMainWindow, QWidget {
    background-color: #242424;
    color: #f3f0ed;
    font-family: Arial, sans-serif;
    font-size: 14px;
}
QLineEdit, QTextEdit, QPlainTextEdit, QListWidget {
    background-color: #383838;
    color: #f3f0ed;
    border: 1px solid #555555;
    border-radius: 6px;
    padding: 8px;
    selection-background-color: #e8793f;
}
QPushButton {
    background-color: #e8793f;
    color: #242424;
    border: none;
    border-radius: 6px;
    padding: 9px 12px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #f18b50;
}
QPushButton:disabled {
    background-color: #555555;
    color: #aaaaaa;
}
QListWidget::item {
    padding: 7px;
}
QListWidget::item:selected {
    background-color: #e8793f;
    color: #242424;
}
"""


class RecipeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add a Recipe")
        self.setMinimumSize(500, 500)

        layout = QFormLayout(self)
        self.title_input = QLineEdit(self)
        self.url_input = QLineEdit(self)
        self.servings_input = QDoubleSpinBox(self)
        self.servings_input.setRange(0.5, 100.0)
        self.servings_input.setDecimals(1)
        self.servings_input.setValue(4.0)
        self.ingredients_input = QPlainTextEdit(self)
        self.ingredients_input.setPlaceholderText(
            "One ingredient per line, for example:\n"
            "1 ½ cups flour\n1 tsp salt"
        )
        self.instructions_input = QPlainTextEdit(self)

        layout.addRow("Title", self.title_input)
        layout.addRow("Source URL (optional)", self.url_input)
        layout.addRow("Servings", self.servings_input)
        layout.addRow("Ingredients", self.ingredients_input)
        layout.addRow("Instructions", self.instructions_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _accept(self):
        if not self.title_input.text().strip():
            QMessageBox.warning(self, "Missing title", "Enter a recipe title.")
            return
        self.accept()

    def values(self) -> dict:
        ingredient_lines = [
            line.strip()
            for line in self.ingredients_input.toPlainText().splitlines()
            if line.strip()
        ]
        return {
            "title": self.title_input.text().strip(),
            "source_url": self.url_input.text().strip(),
            "servings": self.servings_input.value(),
            "ingredient_lines": ingredient_lines,
            "ingredients": [parse_ingredient(line) for line in ingredient_lines],
            "instructions": self.instructions_input.toPlainText().strip(),
        }


class WhiskipediaApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Whiskipedia")
        self.resize(960, 620)
        self.current_recipe_id = None
        self.scaled_ingredients = None
        self.unit_system = None
        self.detected_unit_system = None

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        title_layout = QHBoxLayout()
        title_layout.setSpacing(0)
        first_title_part = QLabel("WHISK")
        first_title_part.setStyleSheet("color: #f3f0ed; font-size: 30px; font-weight: bold;")
        second_title_part = QLabel("IPEDIA")
        second_title_part.setStyleSheet("color: #e8793f; font-size: 30px; font-weight: bold;")
        title_layout.addWidget(first_title_part)
        title_layout.addWidget(second_title_part)
        title_layout.addStretch()

        brand_title = QWidget()
        brand_title.setLayout(title_layout)
        main_layout.addWidget(brand_title)

        tagline = QLabel("SAVE  ·  ORGANIZE  ·  SEARCH  ·  SCALE  ·  COOK")
        tagline.setObjectName("tagline")
        tagline.setStyleSheet("color: #c9c4bf; font-size: 12px; font-weight: bold;")
        main_layout.addWidget(tagline)

        content_layout = QHBoxLayout()

        # Left Panel: Search & Saved Recipes List
        left_panel = QVBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search recipes (keyword or regex)...")
        self.search_btn = QPushButton("Search")
        self.add_recipe_btn = QPushButton("Add Recipe")
        self.recipe_list = QListWidget()

        left_panel.addWidget(QLabel("Saved Recipes"))
        left_panel.addWidget(self.search_input)
        left_panel.addWidget(self.search_btn)
        left_panel.addWidget(self.add_recipe_btn)
        left_panel.addWidget(self.recipe_list)

        # Right Panel: Action Buttons & Recipe Viewer
        right_panel = QVBoxLayout()
        btn_row = QHBoxLayout()
        self.import_btn = QPushButton("Import URL")
        self.scale_btn = QPushButton("Scale Servings")
        self.units_btn = QPushButton("Convert to Imperial")
        self.nutrition_btn = QPushButton("Nutrition")
        self.map_btn = QPushButton("Grocery Map")
        self.units_btn.setEnabled(False)

        for btn in (
            self.import_btn, self.scale_btn, self.units_btn,
            self.nutrition_btn, self.map_btn,
        ):
            btn_row.addWidget(btn)

        self.viewer = QTextEdit()
        self.viewer.setReadOnly(True)

        right_panel.addLayout(btn_row)
        right_panel.addWidget(self.viewer)

        content_layout.addLayout(left_panel, 1)
        content_layout.addLayout(right_panel, 2)
        main_layout.addLayout(content_layout)

        # --- CONNECT SIGNALS & SLOTS ---
        self.search_btn.clicked.connect(self.on_search)
        self.add_recipe_btn.clicked.connect(self.on_add_recipe)
        self.recipe_list.currentRowChanged.connect(self.on_select_recipe)
        self.import_btn.clicked.connect(self.on_import_url)
        self.scale_btn.clicked.connect(self.on_scale)
        self.units_btn.clicked.connect(self.on_toggle_units)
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
            self.current_recipe_id = None
            self.scaled_ingredients = None
            self.unit_system = None
            self.detected_unit_system = None
            self.units_btn.setEnabled(False)
            return
        self.current_recipe_id = self.recipes_cache[row]["id"]
        data = get_recipe(self.current_recipe_id)
        if not data:
            self.current_recipe_id = None
            self.scaled_ingredients = None
            self.unit_system = None
            self.detected_unit_system = None
            self.units_btn.setEnabled(False)
            return
        self.scaled_ingredients = None
        self.unit_system = None
        self.detected_unit_system = detect_unit_system(data["ingredients"])
        self.units_btn.setEnabled(self.detected_unit_system is not None)
        self.update_units_button()
        self.display_recipe(self.current_recipe_id)

    def display_recipe(self, recipe_id):
        data = get_recipe(recipe_id)
        if not data:
            return
        r = data["recipe"]
        ings = (
            self.scaled_ingredients
            if self.scaled_ingredients is not None
            else data["ingredients"]
        )
        if self.unit_system:
            ings = convert_ingredient_units(ings, self.unit_system)
        ing_lines = "\n".join(f"- {i['quantity']} {i['unit']} {i['name']}" for i in ings)
        self.viewer.setText(
            f"TITLE: {r['title']}\n"
            f"SERVINGS: {r['servings']}\n\n"
            f"INGREDIENTS:\n{ing_lines}\n\n"
            f"INSTRUCTIONS:\n{r['instructions']}"
        )

    @Slot()
    def on_toggle_units(self):
        if not self.current_recipe_id or not self.detected_unit_system:
            return
        current_system = self.unit_system or self.detected_unit_system
        if current_system == "mixed":
            current_system = "metric"
        self.unit_system = "metric" if current_system == "imperial" else "imperial"
        self.update_units_button()
        self.display_recipe(self.current_recipe_id)

    def update_units_button(self):
        current_system = self.unit_system or self.detected_unit_system
        if current_system == "mixed":
            current_system = "metric"
        next_system = "metric" if current_system == "imperial" else "imperial"
        self.units_btn.setText(f"Convert to {next_system.title()}")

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
    def on_add_recipe(self):
        dialog = RecipeDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        recipe = dialog.values()
        raw_text = "\n".join((
            recipe["title"],
            *recipe["ingredient_lines"],
            recipe["instructions"],
        ))
        recipe_id = save_recipe(
            title=recipe["title"],
            source_url=recipe["source_url"],
            servings=recipe["servings"],
            raw_text=raw_text,
            cleaned_text=normalize_search_text(raw_text),
            instructions=recipe["instructions"],
            ingredients=recipe["ingredients"],
            folder_id=create_folder("Manual"),
        )

        self.search_input.clear()
        self.on_search()
        for row, saved_recipe in enumerate(self.recipes_cache):
            if saved_recipe["id"] == recipe_id:
                self.recipe_list.setCurrentRow(row)
                break

    @Slot()
    def on_scale(self):
        if not self.current_recipe_id:
            return
        servings, ok = QInputDialog.getDouble(self, "Scale Servings", "Target servings:", 4.0, 0.5, 100.0, 1)
        if ok:
            self.scaled_ingredients = scale_recipe(self.current_recipe_id, servings)
            self.display_recipe(self.current_recipe_id)

    @Slot()
    def on_nutrition(self):
        if not self.current_recipe_id:
            return
        report = nutrition_report(self.current_recipe_id)
        msg = format_nutrition(report) if report else "Recipe was not found."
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
    app.setStyleSheet(APP_STYLE) # sets color scheme and style 
    window = WhiskipediaApp()
    window.show()
    sys.exit(app.exec())