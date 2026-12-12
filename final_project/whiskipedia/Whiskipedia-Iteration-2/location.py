from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ZIPS_CSV = HERE / "data" / "dallas_zips.csv"
DEFAULT_HOME = (32.7767, -96.7970)          # downtown Dallas (lat, lng)
DEFAULT_ZIP = "75201"


@lru_cache(maxsize=1)
def _zip_table() -> dict[str, tuple[float, float]]:
    try:
        with ZIPS_CSV.open(newline="", encoding="utf-8") as f:
            return {r["zip"]: (float(r["lat"]), float(r["lng"]))
                    for r in csv.DictReader(f)}
    except FileNotFoundError:
        return {}


def zip_location(code: str) -> tuple[float, float] | None:
    """Return (lat, lng) for a Dallas-area ZIP code, or None."""
    return _zip_table().get(str(code).strip()[:5])
