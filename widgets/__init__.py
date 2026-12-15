# Registers promoted custom widgets with UiLoader
from app.ui_loader import UiLoader

from widgets.serving_scaler import ServingScaler
from widgets.recipe_card import RecipeCard
from widgets.store_map_view import StoreMapView

UiLoader.register("ServingScaler", ServingScaler)
UiLoader.register("RecipeCard", RecipeCard)
UiLoader.register("StoreMapView", StoreMapView)

__all__ = [
    "ServingScaler",
    "RecipeCard",
    "StoreMapView",
]
