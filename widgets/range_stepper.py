from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

# Placeholder text for an unbounded range limit
ANY = "Any"


# Numeric min or max stepper input used in the library filter dialog
class RangeStepper(QWidget):
    valueChanged = Signal(object)

    # Builds minus button, integer input, and plus button
    def __init__(self, parent=None, maximum: int = 1000, step: int = 1):
        super().__init__(parent)
        self._max = maximum
        self._step = max(1, step)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.minus_button = QPushButton("−", objectName="RangeMinus")
        self.plus_button = QPushButton("+", objectName="RangePlus")
        for b in (self.minus_button, self.plus_button):
            b.setFixedSize(30, 30)
            b.setFocusPolicy(Qt.NoFocus)
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(400)
            b.setAutoRepeatInterval(60)

        self.edit = QLineEdit(objectName="RangeValue")
        self.edit.setPlaceholderText(ANY)
        self.edit.setAlignment(Qt.AlignCenter)
        self.edit.setValidator(QIntValidator(0, maximum, self.edit))
        self.edit.setFixedWidth(64)
        self.edit.setFixedHeight(30)

        layout.addWidget(self.minus_button)
        layout.addWidget(self.edit)
        layout.addWidget(self.plus_button)

        self.minus_button.clicked.connect(self.step_down)
        self.plus_button.clicked.connect(self.step_up)
        self.edit.textChanged.connect(lambda _t: self.valueChanged.emit(self.value()))

    # Returns the parsed integer bound or None when blank
    def value(self) -> int | None:
        text = self.edit.text().strip()
        return int(text) if text.isdigit() else None

    # Sets and clamps the displayed value
    def setValue(self, value) -> None:
        text = "" if value is None else str(max(0, min(int(value), self._max)))
        if text != self.edit.text():
            self.edit.setText(text)

    # Increments the value by one configured step
    def step_up(self) -> None:
        v = self.value()
        self.setValue(self._step if v is None else min(self._max, v + self._step))

    # Decrements the value or clears it back to Any from zero
    def step_down(self) -> None:
        v = self.value()
        if v is None:
            return
        self.setValue(None if v == 0 else max(0, v - self._step))

    # Updates the invalid QSS property and repolishes the input
    def setInvalid(self, invalid: bool) -> None:
        if bool(self.edit.property("invalid")) == invalid:
            return
        self.edit.setProperty("invalid", invalid)
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)
