import sys
import threading

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QTextEdit, QListWidget, QLabel,
    QInputDialog, QMessageBox, QDialog, QFormLayout, QDialogButtonBox,
    QPlainTextEdit, QDoubleSpinBox, QMenu, QFileDialog,
)

from database import (create_folder, delete_recipe, get_recipe, init_db,
                      save_recipe)
from grocery_map import find_nearby_stores, load_stores
from location import DEFAULT_ZIP, zip_location
from map_view import StoreRasterMap
from recipe_ingestion import (import_pasted_text, import_saved_page,
                              parse_ingredient, preprocess_nlp, run_ingestion)
from recipe_tools import (convert_ingredient_units, detect_unit_system, fmt_qty,
                          format_nutrition, nutrition_report, scale_recipe,
                          search_recipes)

RADIUS_M = 5000
RADIUS_STEP_M = 5000
MAX_RADIUS_M = 20000
MIN_STORES = 5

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


class MapDialog(QDialog):
    """Popup with an interactive OpenStreetMap of the nearby stores."""

    def __init__(self, parent, zip_code, lat, lng, stores, radius_m):
        super().__init__(parent)
        self.setWindowTitle(f"Grocery map — ZIP {zip_code}")
        self.resize(1000, 720)

        
        layout = QVBoxLayout(self)
        caption = QLabel(
            f"{len(stores)} stores within {radius_m / 1000:g} km of ZIP "
            f"{zip_code} — click a pin for its address.")
        layout.addWidget(caption)

        self.map = StoreRasterMap(self)
        self.map.setHome(lat, lng, f"ZIP {zip_code}")
        self.map.setStores(stores)
        layout.addWidget(self.map, 1)

        footer = QHBoxLayout()
        footer.addWidget(QLabel("Drag to pan · scroll to zoom · double-click to zoom in"))
        footer.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)


class _ImportBridge(QObject):
    """Carries an import result from the worker thread back to the GUI."""
    done = Signal(object, str)          # (draft or None, error message)


def _line_for(ingredient: dict) -> str:
    quantity = ingredient.get("quantity")
    return " ".join(part for part in (
        fmt_qty(quantity) if quantity else "",
        ingredient.get("unit") or "",
        ingredient.get("name") or "") if part)


class RecipeDialog(QDialog):
    """Manual add/edit form; also used to verify an imported draft."""

    def __init__(self, parent=None, window_title="New recipe", draft=None):
        super().__init__(parent)
        self.setWindowTitle(window_title)
        self.setMinimumSize(580, 600)

        layout = QFormLayout(self)
        self.title_edit = QLineEdit(self)
        self.url_edit = QLineEdit(self)
        self.servings_spin = QDoubleSpinBox(self)
        self.servings_spin.setRange(0.5, 100.0)
        self.servings_spin.setDecimals(1)
        self.servings_spin.setValue(4.0)
        self.ingredients_edit = QPlainTextEdit(self)
        self.ingredients_edit.setPlaceholderText(
            "One ingredient per line, e.g.\n2 cups flour\n1 tsp salt")
        self.instructions_edit = QPlainTextEdit(self)

        layout.addRow("Title", self.title_edit)
        layout.addRow("Source URL", self.url_edit)
        layout.addRow("Servings", self.servings_spin)
        layout.addRow("Ingredients", self.ingredients_edit)
        layout.addRow("Instructions", self.instructions_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        if draft:
            self.title_edit.setText(draft.get("title", ""))
            self.url_edit.setText(draft.get("source_url") or "")
            self.servings_spin.setValue(float(draft.get("servings") or 4))
            self.ingredients_edit.setPlainText("\n".join(
                self._draft_lines(draft.get("ingredients") or [])))
            self.instructions_edit.setPlainText(draft.get("instructions") or "")

    @staticmethod
    def _draft_lines(ingredients) -> list[str]:
        lines = []
        for ing in ingredients:
            if isinstance(ing, dict):
                lines.append(_line_for(ing))
            else:                       # (name, quantity, unit)
                name, quantity, unit = ing
                lines.append(" ".join(part for part in (
                    fmt_qty(quantity) if quantity else "", unit or "", name or "")
                    if part))
        return lines

    def _accept(self):
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "Missing title", "Give the recipe a title.")
            return
        self.accept()

    def values(self) -> dict:
        ingredients = []
        for line in self.ingredients_edit.toPlainText().splitlines():
            line = line.strip()
            if line:
                ingredients.append(parse_ingredient(line))
        return {
            "title": self.title_edit.text().strip(),
            "source_url": self.url_edit.text().strip(),
            "servings": self.servings_spin.value(),
            "ingredients": ingredients,
            "instructions": self.instructions_edit.toPlainText().strip(),
        }


class WhiskipediaApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Whiskipedia")
        self.resize(900, 560)
        self.current_recipe_id = None
        self.recipes_cache = []
        self.scaled_ingredients = None
        self.scaled_servings = None
        self.detected_unit_system = None
        self.unit_system = None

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

        # --- LEFT PANEL: SEARCH & SAVED RECIPES ---
        left_panel = QVBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search recipes (keyword or regex)...")
        self.search_btn = QPushButton("Search")
        self.recipe_list = QListWidget()

        left_panel.addWidget(QLabel("Saved Recipes"))
        left_panel.addWidget(self.search_input)
        left_panel.addWidget(self.search_btn)
        left_panel.addWidget(self.recipe_list, 1)

        card_buttons = QHBoxLayout()
        self.new_btn = QPushButton("New")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Delete")
        for button in (self.new_btn, self.edit_btn, self.delete_btn):
            card_buttons.addWidget(button)
        left_panel.addLayout(card_buttons)

        # --- RIGHT PANEL: ACTIONS & VIEWER ---
        right_panel = QVBoxLayout()
        btn_row = QHBoxLayout()
        self.import_btn = QPushButton("Import")
        import_menu = QMenu(self.import_btn)
        import_menu.addAction("From URL…", self.on_import_url)
        import_menu.addAction("From saved web page…", self.on_import_file)
        import_menu.addAction("Paste recipe text…", self.on_import_text)
        self.import_btn.setMenu(import_menu)
        self._import_bridge = _ImportBridge(self)
        self._import_bridge.done.connect(self._on_import_done)
        self.scale_btn = QPushButton("Scale Servings")
        self.units_btn = QPushButton("Convert to Imperial")
        self.units_btn.setEnabled(False)
        self.nutrition_btn = QPushButton("Nutrition")
        self.map_btn = QPushButton("Grocery Map")
        for button in (self.import_btn, self.scale_btn, self.units_btn,
                       self.nutrition_btn, self.map_btn):
            btn_row.addWidget(button)

        self.viewer = QTextEdit()
        self.viewer.setReadOnly(True)

        right_panel.addLayout(btn_row)
        right_panel.addWidget(self.viewer, 1)

        content_layout = QHBoxLayout()
        content_layout.addLayout(left_panel, 1)
        content_layout.addLayout(right_panel, 2)
        main_layout.addLayout(content_layout, 1)

        # --- SIGNALS ---
        self.search_btn.clicked.connect(self.on_search)
        self.search_input.returnPressed.connect(self.on_search)
        self.recipe_list.currentRowChanged.connect(self.on_select_recipe)
        self.new_btn.clicked.connect(self.on_new_recipe)
        self.edit_btn.clicked.connect(self.on_edit_recipe)
        self.delete_btn.clicked.connect(self.on_delete_recipe)
        self.scale_btn.clicked.connect(self.on_scale)
        self.units_btn.clicked.connect(self.on_toggle_units)
        self.nutrition_btn.clicked.connect(self.on_nutrition)
        self.map_btn.clicked.connect(self.on_open_map)

        self.refresh_recipes()

    # --- list handling ---------------------------------------------------
    def refresh_recipes(self, select_id=None):
        pattern = self.search_input.text().strip() or ".*"
        self.recipes_cache = search_recipes(pattern)

        self.recipe_list.blockSignals(True)
        self.recipe_list.clear()
        for row in self.recipes_cache:
            self.recipe_list.addItem(row["title"])
        self.recipe_list.blockSignals(False)

        has_rows = bool(self.recipes_cache)
        self.edit_btn.setEnabled(has_rows)
        self.delete_btn.setEnabled(has_rows)
        self.scale_btn.setEnabled(has_rows)
        self.nutrition_btn.setEnabled(has_rows)

        if select_id is not None:
            for index, row in enumerate(self.recipes_cache):
                if row["id"] == select_id:
                    self.recipe_list.setCurrentRow(index)
                    return
        if has_rows:
            self.recipe_list.setCurrentRow(0)
        else:
            self.current_recipe_id = None
            self.scaled_ingredients = None
            self.scaled_servings = None
            self.detected_unit_system = None
            self.unit_system = None
            self.units_btn.setEnabled(False)
            self.viewer.clear()

    @Slot()
    def on_search(self):
        self.refresh_recipes()

    @Slot(int)
    def on_select_recipe(self, row):
        if row < 0 or row >= len(self.recipes_cache):
            self.current_recipe_id = None
            self.scaled_ingredients = None
            self.scaled_servings = None
            self.detected_unit_system = None
            self.unit_system = None
            self.units_btn.setEnabled(False)
            return
        self.current_recipe_id = self.recipes_cache[row]["id"]
        self.scaled_ingredients = None
        self.scaled_servings = None
        self.unit_system = None
        data = get_recipe(self.current_recipe_id)
        self.detected_unit_system = (
            detect_unit_system(data["ingredients"]) if data else None
        )
        self.units_btn.setEnabled(self.detected_unit_system is not None)
        self.update_units_button()
        self.display_recipe(self.current_recipe_id)

    def display_recipe(self, recipe_id, scaled=None, target_servings=None):
        data = get_recipe(recipe_id)
        if not data:
            return
        recipe = data["recipe"]
        ingredients = scaled if scaled is not None else data["ingredients"]
        if self.unit_system:
            ingredients = convert_ingredient_units(ingredients, self.unit_system)
        if scaled is None:
            ingredient_lines = [_line_for(ing) for ing in ingredients]
            servings = recipe["servings"]
            note = ""
        else:
            ingredient_lines = [_line_for(item) for item in ingredients]
            servings = target_servings
            note = f" (scaled from {float(recipe['servings']):g})"

        body = "\n".join(f"- {line}" for line in ingredient_lines) or "- (no ingredients)"
        self.viewer.setText(
            f"TITLE: {recipe['title']}\n"
            f"SERVINGS: {float(servings):g}{note}\n\n"
            f"INGREDIENTS:\n{body}\n\n"
            f"INSTRUCTIONS:\n{recipe['instructions'] or '(no instructions)'}"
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
        self.display_recipe(
            self.current_recipe_id, self.scaled_ingredients, self.scaled_servings
        )

    def update_units_button(self):
        current_system = self.unit_system or self.detected_unit_system
        if current_system == "mixed":
            current_system = "metric"
        next_system = "metric" if current_system == "imperial" else "imperial"
        self.units_btn.setText(f"Convert to {next_system.title()}")

    # --- manual add / edit / delete -------------------------------------
    def _store_values(self, values, folder_id, nutrition=None, recipe_id=None):
        raw_text = " ".join((
            values["title"],
            " ".join(name for name, _q, _u in values["ingredients"]),
            values["instructions"],
        ))
        return save_recipe(
            title=values["title"],
            source_url=values["source_url"],
            servings=values["servings"],
            raw_text=raw_text,
            cleaned_text=preprocess_nlp(raw_text),
            instructions=values["instructions"],
            ingredients=values["ingredients"],
            nutrition=nutrition,
            folder_id=folder_id,
            recipe_id=recipe_id,
        )

    @Slot()
    def on_new_recipe(self):
        dialog = RecipeDialog(self, "New recipe")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        folder_id = create_folder("Manual")
        rid = self._store_values(dialog.values(), folder_id)
        self.refresh_recipes(select_id=rid)

    @Slot()
    def on_edit_recipe(self):
        if not self.current_recipe_id:
            return
        data = get_recipe(self.current_recipe_id)
        if not data:
            return
        dialog = RecipeDialog(self, "Edit recipe", data)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        folder_id = data["recipe"]["folder_id"] or create_folder("Manual")
        rid = self._store_values(dialog.values(), folder_id,
                                 nutrition=data["nutrition"],
                                 recipe_id=self.current_recipe_id)
        self.refresh_recipes(select_id=rid)

    @Slot()
    def on_delete_recipe(self):
        if not self.current_recipe_id:
            return
        data = get_recipe(self.current_recipe_id)
        title = data["recipe"]["title"] if data else "this recipe"
        answer = QMessageBox.question(
            self, "Delete recipe",
            f'Delete "{title}"?\n\nThe recipe is removed from the library permanently.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        delete_recipe(self.current_recipe_id)
        self.current_recipe_id = None
        self.refresh_recipes()

    # --- import: schema.org first, AI fallback second -------------------
    @Slot()
    def on_import_url(self):
        url, ok = QInputDialog.getText(self, "Import Recipe", "Enter recipe URL:")
        if not ok or not url.strip():
            return
        self._run_import(run_ingestion, url.strip(), True)

    @Slot()
    def on_import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import saved web page", "",
            "Web pages (*.html *.htm);;All files (*)")
        if path:
            self._run_import(import_saved_page, path)

    @Slot()
    def on_import_text(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "Paste recipe text",
            "Paste the recipe (ingredients and steps) from any page or app:")
        if ok and text.strip():
            self._run_import(import_pasted_text, text)

    def _run_import(self, func, *args):
        """Run an import off the GUI thread so the window doesn't freeze."""
        self.import_btn.setEnabled(False)
        self.statusBar().showMessage(
            "Importing… this can take a minute if the AI fallback runs.")

        def work():
            try:
                self._import_bridge.done.emit(func(*args), "")
            except Exception as exc:                  # noqa: BLE001 — show the reason
                self._import_bridge.done.emit(None, str(exc) or exc.__class__.__name__)

        # daemon=True so closing the window never waits on a slow request
        threading.Thread(target=work, daemon=True).start()

    @Slot(object, str)
    def _on_import_done(self, draft, error):
        self.import_btn.setEnabled(True)
        self.statusBar().clearMessage()
        if error:
            QMessageBox.warning(self, "Import failed", error)
            return

        dialog = RecipeDialog(
            self, f"Verify imported recipe — {draft['markup']}", draft)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        folder_id = create_folder("Imported")
        rid = self._store_values(dialog.values(), folder_id,
                                 nutrition=draft.get("nutrition") or None)
        self.refresh_recipes(select_id=rid)
        QMessageBox.information(
            self, "Imported",
            f"Saved \"{dialog.values()['title']}\" using {draft['markup']}.")

    # --- servings scaling ------------------------------------------------
    @Slot()
    def on_scale(self):
        if not self.current_recipe_id:
            return
        data = get_recipe(self.current_recipe_id)
        if not data:
            return
        base = float(data["recipe"]["servings"] or 1)
        target, ok = QInputDialog.getDouble(
            self, "Scale Servings",
            f"Target servings (recipe makes {base:g}):",
            base, 0.5, 100.0, 1)
        if not ok:
            return
        self.scaled_ingredients = scale_recipe(self.current_recipe_id, target)
        self.scaled_servings = target
        self.display_recipe(
            self.current_recipe_id, self.scaled_ingredients, self.scaled_servings
        )

    # --- nutrition (stored facts, estimated where missing) --------------
    @Slot()
    def on_nutrition(self):
        if not self.current_recipe_id:
            return
        report = nutrition_report(self.current_recipe_id)
        if not report:
            return
        QMessageBox.information(self, "Nutrition Facts",
                                format_nutrition(report))

    # --- grocery map -----------------------------------------------------
    @Slot()
    def on_open_map(self):
        code, ok = QInputDialog.getText(
            self, "Grocery Map", "Dallas-area ZIP code:", text=DEFAULT_ZIP)
        if not ok or not code.strip():
            return
        point = zip_location(code)
        if point is None:
            QMessageBox.warning(
                self, "Unknown ZIP",
                f"ZIP {code.strip()} isn't in the bundled Dallas-area data.\n"
                "Try one between Irving and Mesquite.")
            return
        lat, lng = point
        stores_gdf = load_stores()
        radius_m = RADIUS_M
        nearby = find_nearby_stores(lng, lat, radius_m, stores_gdf)
        while (len(nearby) < MIN_STORES) and radius_m < MAX_RADIUS_M:
            radius_m += RADIUS_STEP_M
            nearby = find_nearby_stores(lng, lat, radius_m, stores_gdf)
        if nearby.empty:
            QMessageBox.information(
                self, "No stores",
                f"No grocery stores were found within {MAX_RADIUS_M // 1000} km "
                "of that ZIP.")
            return

        stores = [{
            "name": row.get("name") or "Grocery store",
            "lat": float(row.geometry.y),
            "lng": float(row.geometry.x),
            "address": row.get("address") or "",
            "distance_km": row.get("distance_km"),
        } for _, row in nearby.iterrows()]
        MapDialog(self, code.strip(), lat, lng, stores, radius_m).exec()


if __name__ == "__main__":
    init_db()
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_STYLE) # sets color scheme and style 
    window = WhiskipediaApp()
    window.show()
    sys.exit(app.exec())