from __future__ import annotations

import math
from html import escape as html_escape
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QLabel, QListWidget,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QTextBrowser, QWidget)

from app import db as dbm
from app.nutrition import (LABELS, NUTRIENT_KEYS, effective_nutrition,
                           format_value)
from app.palette import ACCENT, TEXT
from app.ui_loader import load_ui
from app.unit_converter import convert_unit

# Maps nutrient keys to label names in recipe_view ui
_VALUE_LABELS = {k: f"{LABELS[k][0]}Value" for k in NUTRIENT_KEYS}

# Common fractions shown as glyphs
_FRAC = ((0.25, "¼"), (0.50, "½"), (0.75, "¾"))

# Metric units stay in decimal form
_METRIC_UNITS = {"ml", "l", "g", "kg", "cm"}

# Cook mode font size and scroll timing
COOK_FONT_PX = 42
AUTO_SCROLL_HOLD_MS = 7000
AUTO_SCROLL_TICK_MS = 50
AUTO_SCROLL_WPM = 100.0


# Formats a quantity using fractions for imperial units
def fmt_qty(x: float, unit: str = "") -> str:
    if x <= 0:
        return ""
    if str(unit or "").strip().lower() not in _METRIC_UNITS:
        whole = int(math.floor(x + 1e-9))
        frac = x - whole
        for v, s in _FRAC:
            if abs(frac - v) < 0.04:
                return s if whole == 0 else f"{whole} {s}"
    text = f"{x:.2f}".rstrip("0").rstrip(".")
    return text


# Extracts a short site host from a URL
def _host(url: str) -> str:
    if not url:
        return "manually entered"
    text = url.split("//")[-1]
    if text.startswith("www."):
        text = text[4:]
    return text.split("/")[0]


