from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from app import db as dbm
from app.unit_converter import normalize_unit
from controllers.recipe import fmt_qty


# Aggregates ingredients across recipes, summing matching unit and item names
def merge_recipe_ingredients(recipes: list[dict]) -> list[tuple[float, str, str]]:
    merged: OrderedDict[tuple[str, str], list] = OrderedDict()
    for rec in recipes:
        for ing in rec.get("ingredients", []):
            qty = float(ing.get("quantity") or 0.0)
            unit = str(ing.get("unit") or "").strip()
            item = str(ing.get("item") or "").strip()
            if not item:
                continue
            key = (normalize_unit(unit), item.casefold())
            if key in merged:
                merged[key][0] += qty
            else:
                merged[key] = [qty, unit, item]
    return [(entry[0], entry[1], entry[2]) for entry in merged.values()]


# Popup dialog that builds a merged shopping list from saved recipes
class ShoppingListDialog(QDialog):
    # Builds the two pane shopping list popup for an optional target store
    def __init__(self, dbm_conn, store: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = dbm_conn
        self._store = store
        self._recipes = dbm.recipes(self.db)
        self._checked_items: set[tuple[str, str]] = set()
        self._merged: list[tuple[float, str, str]] = []

        self.setWindowTitle("Whiskipedia — Shopping list")
        self.setWindowModality(Qt.WindowModal)
        self.setSizeGripEnabled(True)
        self.resize(860, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # Header row with dialog title and close button
        top_row = QHBoxLayout()
        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)
        title = QLabel("Shopping list", self)
        title.setObjectName("MapTitle")
        top_row.addWidget(close_btn)
        top_row.addStretch(1)
        top_row.addWidget(title)
        top_row.addStretch(1)
        root.addLayout(top_row)

        # Target store banner
        store_bar = QFrame(self)
        store_bar.setObjectName("SelectedStoreCard")
        bar_lay = QHBoxLayout(store_bar)
        bar_lay.setContentsMargins(12, 8, 12, 8)
        if store:
            addr = store.get("address") or "address not listed"
            banner_text = f"Target store: {store['name']}  ·  {addr}"
        else:
            banner_text = "No store selected — pick any store on the map or build a general shopping list."
        self.store_banner = QLabel(banner_text, store_bar)
        self.store_banner.setObjectName("Muted")
        self.store_banner.setWordWrap(True)
        bar_lay.addWidget(self.store_banner)
        root.addWidget(store_bar)

        # Split body with recipe picker on the left and checklist on the right
        body = QHBoxLayout()
        body.setSpacing(14)

        left_card = QFrame(self)
        left_card.setObjectName("StorePanel")
        left_card.setMinimumWidth(260)
        left_card.setMaximumWidth(300)
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(12, 12, 12, 12)
        left_lay.setSpacing(8)

        left_head = QLabel("1. Pick recipes", left_card)
        left_head.setObjectName("StoresHeading")
        left_lay.addWidget(left_head)

        pick_btns = QHBoxLayout()
        pick_btns.setSpacing(6)
        btn_all = QPushButton("All", left_card)
        btn_none = QPushButton("Clear", left_card)
        btn_all.clicked.connect(lambda: self._set_all_recipes(True))
        btn_none.clicked.connect(lambda: self._set_all_recipes(False))
        pick_btns.addWidget(btn_all)
        pick_btns.addWidget(btn_none)
        left_lay.addLayout(pick_btns)

        self.recipe_list = QListWidget(left_card)
        self.recipe_list.setObjectName("ShoppingRecipeList")
        for idx, rec in enumerate(self._recipes):
            item = QListWidgetItem(rec["title"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if idx == 0 else Qt.Unchecked)
            item.setData(Qt.UserRole, rec["id"])
            self.recipe_list.addItem(item)
        self.recipe_list.itemChanged.connect(lambda _item: self._rebuild_list())
        left_lay.addWidget(self.recipe_list, 1)

        right_card = QFrame(self)
        right_card.setObjectName("MapCard")
        right_lay = QVBoxLayout(right_card)
        right_lay.setContentsMargins(12, 12, 12, 12)
        right_lay.setSpacing(8)

        right_top = QHBoxLayout()
        right_head = QLabel("2. Ingredients to buy", right_card)
        right_head.setObjectName("StoresHeading")
        self.count_label = QLabel("", right_card)
        self.count_label.setObjectName("Muted")
        right_top.addWidget(right_head)
        right_top.addStretch(1)
        right_top.addWidget(self.count_label)
        right_lay.addLayout(right_top)

        self.item_table = QTableWidget(0, 4, right_card)
        self.item_table.setObjectName("ShoppingItemsTable")
        self.item_table.setHorizontalHeaderLabels(["Got", "Qty", "Unit", "Ingredient"])
        self.item_table.setAlternatingRowColors(True)
        self.item_table.setShowGrid(False)
        self.item_table.verticalHeader().setVisible(False)
        header = self.item_table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.item_table.setColumnWidth(0, 44)
        self.item_table.setColumnWidth(1, 68)
        self.item_table.setColumnWidth(2, 74)
        self.item_table.itemChanged.connect(self._on_item_toggled)
        right_lay.addWidget(self.item_table, 1)

        # Copy and export buttons
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.feedback_label = QLabel("", right_card)
        self.feedback_label.setObjectName("Muted")
        self.copy_btn = QPushButton("Copy remaining", right_card)
        self.copy_btn.setObjectName("Primary")
        self.export_btn = QPushButton("Save .txt", right_card)
        self.copy_btn.clicked.connect(self._copy_remaining)
        self.export_btn.clicked.connect(self._export_txt)
        actions.addWidget(self.feedback_label, 1)
        actions.addWidget(self.export_btn)
        actions.addWidget(self.copy_btn)
        right_lay.addLayout(actions)

        body.addWidget(left_card)
        body.addWidget(right_card, 1)
        root.addLayout(body, 1)

        self._rebuild_list()

    # Checks or unchecks every recipe in the left list
    def _set_all_recipes(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        self.recipe_list.blockSignals(True)
        for i in range(self.recipe_list.count()):
            self.recipe_list.item(i).setCheckState(state)
        self.recipe_list.blockSignals(False)
        self._rebuild_list()

    # Rebuilds the merged ingredient table from checked recipes
    def _rebuild_list(self) -> None:
        selected: list[dict] = []
        for i in range(self.recipe_list.count()):
            item = self.recipe_list.item(i)
            if item.checkState() == Qt.Checked:
                rec = dbm.get_recipe(self.db, int(item.data(Qt.UserRole)))
                if rec is not None:
                    selected.append(rec)

        self._merged = merge_recipe_ingredients(selected)
        self.item_table.blockSignals(True)
        self.item_table.setRowCount(len(self._merged))
        for row_idx, (qty, unit, name) in enumerate(self._merged):
            key = (normalize_unit(unit), name.casefold())
            got_item = QTableWidgetItem()
            got_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            got_item.setCheckState(Qt.Checked if key in self._checked_items else Qt.Unchecked)
            got_item.setData(Qt.UserRole, key)

            qty_item = QTableWidgetItem(fmt_qty(qty))
            unit_item = QTableWidgetItem(unit)
            name_item = QTableWidgetItem(name)
            for cell in (qty_item, unit_item, name_item):
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)

            self.item_table.setItem(row_idx, 0, got_item)
            self.item_table.setItem(row_idx, 1, qty_item)
            self.item_table.setItem(row_idx, 2, unit_item)
            self.item_table.setItem(row_idx, 3, name_item)
        self.item_table.blockSignals(False)
        self._update_count()

    # Saves pantry check state when toggling checkboxes
    def _on_item_toggled(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        key = item.data(Qt.UserRole)
        if key is None:
            return
        if item.checkState() == Qt.Checked:
            self._checked_items.add(key)
        else:
            self._checked_items.discard(key)
        self._update_count()

    # Updates the remaining item counter above the table
    def _update_count(self) -> None:
        total = len(self._merged)
        remaining = sum(
            1 for i in range(self.item_table.rowCount())
            if self.item_table.item(i, 0).checkState() != Qt.Checked
        )
        self.count_label.setText(f"{remaining} of {total} items left to buy")

    # Formats unchecked items as a plain text checklist
    def _plain_text_list(self) -> str:
        lines: list[str] = []
        if self._store:
            lines.append(f"Store: {self._store['name']}")
            if self._store.get("address"):
                lines.append(f"Address: {self._store['address']}")
            lines.append("")
        for i, (qty, unit, name) in enumerate(self._merged):
            if self.item_table.item(i, 0).checkState() == Qt.Checked:
                continue
            parts = (fmt_qty(qty), unit, name)
            lines.append("[ ] " + " ".join(p for p in parts if p))
        return "\n".join(lines)

    # Copies remaining unchecked items to the clipboard
    def _copy_remaining(self) -> None:
        text = self._plain_text_list()
        if not text:
            self.feedback_label.setText("Nothing left to copy.")
            return
        QApplication.clipboard().setText(text)
        self.feedback_label.setText("Copied remaining items to clipboard.")

    # Exports remaining items to a user chosen text file
    def _export_txt(self) -> None:
        text = self._plain_text_list()
        if not text:
            self.feedback_label.setText("Nothing left to save.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save shopping list", "shopping_list.txt", "Text files (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        self.feedback_label.setText(f"Saved to {path}")
