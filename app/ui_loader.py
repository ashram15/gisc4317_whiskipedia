from __future__ import annotations

from pathlib import Path

from PySide6.QtUiTools import QUiLoader

# Base path for Designer UI files
PROJECT_ROOT = Path(__file__).resolve().parents[1]
UI_DIR = PROJECT_ROOT / "ui"


# QUiLoader subclass that instantiates promoted Python custom widgets
class UiLoader(QUiLoader):
    _registry: dict[str, type] = {}

    # Registers a custom widget class under its Designer class name
    @classmethod
    def register(cls, class_name: str, widget_cls: type) -> None:
        cls._registry[class_name] = widget_cls

    # Creates a registered custom widget or falls back to Qt built ins
    def createWidget(self, class_name, parent=None, name=""):
        widget_cls = self._registry.get(class_name)
        if widget_cls is not None:
            widget = widget_cls(parent)
            if name:
                widget.setObjectName(name)
            return widget
        return super().createWidget(class_name, parent, name)


# Loads a UI file from the ui directory with live custom widgets
def load_ui(rel_path: str, parent=None):
    import widgets
    loader = UiLoader()
    return loader.load(str(UI_DIR / rel_path), parent)