# Manages the recipe view, scaling, unit conversion, and cook mode
class RecipeController:
    # Loads the recipe form and connects controls
    def __init__(self, dbm_conn, back: Callable[[], None],
                 edit: Callable[[int], None]):
        self.db = dbm_conn
        self._back_cb = back
        self._edit_cb = edit

        # Active recipe state reset on each load
        self._rid: int | None = None
        self._data: dict | None = None
        self._base_qty: list[float] = []
        self._base_units: list[str] = []
        self._base_nutrition: dict[str, float] = {}
        self._unit_system: str | None = None
        self._steps: list[str] = []

        # Child widgets from recipe_view ui
        self.w: QWidget = load_ui("recipe_view.ui")
        self.title_label: QLabel = self.w.findChild(QLabel, "RecipeTitleLabel")
        self.meta_label: QLabel = self.w.findChild(QLabel, "RecipeMetaLabel")
        from widgets.serving_scaler import ServingScaler
        self.scaler: ServingScaler = self.w.findChild(ServingScaler, "ServingScalerWidget")
        self.scale_hint: QLabel = self.w.findChild(QLabel, "ScaleHintLabel")
        self.unit_combo: QComboBox = self.w.findChild(QComboBox, "UnitSystemCombo")
        self.quick_convert_btn: QPushButton = self.w.findChild(QPushButton, "QuickConvertButton")
        self.table: QTableWidget = self.w.findChild(QTableWidget, "IngredientTable")
        header = self.table.horizontalHeader()
        if header is not None:
            header.setStretchLastSection(True)
            header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.steps_list: QListWidget = self.w.findChild(QListWidget, "StepList")
        self.nutrition_values: dict[str, QLabel] = {
            k: self.w.findChild(QLabel, name) for k, name in _VALUE_LABELS.items()}
        self.nutrition_note: QLabel = self.w.findChild(QLabel, "NutritionNoteLabel")
        self.source_link: QLabel = self.w.findChild(QLabel, "SourceLinkLabel")

        # Button and scaler signals
        back_btn: QPushButton = self.w.findChild(QPushButton, "BackButton")
        back_btn.clicked.connect(self._back_cb)
        edit_btn: QPushButton = self.w.findChild(QPushButton, "EditRecipeButton")
        edit_btn.clicked.connect(self._request_edit)
        cook_btn: QPushButton = self.w.findChild(QPushButton, "CookModeButton")
        cook_btn.clicked.connect(self.open_cook_mode)
        self.scaler.scaleChanged.connect(self._rescale)
        self.quick_convert_btn.clicked.connect(self._quick_convert)

    # Returns the root widget
    def widget(self):
        return self.w

    # Resolves stored or estimated nutrition for a recipe
    @staticmethod
    def _nutrition_for(data: dict) -> tuple[dict, set[str]]:
        ingredients = [(i["quantity"], i.get("unit") or "", i["item"])
                       for i in data.get("ingredients", [])]
        return effective_nutrition(data.get("nutrition") or {}, ingredients,
                                   data.get("base_servings") or 1)

    # Opens the editor for the active recipe
    def _request_edit(self) -> None:
        if self._rid is not None:
            self._edit_cb(self._rid)

    # Returns the current serving multiplier
    def _current_multiplier(self) -> float:
        if not self._data:
            return 1.0
        return self.scaler.servings() / max(1, int(self._data["base_servings"] or 1))

    # Loads a recipe from the database and resets temporary state
    def load(self, rid: int) -> None:
        data = dbm.get_recipe(self.db, rid)
        if data is None:
            return
        self._rid = rid
        self._data = data
        self._unit_system = None
        if self.unit_combo is not None:
            self.unit_combo.setCurrentIndex(0)

        # Header title, metadata, and base servings
        self.title_label.setText(data["title"])
        self.meta_label.setText(
            f"{_host(data.get('source_url', ''))} · "
            f"prep {data['prep_minutes']} min + cook {data['cook_minutes']} min · "
            f"{data.get('folder') or 'No folder'}")
        self.scale_hint.setText(f"recipe base: {data['base_servings']} servings")
        self.scaler.reset(data["base_servings"])

        # Base nutrition and estimate disclaimer
        nut, estimated = self._nutrition_for(data)
        self._base_nutrition = dict(nut)
        if estimated >= set(NUTRIENT_KEYS):
            note = "Disclaimer: these are estimated values"
        elif estimated:
            names = ", ".join(LABELS[k][0].lower() for k in NUTRIENT_KEYS
                              if k in estimated)
            note = f"Disclaimer: {names} estimated from the ingredients"
        else:
            note = ""
        self.nutrition_note.setText(note)
        self.nutrition_note.setVisible(bool(note))

        # Escaped source link
        url = data.get("source_url", "")
        if url:
            self.source_link.setText(
                f'<a href="{html_escape(url, quote=True)}" style="color: {ACCENT};">'
                f'{html_escape(url)}</a>')
        else:
            self.source_link.setText("no source URL")

        # Ingredient rows in the table
        self._base_qty = [float(ing["quantity"] or 0) for ing in data["ingredients"]]
        self._base_units = [str(ing.get("unit") or "").strip() for ing in data["ingredients"]]
        self.table.setRowCount(len(data["ingredients"]))
        for i, ing in enumerate(data["ingredients"]):
            qty_item = QTableWidgetItem()
            unit_item = QTableWidgetItem(self._base_units[i])
            item_item = QTableWidgetItem(ing["item"])
            for col, it in enumerate((qty_item, unit_item, item_item)):
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, col, it)

        # Numbered steps list
        self._steps = list(data["steps"])
        self.steps_list.clear()
        for i, step in enumerate(self._steps, start=1):
            self.steps_list.addItem(f"{i}.  {step}")

        self._rescale(self._current_multiplier())

    # Returns scaled and converted values for one ingredient row
    def _effective_ingredient(self, index: int, mult: float) -> tuple[float, str, str]:
        qty = self._base_qty[index] * mult
        unit = self._base_units[index]
        item = (self._data["ingredients"][index].get("item") or "").strip()
        if self._unit_system in ("imperial", "metric"):
            qty, unit = convert_unit(qty, unit, self._unit_system)
        return qty, unit, item

    # Applies temporary imperial or metric conversion
    def _quick_convert(self) -> None:
        if not self._data or self.unit_combo is None:
            return
        self._unit_system = self.unit_combo.currentText().strip().lower()
        self._rescale(self._current_multiplier())

    # Scales cached nutrition values by the serving multiplier
    def _scaled_nutrition(self, mult: float | None = None) -> dict[str, float]:
        factor = self._current_multiplier() if mult is None else mult
        return {key: float(self._base_nutrition.get(key) or 0.0) * factor
                for key in NUTRIENT_KEYS}

    # Updates displayed ingredients and nutrition values
    def _rescale(self, mult: float) -> None:
        if not self._data:
            return
        for i in range(len(self._base_qty)):
            qty, unit, _item = self._effective_ingredient(i, mult)
            self.table.item(i, 0).setText(fmt_qty(qty, unit))
            self.table.item(i, 1).setText(unit)

        scaled_nut = self._scaled_nutrition(mult)
        for key, label in self.nutrition_values.items():
            label.setText(format_value(key, scaled_nut[key]))

    # Builds scaled ingredient lines for cook mode
    def _scaled_ingredients(self) -> list[str]:
        if not self._data:
            return []
        mult = self._current_multiplier()
        lines: list[str] = []
        for i in range(len(self._base_qty)):
            qty, unit, item = self._effective_ingredient(i, mult)
            parts = (fmt_qty(qty, unit), unit, item)
            lines.append(" ".join(part for part in parts if part).strip())
        return lines

    # Opens cook mode with the current servings, units, and nutrition
    def open_cook_mode(self) -> None:
        if not self._data:
            return
        dialog: QDialog = load_ui("cook_mode_dialog.ui")
        controller = _CookModeController(
            dialog,
            self._data["title"],
            self._steps,
            self._scaled_ingredients(),
            self.scaler.servings(),
            nutrition=self._scaled_nutrition(),
        )
        # Keeps the controller alive for the dialog lifetime
        dialog._cook_controller = controller
        dialog.setModal(True)
        dialog.showMaximized()
        dialog.exec()


