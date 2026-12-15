from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)


# Clickable library recipe tile with favorite star toggle
class RecipeCard(QFrame):
    openRequested = Signal(int)
    favoriteToggled = Signal(int, bool)

    # Builds the card title, favorite star button, and metadata subtitle
    def __init__(self, recipe_id: int, title: str, meta: str,
                 category: str = "", rating: int = 0, favorite: bool = False, parent=None):
        super().__init__(parent)
        self._recipe_id = recipe_id
        self._favorite = bool(favorite)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(240)
        self.setFixedHeight(150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 12, 12)
        layout.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_label = QLabel(title, objectName="CardTitle")
        title_label.setWordWrap(True)
        title_row.addWidget(title_label, stretch=1)

        self.favorite_button = QPushButton(self)
        self.favorite_button.setObjectName("CardFavButton")
        self.favorite_button.setCheckable(True)
        self.favorite_button.setChecked(self._favorite)
        self.favorite_button.setCursor(Qt.PointingHandCursor)
        self.favorite_button.setFixedSize(30, 30)
        self.favorite_button.setText("\u2605" if self._favorite else "\u2606")
        self.favorite_button.setToolTip(
            "Remove from favorites" if self._favorite else "Add to favorites")
        self.favorite_button.setAccessibleName("Favorite")
        title_row.addWidget(self.favorite_button, 0, Qt.AlignTop)
        layout.addLayout(title_row)

        meta_label = QLabel(meta, objectName="CardMeta")
        meta_label.setWordWrap(True)

        layout.addWidget(meta_label)
        layout.addStretch()

        self.favorite_button.toggled.connect(self._on_favorite_toggled)

    # Returns the recipe database id
    def recipe_id(self) -> int:
        return self._recipe_id

    # Returns whether the recipe is currently starred
    def is_favorite(self) -> bool:
        return self._favorite

    # Updates the star toggle state without emitting favoriteToggled
    def set_favorite(self, favorite: bool) -> None:
        self._favorite = bool(favorite)
        self.favorite_button.blockSignals(True)
        self.favorite_button.setChecked(self._favorite)
        self.favorite_button.blockSignals(False)
        self._render_star()

    # Handles user clicks on the star button and emits favoriteToggled
    def _on_favorite_toggled(self, checked: bool) -> None:
        self._favorite = bool(checked)
        self._render_star()
        self.favoriteToggled.emit(self._recipe_id, self._favorite)

    # Updates the star glyph and tooltip text
    def _render_star(self) -> None:
        self.favorite_button.setText("\u2605" if self._favorite else "\u2606")
        self.favorite_button.setToolTip(
            "Remove from favorites" if self._favorite else "Add to favorites")

    # Opens the recipe when clicking anywhere on the card
    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.openRequested.emit(self._recipe_id)
