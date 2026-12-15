from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache

from app.db import PROJECT_ROOT
from app.settings import settings

# Default downtown Dallas coordinates and settings prefix
ZIPS_CSV = PROJECT_ROOT / "data" / "dallas_zips.csv"
DEFAULT_HOME = (32.7767, -96.7970)
_KEY = "home/"


# Saved home point used as the origin for grocery store distances
@dataclass(frozen=True)
class Home:
    lat: float
    lng: float
    source: str
    zip: str = ""

    # Returns a human readable label for the home point
    @property
    def label(self) -> str:
        if self.source == "zip":
            return f"ZIP {self.zip}"
        return "downtown Dallas"


# Loads the Dallas ZIP code centroid lookup table once
@lru_cache(maxsize=1)
def _zip_table() -> dict[str, tuple[float, float]]:
    try:
        with ZIPS_CSV.open(newline="", encoding="utf-8") as f:
            return {r["zip"]: (float(r["lat"]), float(r["lng"])) for r in csv.DictReader(f)}
    except FileNotFoundError:
        return {}


# Looks up coordinates for a five digit Dallas ZIP code
def zip_location(code: str) -> tuple[float, float] | None:
    return _zip_table().get(code.strip()[:5])


# Loads the saved home point from user settings or falls back to downtown Dallas
def load_home() -> Home:
    s = settings()
    source = s.value(_KEY + "source", "default")
    try:
        lat = float(s.value(_KEY + "lat"))
        lng = float(s.value(_KEY + "lng"))
    except (TypeError, ValueError):
        return Home(*DEFAULT_HOME, "default")
    if source != "zip":
        return Home(*DEFAULT_HOME, "default")
    return Home(lat, lng, source, str(s.value(_KEY + "zip", "")))


# Saves the user home location to local settings
def save_home(home: Home) -> None:
    s = settings()
    s.setValue(_KEY + "source", home.source)
    s.setValue(_KEY + "lat", home.lat)
    s.setValue(_KEY + "lng", home.lng)
    s.setValue(_KEY + "zip", home.zip)
    s.sync()
