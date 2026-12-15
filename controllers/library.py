from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from app.db import (ALL_FOLDERS, categories as db_categories, create_folder,
                    delete_folder, folder_recipe_count, folders as folder_rows,
                    ingredients_by_recipe, recipes, rename_folder,
                    set_favorite)
from app.nutrition import LABELS, NUTRIENT_KEYS, format_value
from app.recipe_filters import (SIZE_FIELDS, RecipeFilters, apply as apply_filters,
                                build_records)
from app.ui_loader import load_ui
from controllers.filter_dialog import FilterDialog
from widgets.recipe_card import RecipeCard

# Responsive recipe card layout metrics
CARD_MIN_W = 240
GRID_GAP = 12


# Recursively detaches and deletes widgets inside nested grid row layouts
def _clear_layout(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        sub_layout = item.layout()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif sub_layout is not None:
            _clear_layout(sub_layout)


# Manages recipe search, filters, user folders, favorites, and responsive card grid
class LibraryController(QObject):
    # Loads library_view, resolves widgets, and wires search, filter, and folder events
    def __init__(self, dbm_conn, open_recipe: Callable[[int], None],
                 new_recipe: Callable[[], None],
                 folders_changed: Callable[["LibraryController"], None] | None = None,
                 favorite_changed: Callable[["LibraryController"], None] | None = None):
        super().__init__()
        self.db = dbm_conn
        self._open_recipe_cb = open_recipe
        self._folders_changed_cb = folders_changed
        self._favorite_changed_cb = favorite_changed

        self.w: QWidget = load_ui("library_view.ui")
        self.search_box: QLineEdit = self.w.findChild(QLineEdit, "SearchBox")
        self.filters_button: QPushButton = self.w.findChild(QPushButton, "FiltersButton")
        self.filter_summary: QLabel = self.w.findChild(QLabel, "FilterSummaryLabel")
        self.clear_filters_button: QPushButton = self.w.findChild(
            QPushButton, "ClearFiltersButton")
        self.favorites_check: QCheckBox = self.w.findChild(QCheckBox, "FavoritesOnlyCheck")
        self.folder_list: QListWidget = self.w.findChild(QListWidget, "FolderList")
        self.grid_layout: QVBoxLayout = self.w.findChild(QVBoxLayout, "CardGridLayout")
        self.empty_state: QLabel = self.w.findChild(QLabel, "EmptyStateLabel")
        self.card_scroll: QScrollArea = self.w.findChild(QScrollArea, "CardScroll")
        self._viewport: QWidget = self.card_scroll.viewport()

        self.new_folder_button: QPushButton = self.w.findChild(QPushButton, "NewFolderButton")
        self.rename_folder_button: QPushButton = self.w.findChild(
            QPushButton, "RenameFolderButton")
        self.delete_folder_button: QPushButton = self.w.findChild(
            QPushButton, "DeleteFolderButton")

        self._filters = RecipeFilters()
        self._records: list[dict] = []
        self._rows: list = []
        self._cols = 0
        self._force_rebuild = True

        self.empty_state.setParent(None)

        self.search_box.textChanged.connect(lambda _: self.refresh())
        self.filters_button.clicked.connect(self.open_filters)
        self.clear_filters_button.clicked.connect(self.clear_filters)
        self.favorites_check.toggled.connect(lambda _: self.refresh())
        self.folder_list.currentRowChanged.connect(self._folder_changed)
        self.new_folder_button.clicked.connect(self._add_folder)
        self.rename_folder_button.clicked.connect(self._rename_folder)
        self.delete_folder_button.clicked.connect(self._delete_folder)
        new_btn: QPushButton = self.w.findChild(QPushButton, "NewRecipeButton")
        new_btn.clicked.connect(new_recipe)

        self._sync_folder_buttons()
        self._sync_filter_summary()

        self._viewport.installEventFilter(self)

    # Reflows the card grid whenever the scroll viewport changes width
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._viewport and event.type() == QEvent.Resize:
            self._rebuild_grid()
        return super().eventFilter(watched, event)

    # Returns the root library widget
    def widget(self) -> QWidget:
        return self.w

    # Refreshes the grid when the selected folder row changes
    def _folder_changed(self, row: int) -> None:
        self._sync_folder_buttons()
        if row >= 0:
            self.refresh()

    # Enables rename and delete only when a user folder is selected
    def _sync_folder_buttons(self) -> None:
        has_folder = self.selected_folder() is not None
        self.rename_folder_button.setEnabled(has_folder)
        self.delete_folder_button.setEnabled(has_folder)

    # Returns the active user folder name or None for All recipes
    def selected_folder(self) -> str | None:
        item: QListWidgetItem = self.folder_list.currentItem()
        if item is None or item.text() == ALL_FOLDERS:
            return None
        return item.text()

    # Returns the active folder name including All recipes
    def current_folder(self) -> str:
        return self.selected_folder() or ALL_FOLDERS

    # Reloads folders and recipes from SQLite, applies filters, and rebuilds cards
    def refresh(self, folders: list[str] | None = None) -> None:
        if folders is not None:
            self.folder_list.blockSignals(True)
            keep = self.current_folder()
            self.folder_list.clear()
            self.folder_list.addItems(folders)
            target = None
            if keep and keep != ALL_FOLDERS:
                matches = self.folder_list.findItems(keep, Qt.MatchExactly)
                target = matches[0] if matches else None
            if target is not None:
                self.folder_list.setCurrentItem(target)
            else:
                self.folder_list.setCurrentRow(0)
            self.folder_list.blockSignals(False)
            self._sync_folder_buttons()

        rows = recipes(
            self.db,
            query=self.search_box.text().strip(),
            folder=self.current_folder(),
            favorites_only=self.favorites_check.isChecked(),
        )
        self._records = build_records(
            rows, ingredients_by_recipe(self.db, (r["id"] for r in rows)))
        self._rows = apply_filters(self._records, self._filters)
        self._sync_filter_summary()
        self._force_rebuild = True
        self._rebuild_grid()

    # Returns distinct recipe categories for the filter popup
    def categories(self) -> list[str]:
        return db_categories(self.db)

    # Opens the modal Filters dialog and applies accepted changes
    def open_filters(self) -> None:
        dialog = FilterDialog(
            self.w, self._filters, self.categories(),
            lambda flt: len(apply_filters(self._records, flt)))
        if dialog.exec() == QDialog.Accepted:
            self.set_filters(dialog.filters())

    # Stores active filters and reloads the card grid
    def set_filters(self, filters: RecipeFilters) -> None:
        self._filters = filters
        self.refresh()

    # Resets all filters and sorting to defaults
    def clear_filters(self) -> None:
        self.set_filters(RecipeFilters())

    # Updates toolbar filter badge, sort summary text, and Clear button visibility
    def _sync_filter_summary(self) -> None:
        n = self._filters.active_count()
        self.filters_button.setText(f"Filters ({n})" if n else "Filters")
        parts = [self._filters.sort_label()]
        if n:
            shown = len(self._rows)
            parts.append(f"{n} filter{'s' if n != 1 else ''} · "
                         f"{shown} of {len(self._records)} recipes")
        self.filter_summary.setText(" · ".join(parts))
        self.clear_filters_button.setVisible(
            bool(n) or not self._filters.is_default_sort())

    # Lays out RecipeCard tiles across as many columns as fit in the viewport
    def _rebuild_grid(self) -> None:
        visible_w = max(0, self._viewport.width())
        cols = int(max(1, (visible_w + GRID_GAP) // (CARD_MIN_W + GRID_GAP)))
        if not self._force_rebuild and cols == self._cols:
            return
        self._cols = cols
        self._force_rebuild = False

        self.empty_state.setParent(None)
        _clear_layout(self.grid_layout)

        rows = self._rows
        if not rows:
            self.grid_layout.addWidget(self.empty_state)
            return

        row = QHBoxLayout()
        self.grid_layout.addLayout(row)
        for i, r in enumerate(rows):
            if i and i % cols == 0:
                row = QHBoxLayout()
                self.grid_layout.addLayout(row)
            meta = (f"{r['category']} · prep {r['prep_minutes']} min · "
                    f"cook {r['cook_minutes']} min")
            extra = self._sort_value(r)
            if extra:
                meta += f" · {extra}"
            card = RecipeCard(
                r["id"], r["title"], meta,
                category=r["category"] or (r["folder_name"] or ""),
                rating=r["rating"], favorite=bool(r["favorite"]))
            card.openRequested.connect(self._open_recipe_cb)
            card.favoriteToggled.connect(self._toggle_favorite)
            row.addWidget(card, stretch=1)
        self.grid_layout.addStretch()

    # Formats an extra metadata snippet for the active sort metric
    def _sort_value(self, rec: dict) -> str:
        key = self._filters.sort_key
        if key in NUTRIENT_KEYS:
            text = format_value(key, rec[key])
            return text if key == "calories" else f"{text} {LABELS[key][0].lower()}"
        if key == "total_minutes":
            return f"{rec[key]} min total"
        if key in SIZE_FIELDS:
            return f"{rec[key]} {SIZE_FIELDS[key][0].lower()}"
        return ""

    # Refreshes folders after add, rename, or delete and notifies listeners
    def _folders_mutated(self, select: str | None) -> None:
        self.refresh(folders=folder_rows(self.db))
        if select is not None:
            matches = self.folder_list.findItems(select, Qt.MatchExactly)
            if matches:
                self.folder_list.setCurrentItem(matches[0])
        self._sync_folder_buttons()
        if self._folders_changed_cb is not None:
            self._folders_changed_cb(self)

    # Prompts for a folder name and creates it in SQLite
    def _add_folder(self) -> None:
        name, ok = QInputDialog.getText(self.w, "New folder", "Folder name:")
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        try:
            create_folder(self.db, name)
        except ValueError as exc:
            QMessageBox.warning(self.w, "Can't add folder", str(exc))
            return
        self._folders_mutated(select=name)

    # Prompts to rename the selected user folder
    def _rename_folder(self) -> None:
        current = self.selected_folder()
        if current is None:
            QMessageBox.information(self.w, "Rename folder",
                                    "Select a folder first.")
            return
        name, ok = QInputDialog.getText(self.w, "Rename folder",
                                        "New folder name:", text=current)
        if not ok:
            return
        name = name.strip()
        if not name or name == current:
            return
        try:
            rename_folder(self.db, current, name)
        except ValueError as exc:
            QMessageBox.warning(self.w, "Can't rename folder", str(exc))
            return
        self._folders_mutated(select=name)

    # Confirms and deletes the selected user folder
    def _delete_folder(self) -> None:
        current = self.selected_folder()
        if current is None:
            QMessageBox.information(self.w, "Delete folder",
                                    "Select a folder first.")
            return
        count = folder_recipe_count(self.db, current)
        detail = ("Its recipes stay in the library without a folder."
                  if count else "The folder is empty.")
        answer = QMessageBox.question(
            self.w, "Delete folder",
            f'Delete the folder "{current}"?\n\n{detail}',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        delete_folder(self.db, current)
        self._folders_mutated(select=None)

    # Persists a recipe card star toggle and updates open library views
    def _toggle_favorite(self, recipe_id: int, favorite: bool) -> None:
        set_favorite(self.db, recipe_id, favorite)
        if self.favorites_check.isChecked() and not favorite:
            QTimer.singleShot(0, self.refresh)
        if self._favorite_changed_cb is not None:
            self._favorite_changed_cb(self)
