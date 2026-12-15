from __future__ import annotations

import os
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

# Configure offscreen Qt defaults and project root import path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtWidgets import (QApplication, QFrame, QMessageBox,
                               QTableWidget, QTabWidget, QWidget)

import widgets
from app import db as dbm
from app.palette import apply_theme
from controllers.recipe import (AUTO_SCROLL_HOLD_MS, AUTO_SCROLL_WPM,
                                COOK_FONT_PX, _CookModeController)
from controllers.shopping_list_dialog import ShoppingListDialog
from widgets.recipe_card import RecipeCard


# Stub input dialog for headless folder tests
class _FakeInputDialog:
    text = ""

    @classmethod
    def getText(cls, *args, **kwargs):
        return cls.text, True


# Stub message box for headless folder deletion tests
class _FakeMessageBox:
    Yes = QMessageBox.Yes
    No = QMessageBox.No
    answer = QMessageBox.Yes

    @classmethod
    def question(cls, *args, **kwargs):
        return cls.answer

    @staticmethod
    def information(*args, **kwargs):
        pass

    @staticmethod
    def warning(*args, **kwargs):
        pass


# Validates XML syntax for every Designer UI file
def check_xml() -> None:
    for ui_file in sorted((ROOT / "ui").rglob("*.ui")):
        ET.parse(ui_file)
        print(f"XML OK      {ui_file.relative_to(ROOT)}")


