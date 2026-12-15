from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QWidget)


# Servings stepper widget that emits scaleChanged when adjusted
class ServingScaler(QWidget):
    servingsChanged = Signal(int)
    scaleChanged = Signal(float)

    # Builds minus button, servings count label, and plus button
    def __init__(self, parent=None):
        super().__init__(parent)
        self._base = 4
        self._servings = 4

        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.minus_button = QPushButton("\u2212", objectName="ScaleMinus")
        self.plus_button = QPushButton("+", objectName="ScalePlus")
        for b in (self.minus_button, self.plus_button):
            b.setFixedSize(34, 34)
        self.value_label = QLabel(str(self._servings), objectName="ScaleValueLabel")
        self.value_label.setAlignment(Qt.AlignCenter)
        self.value_label.setFixedWidth(32)

        layout.addWidget(self.minus_button)
        layout.addWidget(self.value_label)
        layout.addWidget(self.plus_button)

        self.minus_button.clicked.connect(lambda: self.setServings(self._servings - 1))
        self.plus_button.clicked.connect(lambda: self.setServings(self._servings + 1))

    # Returns the active serving count
    def servings(self) -> int:
        return self._servings

    # Clamps servings, updates the label, and emits scale signals
    def setServings(self, value: int) -> None:
        new_value = max(1, min(int(value), 99))
        if new_value == self._servings:
            return
        self._servings = new_value
        self.value_label.setText(str(new_value))
        self.servingsChanged.emit(new_value)
        self.scaleChanged.emit(new_value / max(1, self._base))

    # Sets the recipe base serving count used for multiplier math
    def setBase(self, base: int) -> None:
        self._base = max(1, int(base))

    # Returns the recipe base serving count
    def base(self) -> int:
        return self._base

    # Resets base and current servings together and emits scaleChanged
    def reset(self, base: int) -> None:
        self.setBase(base)
        self._servings = -1
        self.setServings(base)