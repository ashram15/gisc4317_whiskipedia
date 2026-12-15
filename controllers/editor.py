from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from app import db as dbm
from app.ui_loader import load_ui
from app.unit_converter import parse_quantity
from widgets.unit_combo import UnitComboBox


# Holds widgets for one dynamic ingredient entry row
@dataclass
class _IngredientRow:
    container: QWidget
    qty_edit: QLineEdit
    unit_combo: UnitComboBox
    item_edit: QLineEdit
    remove_btn: QPushButton


# Manages manual recipe creation and editing
class EditorController:
    # Loads editor_view and connects save, delete, cancel, and add line buttons
    def __init__(self, dbm_conn, folders_provider: Callable[[], list[str]],
                 on_saved: Callable[[int], None], cancel: Callable[[], None],
                 on_deleted: Callable[[int], None] | None = None):
        self.db = dbm_conn
        self._folders_provider = folders_provider
        self._on_saved_cb = on_saved
        self._on_deleted_cb = on_deleted
        self._rid: int | None = None
        self._rows: list[_IngredientRow] = []

        self.w: QWidget = load_ui("editor_view.ui")
        self.title_label: QLabel = self.w.findChild(QLabel, "EditorTitle")
        self.title_box: QLineEdit = self.w.findChild(QLineEdit, "TitleBox")
        self.url_box: QLineEdit = self.w.findChild(QLineEdit, "SourceUrlBox")
        self.folder_combo: QComboBox = self.w.findChild(QComboBox, "FolderCombo")
        self.tags_box: QLineEdit = self.w.findChild(QLineEdit, "TagsBox")
        self.servings_spin: QSpinBox = self.w.findChild(QSpinBox, "BaseServingsSpin")
        self.prep_spin: QSpinBox = self.w.findChild(QSpinBox, "PrepMinutesSpin")
        self.cook_spin: QSpinBox = self.w.findChild(QSpinBox, "CookMinutesSpin")
        self.steps_edit: QPlainTextEdit = self.w.findChild(QPlainTextEdit, "StepsEdit")
        self.status_label: QLabel | None = self.w.findChild(QLabel, "EditorStatusLabel")

        self.ingredient_scroll: QScrollArea = self.w.findChild(QScrollArea, "IngredientScrollArea")
        self.ingredient_host: QWidget = self.w.findChild(QWidget, "IngredientRowsHost")
        self.ingredient_layout: QVBoxLayout = self.ingredient_host.layout()
        self.add_line_button: QPushButton = self.w.findChild(QPushButton, "AddIngredientButton")
        self.add_line_button.clicked.connect(lambda: self.add_ingredient_row(focus=True))

        save_btn: QPushButton = self.w.findChild(QPushButton, "SaveRecipeButton")
        self.delete_button: QPushButton | None = self.w.findChild(QPushButton, "DeleteRecipeButton")
        cancel_btn: QPushButton = self.w.findChild(QPushButton, "CancelEditButton")
        save_btn.clicked.connect(self.save)
        if self.delete_button is not None:
            self.delete_button.clicked.connect(self.delete)
            self.delete_button.setVisible(False)
        cancel_btn.clicked.connect(cancel)

    # Returns the root editor widget
    def widget(self):
        return self.w

    # Returns a copy of active ingredient row handles
    def ingredient_rows(self) -> list[_IngredientRow]:
        return list(self._rows)

    # Removes all ingredient row widgets from the scroll container
    def _clear_ingredient_rows(self) -> None:
        for row in self._rows:
            self.ingredient_layout.removeWidget(row.container)
            row.container.setParent(None)
            row.container.deleteLater()
        self._rows.clear()

    # Appends a quantity, unit dropdown, and ingredient row above the spacer
    def add_ingredient_row(self, qty: str = "", unit: str = "", item: str = "",
                           focus: bool = False) -> _IngredientRow:
        container = QWidget(self.ingredient_host)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        qty_edit = QLineEdit(container)
        qty_edit.setObjectName("IngredientQtyEdit")
        qty_edit.setFixedWidth(78)
        qty_edit.setPlaceholderText("e.g. 1.5")
        qty_edit.setText(qty)

        unit_combo = UnitComboBox(container)
        unit_combo.setFixedWidth(104)
        unit_combo.set_unit(unit)

        item_edit = QLineEdit(container)
        item_edit.setObjectName("IngredientItemEdit")
        item_edit.setPlaceholderText("e.g. all-purpose flour")
        item_edit.setText(item)

        remove_btn = QPushButton("×", container)
        remove_btn.setObjectName("RemoveIngredientButton")
        remove_btn.setFixedWidth(30)
        remove_btn.setToolTip("Remove ingredient line")
        remove_btn.setCursor(Qt.PointingHandCursor)

        layout.addWidget(qty_edit)
        layout.addWidget(unit_combo)
        layout.addWidget(item_edit, 1)
        layout.addWidget(remove_btn)

        row = _IngredientRow(container, qty_edit, unit_combo, item_edit, remove_btn)
        insert_at = max(0, self.ingredient_layout.count() - 1)
        self.ingredient_layout.insertWidget(insert_at, container)
        self._rows.append(row)

        remove_btn.clicked.connect(lambda _=False, r=row: self._remove_ingredient_row(r))
        item_edit.returnPressed.connect(lambda r=row: self._on_item_return(r))

        if focus:
            qty_edit.setFocus()
            bar = self.ingredient_scroll.verticalScrollBar()
            if bar is not None:
                bar.setValue(bar.maximum())
        return row

    # Adds a new row when pressing Enter on the final ingredient field
    def _on_item_return(self, row: _IngredientRow) -> None:
        if self._rows and self._rows[-1] is row:
            self.add_ingredient_row(focus=True)

    # Deletes a row or clears it if it is the only remaining row
    def _remove_ingredient_row(self, row: _IngredientRow) -> None:
        if row not in self._rows:
            return
        if len(self._rows) == 1:
            row.qty_edit.clear()
            row.unit_combo.set_unit("")
            row.item_edit.clear()
            return
        self._rows.remove(row)
        self.ingredient_layout.removeWidget(row.container)
        row.container.setParent(None)
        row.container.deleteLater()

    # Populates the form for an existing recipe or resets it for a new one
    def open(self, rid: int | None = None) -> None:
        self._rid = rid
        folders = [f for f in self._folders_provider() if f != "All recipes"]
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        self.folder_combo.addItem("No folder", "")
        for name in folders:
            self.folder_combo.addItem(name, name)
        self.folder_combo.blockSignals(False)
        self.folder_combo.setCurrentIndex(1 if folders else 0)

        if self.status_label is not None:
            self.status_label.setText("")

        self._clear_ingredient_rows()
        if self.delete_button is not None:
            self.delete_button.setVisible(rid is not None)
        if rid:
            data = dbm.get_recipe(self.db, rid)
            self.title_label.setText("Edit recipe")
            self.title_box.setText(data["title"])
            self.url_box.setText(data.get("source_url", ""))
            if data.get("folder"):
                index = self.folder_combo.findData(data["folder"])
                self.folder_combo.setCurrentIndex(max(0, index))
            else:
                self.folder_combo.setCurrentIndex(0)
            self.tags_box.setText(data.get("tags", ""))
            self.servings_spin.setValue(int(data["base_servings"]))
            self.prep_spin.setValue(int(data["prep_minutes"] or 0))
            self.cook_spin.setValue(int(data["cook_minutes"] or 0))
            if data["ingredients"]:
                for ing in data["ingredients"]:
                    qty_num = float(ing["quantity"] or 0)
                    qty_text = f"{qty_num:g}" if qty_num else ""
                    self.add_ingredient_row(
                        qty=qty_text,
                        unit=ing.get("unit") or "",
                        item=ing.get("item") or "",
                    )
            else:
                self.add_ingredient_row()
                self.add_ingredient_row()
            self.steps_edit.setPlainText("\n".join(data["steps"]))
        else:
            self.title_label.setText("New recipe")
            self.title_box.setText("")
            self.url_box.setText("")
            if folders:
                self.folder_combo.setCurrentIndex(1)
            else:
                self.folder_combo.setCurrentIndex(0)
            self.tags_box.setText("")
            self.servings_spin.setValue(4)
            self.prep_spin.setValue(15)
            self.cook_spin.setValue(20)
            self.add_ingredient_row()
            self.add_ingredient_row()
            self.steps_edit.setPlainText("")

    # Validates fields, parses ingredient rows, and saves the recipe
    def save(self) -> None:
        title = self.title_box.text().strip()
        if not title:
            if self.status_label is not None:
                self.status_label.setText("Give the recipe a title first.")
            else:
                QMessageBox.warning(self.w, "Whiskipedia",
                                    "Give the recipe a title first.")
            return

        ingredients = []
        for row in self._rows:
            qty_raw = row.qty_edit.text().strip()
            unit = row.unit_combo.unit_text()
            item = row.item_edit.text().strip()
            if not qty_raw and not unit and not item:
                continue
            qty = parse_quantity(qty_raw)
            ingredients.append((qty, unit, item))

        steps = [s.strip() for s in self.steps_edit.toPlainText().splitlines() if s.strip()]

        try:
            rid = dbm.save_recipe(self.db, {
                "id": self._rid,
                "title": title,
                "source_url": self.url_box.text().strip(),
                "folder": (self.folder_combo.currentData() or "").strip(),
                "tags": self.tags_box.text().strip(),
                "base_servings": self.servings_spin.value(),
                "prep_minutes": self.prep_spin.value(),
                "cook_minutes": self.cook_spin.value(),
                "ingredients": ingredients,
                "steps": steps,
            })
        except ValueError as exc:
            if self.status_label is not None:
                self.status_label.setText(str(exc))
            else:
                QMessageBox.warning(self.w, "Whiskipedia", str(exc))
            return
        if self.status_label is not None:
            self.status_label.setText("Saved ✓")
        self._on_saved_cb(rid)

    # Confirms and deletes the active recipe from SQLite
    def delete(self) -> None:
        if self._rid is None:
            return
        title = self.title_box.text().strip() or "this recipe"
        answer = QMessageBox.question(
            self.w,
            "Delete recipe",
            f'Delete "{title}"?\n\nThis cannot be undone.',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        rid = self._rid
        dbm.delete_recipe(self.db, rid)
        self._rid = None
        if self._on_deleted_cb is not None:
            self._on_deleted_cb(rid)
