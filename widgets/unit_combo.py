from __future__ import annotations

from PySide6.QtCore import QEvent, QStringListModel, Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QListView

from app.palette import ACCENT, BG_CARD, BORDER_INPUT, ON_ACCENT, TEXT
from app.unit_converter import COOKING_UNITS


# Typable unit dropdown that lists all units on click and filters while typing
class UnitComboBox(QComboBox):
    # Configures editable dropdown items and substring completer
    def __init__(self, parent=None, units: tuple[str, ...] = COOKING_UNITS):
        super().__init__(parent)
        self._units = list(units)
        self.setObjectName("UnitCombo")
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumWidth(96)
        self.setMaximumWidth(116)
        self.addItems(self._units)
        self.setCurrentIndex(0)

        # Install click filter on the embedded line edit
        edit = self.lineEdit()
        if edit is not None:
            edit.setPlaceholderText("unit")
            edit.installEventFilter(self)

        # Substring completer for live filtering while typing
        model = QStringListModel([u for u in self._units if u], self)
        completer = QCompleter(model, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)

        # Dark theme styling for the completer popup list
        popup = QListView()
        popup.setStyleSheet(
            f"QListView {{ background: {BG_CARD}; color: {TEXT}; "
            f"border: 1px solid {BORDER_INPUT}; outline: 0; font-size: 12px; }}"
            f"QListView::item {{ padding: 5px 8px; }}"
            f"QListView::item:selected {{ background: {ACCENT}; color: {ON_ACCENT}; font-weight: 600; }}"
        )
        completer.setPopup(popup)
        self.setCompleter(completer)

    # Opens the full or filtered popup when clicking the text field
    def eventFilter(self, watched, event) -> bool:
        if watched is self.lineEdit() and event.type() == QEvent.MouseButtonRelease:
            text = self.currentText().strip()
            if not text:
                self.showPopup()
            else:
                comp = self.completer()
                if comp is not None:
                    comp.setCompletionPrefix(text)
                    comp.complete()
        return super().eventFilter(watched, event)

    # Sets the unit text while preserving custom units
    def set_unit(self, unit: str) -> None:
        cleaned = str(unit or "").strip()
        index = self.findText(cleaned, Qt.MatchFixedString)
        if index >= 0:
            self.setCurrentIndex(index)
        else:
            self.setEditText(cleaned)

    # Returns the trimmed unit text
    def unit_text(self) -> str:
        return self.currentText().strip()