# Scrolls an overflowing cook mode pane at 100 WPM with pauses at top and bottom
class _CookAutoScroller(QObject):
    # Sets up pause and scroll timers and watches scrollbar signals
    def __init__(self, view: QTextBrowser, parent: QObject | None = None):
        super().__init__(parent)
        self.view = view
        self._state = "IDLE"
        # Tracks fractional scroll progress across ticks
        self._pos = 0.0
        self._internal_scroll = False

        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.setInterval(AUTO_SCROLL_HOLD_MS)
        self._hold_timer.timeout.connect(self._on_hold_timeout)

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(AUTO_SCROLL_TICK_MS)
        self._scroll_timer.timeout.connect(self._on_tick)

        bar = self.view.verticalScrollBar()
        bar.rangeChanged.connect(self._on_range_changed)
        bar.valueChanged.connect(self._on_value_changed)

    # Runs the initial overflow check after layout settles
    def start(self) -> None:
        QTimer.singleShot(0, self.evaluate)

    # Stops all timers and resets to idle
    def stop(self) -> None:
        self._hold_timer.stop()
        self._scroll_timer.stop()
        self._state = "IDLE"

    # Starts the scroll cycle when content overflows vertically
    def evaluate(self) -> None:
        bar = self.view.verticalScrollBar()
        if bar.maximum() <= 0:
            self.stop()
            return
        if self._state == "IDLE":
            self._enter_top_hold()

    # Restarts or stops scrolling when viewport bounds change
    def _on_range_changed(self, _minimum: int, maximum: int) -> None:
        if maximum <= 0:
            self.stop()
        elif self._state == "IDLE":
            self._enter_top_hold()

    # Syncs position when the user scrolls manually
    def _on_value_changed(self, value: int) -> None:
        if not self._internal_scroll:
            self._pos = float(value)

    # Sets scrollbar value without treating it as manual input
    def _set_scroll(self, value: int) -> None:
        bar = self.view.verticalScrollBar()
        self._internal_scroll = True
        try:
            bar.setValue(value)
        finally:
            self._internal_scroll = False

    # Resets to the top and starts the top pause timer
    def _enter_top_hold(self) -> None:
        self._scroll_timer.stop()
        self._pos = 0.0
        self._set_scroll(0)
        self._state = "TOP_HOLD"
        self._hold_timer.start(AUTO_SCROLL_HOLD_MS)

    # Clamps at the bottom and starts the bottom pause timer
    def _enter_bottom_hold(self) -> None:
        self._scroll_timer.stop()
        bar = self.view.verticalScrollBar()
        self._pos = float(bar.maximum())
        self._set_scroll(bar.maximum())
        self._state = "BOTTOM_HOLD"
        self._hold_timer.start(AUTO_SCROLL_HOLD_MS)

    # Computes scroll speed in pixels per second from word count and height
    def pixels_per_second(self) -> float:
        words = max(1, len(self.view.toPlainText().split()))
        doc_height = max(1.0, float(self.view.document().size().height()))
        reading_seconds = (words / AUTO_SCROLL_WPM) * 60.0
        return max(6.0, doc_height / max(1.0, reading_seconds))

    # Advances state after a top or bottom pause completes
    def _on_hold_timeout(self) -> None:
        bar = self.view.verticalScrollBar()
        if bar.maximum() <= 0:
            self.stop()
            return
        if self._state == "TOP_HOLD":
            self._state = "SCROLLING"
            self._pos = float(bar.value())
            self._scroll_timer.start(AUTO_SCROLL_TICK_MS)
        elif self._state == "BOTTOM_HOLD":
            self._enter_top_hold()

    # Advances the scroll position on each tick until reaching the bottom
    def _on_tick(self) -> None:
        bar = self.view.verticalScrollBar()
        if bar.maximum() <= 0:
            self.stop()
            return
        step = self.pixels_per_second() * (AUTO_SCROLL_TICK_MS / 1000.0)
        self._pos += step
        if self._pos >= bar.maximum():
            self._enter_bottom_hold()
            return
        self._set_scroll(int(self._pos))


