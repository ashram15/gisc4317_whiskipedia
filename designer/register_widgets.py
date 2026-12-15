from __future__ import annotations

import sys
from pathlib import Path

# Ensure the project root is importable when Designer loads plugins
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QCoreApplication
from PySide6.QtDesigner import QPyDesignerCustomWidgetCollection


# Builds default geometry XML for a Designer custom widget
def _geom(cls: str, name: str, w: int, h: int) -> str:
    return (f'<widget class="{cls}" name="{name}">'
            f'<property name="geometry"><rect><x>0</x><y>0</y>'
            f'<width>{w}</width><height>{h}</height></rect></property></widget>')


# Builds default minimumSize XML for a Designer custom widget
def _minsize(cls: str, name: str, w: int, h: int) -> str:
    return (f'<widget class="{cls}" name="{name}">'
            f'<property name="minimumSize"><size><width>{w}</width>'
            f'<height>{h}</height></size></property></widget>')


_REGISTERED = False


# Registers Whiskipedia widgets into the Qt Designer widget box once
def register_all() -> None:
    global _REGISTERED
    if _REGISTERED:
        return
    app = QCoreApplication.instance()
    if app is None:
        print("register_widgets: no Qt application instance — "
              "start via pyside6-designer / launch_designer.py", file=sys.stderr)
        return

    from widgets.store_map_view import StoreMapView
    from widgets.recipe_card import RecipeCard
    from widgets.serving_scaler import ServingScaler

    specs = [
        (ServingScaler,
         _geom("ServingScaler", "servingScaler", 150, 36),
         "Servings stepper; emits scaleChanged(multiplier)"),
        (RecipeCard,
         _geom("RecipeCard", "recipeCard", 260, 190),
         "Clickable library recipe card (signals: openRequested, favoriteToggled)"),
        (StoreMapView,
         _minsize("StoreMapView", "storeMapView", 420, 320),
         "Native Qt tactical grocery store map"),
    ]
    for cls, xml, tip in specs:
        QPyDesignerCustomWidgetCollection.registerCustomWidget(
            cls, xml=xml, tool_tip=tip, group="Whiskipedia", container=False)
    _REGISTERED = True


register_all()