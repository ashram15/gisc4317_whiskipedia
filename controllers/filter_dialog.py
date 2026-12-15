from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QLabel,
                               QLineEdit, QPushButton, QWidget)

from app.recipe_filters import (NUTRITION_FIELDS, SIZE_FIELDS, SORT_FIELDS,
                                TIME_FIELDS, RecipeFilters)
from app.ui_loader import load_ui
from widgets.range_stepper import RangeStepper

# Upper bounds and stepper increments per filterable field
_LIMITS = {
    "prep_minutes": 1440, "cook_minutes": 1440, "total_minutes": 2880,
    "step_count": 200, "ingredient_count": 200, "base_servings": 200,
    "calories": 5000, "cholesterol_mg": 5000, "sodium_mg": 20000,
}
_DEFAULT_LIMIT = 1000
_STEPS = {
    "prep_minutes": 5, "cook_minutes": 5, "total_minutes": 5,
    "calories": 50, "cholesterol_mg": 25, "sodium_mg": 100,
}


# Builds one min to max RangeStepper row inside a filter grid
class _RangeRow:

    # Creates min and max steppers and places them on the given grid row
    def __init__(self, grid: QGridLayout, row: int, key: str, label: str,
                 unit: str, on_change: Callable[[], None]):
        self.key = key
        top = _LIMITS.get(key, _DEFAULT_LIMIT)
        step = _STEPS.get(key, 1)
        self.lo = RangeStepper(maximum=top, step=step)
        self.hi = RangeStepper(maximum=top, step=step)
        self.lo.setObjectName(f"Min_{key}")
        self.hi.setObjectName(f"Max_{key}")
        self.lo.edit.setToolTip(f"Lowest {label.lower()} (blank = any)")
        self.hi.edit.setToolTip(f"Highest {label.lower()} (blank = any)")
        for box in (self.lo, self.hi):
            box.valueChanged.connect(lambda _v: on_change())

        name = QLabel(label)
        name.setObjectName("FilterRowLabel")
        dash = QLabel("to")
        dash.setObjectName("FilterRowDash")
        unit_label = QLabel(unit)
        unit_label.setObjectName("FilterRowDash")
        unit_label.setMinimumWidth(30)
        grid.addWidget(name, row, 0)
        grid.addWidget(self.lo, row, 1)
        grid.addWidget(dash, row, 2)
        grid.addWidget(self.hi, row, 3)
        grid.addWidget(unit_label, row, 4)
        grid.setColumnStretch(0, 1)

    # Returns the current minimum and maximum bounds
    def value(self) -> tuple[float | None, float | None]:
        return self.lo.value(), self.hi.value()

    # Sets both stepper bounds
    def set_value(self, lo, hi) -> None:
        self.lo.setValue(lo)
        self.hi.setValue(hi)