# Populates the cook mode dialog and runs scrollers for both panes
class _CookModeController:
    # Binds cook mode labels, renders HTML views, and starts scrollers
    def __init__(self, dialog: QDialog, title: str, steps: list[str],
                 ingredients: list[str] | None = None, servings: int | None = None,
                 nutrition: dict[str, float] | None = None):
        self.dlg = dialog
        self.title = title
        self.steps = steps or ["(this recipe has no steps yet)"]
        self.ingredients = ingredients or ["(no ingredients listed)"]
        self.nutrition = dict(nutrition or {})

        # Header title and servings label
        self.dlg.findChild(QLabel, "CookTitleLabel").setText(title)
        if servings is not None:
            self.dlg.findChild(QLabel, "CookServingsLabel").setText(
                f"{servings} servings")

        # Scaled nutrition strip
        self.nutrition_bar: QWidget | None = self.dlg.findChild(QWidget, "CookNutritionBar")
        self.nutrition_label: QLabel | None = self.dlg.findChild(QLabel, "CookNutritionLabel")
        if self.nutrition_label is not None:
            if self.nutrition:
                parts = [
                    f"{LABELS[k][0]}: {format_value(k, self.nutrition[k])}"
                    for k in NUTRIENT_KEYS if k in self.nutrition
                ]
                self.nutrition_label.setText("   ·   ".join(parts))
                if self.nutrition_bar is not None:
                    self.nutrition_bar.setVisible(True)
            elif self.nutrition_bar is not None:
                self.nutrition_bar.setVisible(False)

        # Ingredients and method panes
        self.ingredient_view: QTextBrowser = self.dlg.findChild(
            QTextBrowser, "CookIngredientsView")
        self.step_view: QTextBrowser = self.dlg.findChild(
            QTextBrowser, "CookStepsView")
        for view in (self.ingredient_view, self.step_view):
            view.setOpenExternalLinks(False)
            view.document().setDocumentMargin(8)
        exit_btn: QPushButton = self.dlg.findChild(QPushButton, "ExitCookModeButton")
        exit_btn.clicked.connect(self.dlg.accept)

        self._render()

        # Pane scrollers stopped on close
        self.ingredient_scroller = _CookAutoScroller(self.ingredient_view, self.dlg)
        self.step_scroller = _CookAutoScroller(self.step_view, self.dlg)
        self.dlg.finished.connect(self._stop_scrollers)
        self.ingredient_scroller.start()
        self.step_scroller.start()

    # Stops both pane scrollers
    def _stop_scrollers(self) -> None:
        self.ingredient_scroller.stop()
        self.step_scroller.stop()

    # Wraps list HTML with large print cook mode styles
    @staticmethod
    def _document(body: str) -> str:
        return (
            "<html><head><style>"
            'body { font-family: "Segoe UI", "Noto Sans", sans-serif;'
            f" font-size: {COOK_FONT_PX}px; line-height: 1.25; color: {TEXT}; margin: 0; }}"
            " ul, ol { margin: 0; padding-left: 48px; }"
            " li { margin-bottom: 18px; }"
            "</style></head><body>" + body + "</body></html>"
        )

    # Renders escaped ingredients and steps into the browsers
    def _render(self) -> None:
        ingredients = "".join(
            f"<li>{html_escape(line)}</li>" for line in self.ingredients)
        steps = "".join(
            f"<li>{html_escape(step)}</li>" for step in self.steps)
        self.ingredient_view.setHtml(self._document(f"<ul>{ingredients}</ul>"))
        self.step_view.setHtml(self._document(f"<ol>{steps}</ol>"))