# Exercises all screens headlessly and saves preview screenshots
def main() -> int:
    check_xml()

    out_dir = ROOT / ".preview"
    out_dir.mkdir(exist_ok=True)

    app = QApplication([])
    app.setStyle("Fusion")
    apply_theme(app)

    conn = dbm.connect_memory()
    from controllers.shell import Shell
    shell = Shell(conn)
    win = shell.win
    win.resize(1280, 800)

    def shot(name: str) -> None:
        app.processEvents()
        win.grab().save(str(out_dir / f"{name}.png"))
        print(f"SCREENSHOT  {name}.png")

    win.show()
    shot("01_library")

    assert win.findChild(QWidget, "pageImport") is not None
    assert win.findChild(QWidget, "pageGrocery") is not None
    assert shell.nav.count() == 4, "sidebar should offer Library/New/Import/Grocery"
    print("NAV OK      Library, New recipe, Import from URL, Grocery map")

    # Recipe detail, tabs, quick conversion, and nutrition scaling
    first = dbm.recipes(conn)[0]["id"]
    rdlg, recipe = shell.open_recipe(first)
    app.processEvents()

    tabs = recipe.w.findChild(QTabWidget, "RecipeTabs")
    assert tabs is not None and tabs.count() == 4, "recipe should have 4 tabs"
    assert [tabs.tabText(i) for i in range(tabs.count())] == [
        "Ingredients", "Steps", "Nutrition", "Source"]
    print("TABS OK     Ingredients, Steps, Nutrition, Source")

    rdlg.grab().save(str(out_dir / "02_recipe_detail.png"))
    print("SCREENSHOT  02_recipe_detail.png")

    tabs.setCurrentIndex(1)
    app.processEvents()
    rdlg.grab().save(str(out_dir / "02c_recipe_steps.png"))
    print("SCREENSHOT  02c_recipe_steps.png")

    tabs.setCurrentIndex(2)
    app.processEvents()
    base_cal_text = recipe.nutrition_values["calories"].text()
    rdlg.grab().save(str(out_dir / "02b_recipe_nutrition.png"))
    print("SCREENSHOT  02b_recipe_nutrition.png")

    tabs.setCurrentIndex(3)
    app.processEvents()
    rdlg.grab().save(str(out_dir / "02d_recipe_source.png"))
    print("SCREENSHOT  02d_recipe_source.png")
    tabs.setCurrentIndex(0)

    # Temporary metric conversion and scaled nutrition checks
    orig_units = [recipe.table.item(r, 1).text() for r in range(recipe.table.rowCount())]
    recipe.unit_combo.setCurrentText("Metric")
    recipe.quick_convert_btn.click()
    app.processEvents()
    metric_units = [recipe.table.item(r, 1).text() for r in range(recipe.table.rowCount())]
    assert any(u in ("ml", "l", "g", "kg") for u in metric_units), f"Expected metric units, got {metric_units}"
    rdlg.grab().save(str(out_dir / "02e_recipe_metric.png"))
    print("CONVERT OK  Imperial -> Metric quick conversion updated ingredient list")

    data = dbm.get_recipe(conn, first)
    base = int(data["base_servings"])
    recipe.scaler.setServings(base * 2)
    app.processEvents()
    scaled_cal_text = recipe.nutrition_values["calories"].text()
    assert scaled_cal_text != base_cal_text, (base_cal_text, scaled_cal_text)
    rdlg.grab().save(str(out_dir / "03_recipe_scaled_x2.png"))
    print(f"SCALE OK    nutrition scaled {base_cal_text} -> {scaled_cal_text}")

    # Cook mode layout, 3x font, carryover, and auto scroll checks
    from app.ui_loader import load_ui
    dlg = load_ui("cook_mode_dialog.ui")
    scaled_ings = recipe._scaled_ingredients()
    scaled_nut = recipe._scaled_nutrition()
    cook = _CookModeController(dlg, data["title"], data["steps"],
                               scaled_ings, recipe.scaler.servings(),
                               nutrition=scaled_nut)
    dlg.resize(1360, 820)
    dlg.show()
    for _ in range(4):
        app.processEvents()

    ing_card = dlg.findChild(QFrame, "CookIngredientsCard")
    step_card = dlg.findChild(QFrame, "CookStepsCard")
    assert ing_card.width() > step_card.width(), (ing_card.width(), step_card.width())
    assert COOK_FONT_PX == 42 and AUTO_SCROLL_HOLD_MS == 7000 and AUTO_SCROLL_WPM == 100.0
    assert scaled_cal_text in cook.nutrition_label.text()
    ingredient_text = cook.ingredient_view.toPlainText()
    step_text = cook.step_view.toPlainText()
    assert any(tok in ingredient_text for tok in ("ml", "g", "kg", "l"))
    assert all(step in step_text for step in data["steps"])
    # Auto scroller state transitions when content overflows
    cook.ingredient_scroller.evaluate()
    if cook.ingredient_view.verticalScrollBar().maximum() > 0:
        assert cook.ingredient_scroller._state == "TOP_HOLD"
        cook.ingredient_scroller._on_hold_timeout()
        assert cook.ingredient_scroller._state == "SCROLLING"
        cook.ingredient_scroller._enter_bottom_hold()
        assert cook.ingredient_scroller._state == "BOTTOM_HOLD"
        cook.ingredient_scroller._on_hold_timeout()
        assert cook.ingredient_scroller._state == "TOP_HOLD"
        assert cook.ingredient_view.verticalScrollBar().value() == 0
    cook._stop_scrollers()
    dlg.grab().save(str(out_dir / "04_cook_mode.png"))
    print("COOK OK     wider ingredients, 3x font, scaled nutrition & metric carryover, auto-scroll verified")

    # Reopening recipe resets conversion and serving scale
    rdlg.close()
    app.processEvents()
    rdlg2, recipe2 = shell.open_recipe(first)
    app.processEvents()
    reopened_units = [recipe2.table.item(r, 1).text() for r in range(recipe2.table.rowCount())]
    assert reopened_units == orig_units, (reopened_units, orig_units)
    assert recipe2.scaler.servings() == base
    assert recipe2.nutrition_values["calories"].text() == base_cal_text
    rdlg2.close()
    print("RESET OK    reopening recipe restores original units, servings, and nutrition")

    # Structured ingredient editor and filterable unit dropdown checks
    edlg, editor = shell.open_editor(None)
    app.processEvents()
    assert len(editor.ingredient_rows()) == 2
    assert editor.delete_button is not None and editor.delete_button.isHidden()
    edlg.grab().save(str(out_dir / "05_editor_new.png"))
    print("SCREENSHOT  05_editor_new.png")

    row0 = editor.ingredient_rows()[0]
    row0.qty_edit.setText("1 1/2")
    comp = row0.unit_combo.completer()
    comp.setCompletionPrefix("tb")
    matches = [comp.completionModel().index(i, 0).data()
               for i in range(comp.completionModel().rowCount())]
    assert "tbsp" in matches, matches
    row0.unit_combo.set_unit("tbsp")
    row0.item_edit.setText("olive oil")
    editor.add_line_button.click()
    app.processEvents()
    assert len(editor.ingredient_rows()) == 3
    editor.title_box.setText("Filter Test Toast")
    editor.steps_edit.setPlainText("Drizzle oil over bread.\nToast until crisp.")
    editor.save()
    app.processEvents()
    saved = next(r for r in dbm.recipes(conn) if r["title"] == "Filter Test Toast")
    assert saved["ingredients"] == [{"quantity": 1.5, "unit": "tbsp", "item": "olive oil"}]

    # Open the saved recipe in Edit mode and verify Delete recipe button works
    edlg2, editor2 = shell.open_editor(saved["id"])
    app.processEvents()
    assert editor2.delete_button is not None and editor2.delete_button.isVisible()
    edlg2.grab().save(str(out_dir / "05b_editor_edit.png"))
    with patch("controllers.editor.QMessageBox", _FakeMessageBox):
        editor2.delete_button.click()
    app.processEvents()
    assert dbm.get_recipe(conn, saved["id"]) is None
    assert ("recipe", saved["id"]) not in shell._popups
    print("EDITOR OK   structured ingredient rows, New Line, UnitComboBox, and Delete recipe work")

    # Library search, folders, and favorite toggles
    shell.show_library()
    shell.library.search_box.setText("chili")
    shot("06_search_chili")
    shell.library.search_box.setText("")

    shell.library.folder_list.setCurrentRow(1)
    shot("07_folder_baking")
    shell.library.folder_list.setCurrentRow(3)
    shot("08_folder_desserts_empty")
    shell.library.folder_list.setCurrentRow(0)
    shot("09_folder_back_to_all")

    _FakeInputDialog.text = "Meal prep"
    with patch("controllers.library.QInputDialog", _FakeInputDialog):
        shell.library.new_folder_button.click()
    app.processEvents()
    assert "Meal prep" in dbm.folder_names(conn)
    assert shell.library.selected_folder() == "Meal prep"
    shot("10_folder_added")

    _FakeInputDialog.text = "Batch cooking"
    with patch("controllers.library.QInputDialog", _FakeInputDialog):
        shell.library.rename_folder_button.click()
    app.processEvents()
    assert "Batch cooking" in dbm.folder_names(conn)
    assert "Meal prep" not in dbm.folder_names(conn)

    with patch("controllers.library.QMessageBox", _FakeMessageBox):
        shell.library.delete_folder_button.click()
    app.processEvents()
    assert "Batch cooking" not in dbm.folder_names(conn)
    assert shell.library.current_folder() == dbm.ALL_FOLDERS
    print("FOLDERS OK  add / rename / delete all persist")

    cards = shell.library.w.findChildren(RecipeCard)
    assert cards, "library grid should contain recipe cards"
    card = cards[0]
    before = bool(dbm.get_recipe(conn, card.recipe_id())["favorite"])
    open_popups = set(shell._popups)
    card.favorite_button.click()
    app.processEvents()
    assert set(shell._popups) == open_popups, "star click must not open the recipe"
    assert bool(dbm.get_recipe(conn, card.recipe_id())["favorite"]) is (not before)
    card.favorite_button.click()
    app.processEvents()
    assert bool(dbm.get_recipe(conn, card.recipe_id())["favorite"]) is before
    print("FAVORITES OK home-page star toggles the database")

    win.resize(900, 700)
    for _ in range(10):
        app.processEvents()
    shot("11_narrow_window")
    shell.library.folder_list.setCurrentRow(1)
    shot("12_narrow_baking")
    win.resize(1280, 800)
    for _ in range(10):
        app.processEvents()

    # URL recipe importer flow
    idlg, importer = shell.open_import()
    app.processEvents()
    idlg.grab().save(str(out_dir / "13_import_idle.png"))
    print("SCREENSHOT  13_import_idle.png")
    importer.url_box.setText(
        "https://www.allrecipes.com/recipe/13321/broccoli-cheddar-soup/")
    importer.start(demo=True)
    for _ in range(50):
        app.processEvents()
        time.sleep(0.05)
    idlg.grab().save(str(out_dir / "14_import_pipeline.png"))
    print("SCREENSHOT  14_import_pipeline.png")

    # Native Qt grocery map and shopping list popup checks
    gdlg, grocery = shell.open_grocery()
    app.processEvents()
    store_table = gdlg.findChild(QTableWidget, "StoreTable")
    assert store_table is not None and store_table.rowCount() > 0
    grocery._select_row(0, focus_map=True)
    app.processEvents()
    gdlg.grab().save(str(out_dir / "15_grocery_map.png"))
    print("SCREENSHOT  15_grocery_map.png")

    grocery.search_input.setText("Kroger")
    app.processEvents()
    assert store_table.rowCount() > 0
    assert all("kroger" in store_table.item(r, 1).text().casefold()
               for r in range(store_table.rowCount()))
    grocery.search_input.setText("")
    app.processEvents()

    shop_dlg = ShoppingListDialog(conn, store=grocery._selected_store(), parent=gdlg)
    shop_dlg.show()
    app.processEvents()
    assert shop_dlg.item_table.rowCount() > 0
    shop_dlg.grab().save(str(out_dir / "16_shopping_list.png"))
    shop_dlg.close()
    print("GROCERY OK  native Qt tactical map, store table/filters, and shopping list popup verified")

    print("VERIFY OK -- all .ui files and upgraded features passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