# Modal popup for library sort order, range bounds, ingredients, and category
class FilterDialog:
    # Loads filter_dialog and wires range rows and live result counting
    def __init__(self, parent: QWidget | None, current: RecipeFilters,
                 categories: list[str], count_fn: Callable[[RecipeFilters], int]):
        self.dlg: QDialog = load_ui("filter_dialog.ui", parent)
        self.dlg.setModal(True)
        self._count_fn = count_fn
        self._loading = True

        f = self.dlg.findChild
        self.sort_field: QComboBox = f(QComboBox, "SortFieldCombo")
        self.sort_order: QComboBox = f(QComboBox, "SortOrderCombo")
        self.include_edit: QLineEdit = f(QLineEdit, "IncludeEdit")
        self.exclude_edit: QLineEdit = f(QLineEdit, "ExcludeEdit")
        self.category_combo: QComboBox = f(QComboBox, "CategoryCombo")
        self.apply_button: QPushButton = f(QPushButton, "ApplyFiltersButton")
        reset_button: QPushButton = f(QPushButton, "ResetFiltersButton")
        cancel_button: QPushButton = f(QPushButton, "CancelFiltersButton")

        for key, (label, *_orders) in SORT_FIELDS.items():
            self.sort_field.addItem(label, key)
        self.sort_field.currentIndexChanged.connect(self._sort_field_changed)
        self.sort_order.currentIndexChanged.connect(lambda _i: self._changed())

        self.rows: dict[str, _RangeRow] = {}
        for grid_name, fields in (("TimeGrid", TIME_FIELDS), ("SizeGrid", SIZE_FIELDS),
                                  ("NutritionFilterGrid", NUTRITION_FIELDS)):
            grid: QGridLayout = f(QGridLayout, grid_name)
            for i, (key, (label, unit)) in enumerate(fields.items()):
                self.rows[key] = _RangeRow(grid, i, key, label, unit, self._changed)

        self.category_combo.addItem("Any category", "")
        for cat in categories:
            self.category_combo.addItem(cat, cat)
        self.category_combo.currentIndexChanged.connect(lambda _i: self._changed())
        self.include_edit.textChanged.connect(lambda _t: self._changed())
        self.exclude_edit.textChanged.connect(lambda _t: self._changed())

        reset_button.clicked.connect(lambda: self.set_filters(RecipeFilters()))
        cancel_button.clicked.connect(self.dlg.reject)
        self.apply_button.clicked.connect(self.dlg.accept)

        self.set_filters(current)

    # Populates all controls from a RecipeFilters snapshot
    def set_filters(self, flt: RecipeFilters) -> None:
        self._loading = True
        idx = self.sort_field.findData(flt.sort_key)
        self.sort_field.setCurrentIndex(max(0, idx))
        self._fill_orders()
        self.sort_order.setCurrentIndex(1 if flt.descending else 0)
        for key, row in self.rows.items():
            row.set_value(*flt.ranges.get(key, (None, None)))
        cat = self.category_combo.findData(flt.category)
        if cat < 0 and flt.category:
            self.category_combo.addItem(flt.category, flt.category)
            cat = self.category_combo.count() - 1
        self.category_combo.setCurrentIndex(max(0, cat))
        self.include_edit.setText(flt.include)
        self.exclude_edit.setText(flt.exclude)
        self._loading = False
        self._changed()

    # Collects all active control states into a RecipeFilters object
    def filters(self) -> RecipeFilters:
        ranges = {}
        for key, row in self.rows.items():
            lo, hi = row.value()
            if lo is not None or hi is not None:
                ranges[key] = (lo, hi)
        return RecipeFilters(
            ranges=ranges,
            category=self.category_combo.currentData() or "",
            include=self.include_edit.text().strip(),
            exclude=self.exclude_edit.text().strip(),
            sort_key=self.sort_field.currentData() or "created",
            descending=self.sort_order.currentIndex() == 1,
        )

    # Updates the sort direction labels for the chosen sort field
    def _fill_orders(self) -> None:
        key = self.sort_field.currentData() or "created"
        _label, asc, desc = SORT_FIELDS[key]
        keep = self.sort_order.currentIndex()
        self.sort_order.blockSignals(True)
        self.sort_order.clear()
        self.sort_order.addItems([asc, desc])
        self.sort_order.setCurrentIndex(keep if keep in (0, 1) else 1)
        self.sort_order.blockSignals(False)

    # Refreshes sort order labels and recomputes matches when sort field changes
    def _sort_field_changed(self, _index: int) -> None:
        self._fill_orders()
        self._changed()

    # Flags invalid ranges and updates the live recipe count on the apply button
    def _changed(self) -> None:
        if self._loading:
            return
        flt = self.filters()
        for row in self.rows.values():
            lo, hi = row.value()
            bad = lo is not None and hi is not None and lo > hi
            row.hi.setInvalid(bad)
        n = self._count_fn(flt)
        self.apply_button.setText(f"Show {n} recipe{'' if n == 1 else 's'}")

    # Runs the filter dialog modally
    def exec(self) -> int:
        return self.dlg.exec()
