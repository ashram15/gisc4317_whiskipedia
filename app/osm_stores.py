from __future__ import annotations

import json
import math
from urllib.parse import urlencode

# OpenStreetMap endpoints, search filters, and radius defaults
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_URLS = (
    OVERPASS_URL,
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_TERMS = ("supermarket", "grocery")
USER_AGENT = b"Whiskipedia/1.0 (desktop recipe app; grocery locator)"
RADIUS_KM = 15
_FILTER = 'nwr["shop"~"^(supermarket|grocery)$"]["name"]'


# Rounds coordinates to roughly 1 km for privacy and session caching
def area_key(lat: float, lng: float) -> tuple[float, float]:
    return round(lat, 2), round(lng, 2)


# Builds an Overpass query for grocery stores around a coordinate
def query_around(lat: float, lng: float, radius_km: float = RADIUS_KM) -> str:
    clat, clng = area_key(lat, lng)
    return (f'[out:json][timeout:25];'
            f'{_FILTER}(around:{int(radius_km * 1000)},{clat},{clng});'
            f'out center tags;')


# Builds an Overpass query covering a bounding box
def query_bbox(minlon: float, minlat: float, maxlon: float, maxlat: float) -> str:
    return (f'[out:json][timeout:120];'
            f'{_FILTER}({minlat},{minlon},{maxlat},{maxlon});out center tags;')


# Builds a bounded Nominatim search URL for a shop keyword
def nominatim_url(lat: float, lng: float, term: str,
                  radius_km: float = RADIUS_KM) -> str:
    clat, clng = area_key(lat, lng)
    d_lat = radius_km / 111.0
    d_lng = radius_km / (111.0 * max(0.2, math.cos(math.radians(clat))))
    return NOMINATIM_URL + "?" + urlencode({
        "q": term, "format": "jsonv2", "limit": 40, "bounded": 1,
        "addressdetails": 1,
        "viewbox": f"{clng - d_lng:.4f},{clat + d_lat:.4f},"
                   f"{clng + d_lng:.4f},{clat - d_lat:.4f}",
    })


# Parses Nominatim search results into store records
def parse_nominatim(body: bytes | str) -> list[dict]:
    stores = []
    for r in json.loads(body):
        if r.get("category") != "shop" or r.get("type") not in ("supermarket", "grocery"):
            continue
        if not r.get("name") or not r.get("osm_type"):
            continue
        a = r.get("address") or {}
        street = " ".join(p for p in (a.get("house_number"), a.get("road")) if p)
        city = a.get("city") or a.get("town") or a.get("village") or ""
        stores.append({
            "osm_id": f"{r['osm_type']}/{r['osm_id']}",
            "name": r["name"],
            "brand": "",
            "kind": r["type"],
            "lat": round(float(r["lat"]), 6),
            "lng": round(float(r["lon"]), 6),
            "address": ", ".join(p for p in (street, city, a.get("postcode")) if p),
        })
    return stores


# Formats street, city, and postcode from OpenStreetMap tags
def _address(tags: dict) -> str:
    street = " ".join(p for p in (tags.get("addr:housenumber"), tags.get("addr:street")) if p)
    parts = [street, tags.get("addr:city"), tags.get("addr:postcode")]
    return ", ".join(p for p in parts if p)


# Parses Overpass JSON responses into sorted store records
def parse(body: bytes | str) -> list[dict]:
    stores = []
    for e in json.loads(body).get("elements", []):
        c = e.get("center", e)
        tags = e.get("tags", {})
        if "lat" not in c or "lon" not in c or not tags.get("name"):
            continue
        stores.append({
            "osm_id": f"{e['type']}/{e['id']}",
            "name": tags["name"],
            "brand": tags.get("brand", ""),
            "kind": tags.get("shop", ""),
            "lat": round(c["lat"], 6),
            "lng": round(c["lon"], 6),
            "address": _address(tags),
        })
    stores.sort(key=lambda s: (s["name"].casefold(), s["osm_id"]))
    return stores
