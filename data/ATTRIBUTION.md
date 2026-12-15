# Data sources and licences

All files here are (re)created by `tools/fetch_map_data.py`.

| File | Source | Licence | Attribution required |
|---|---|---|---|
| `maps/dallas.mbtiles` | Protomaps basemap daily build (build.protomaps.com), cut to Dallas, TX (lon −97.05…−96.55, lat 32.60…33.05), zoom 0–15 | OpenStreetMap data © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/) | "© OpenStreetMap contributors" (+ Protomaps) — shown on the map |
| `dallas_stores.json` | OpenStreetMap via the Overpass API: `shop=supermarket` and `shop=grocery` with a name, same area | [ODbL 1.0](https://www.openstreetmap.org/copyright) | "© OpenStreetMap contributors" — shown on the map |
| `dallas_zips.csv` | US Census Bureau, 2020 Gazetteer, ZIP Code Tabulation Areas (internal points), Dallas area only | Public domain (US government work) | none (credited here) |

The map libraries in `../vendor/` are Leaflet 1.9.4 (BSD-2-Clause) and
protomaps-leaflet 5.1.0 (BSD-3-Clause); see `../vendor/SOURCES.txt` for the
exact files and hashes.

Corrections to stores (wrong names, closed stores, non-groceries tagged as
supermarkets) are best made in OpenStreetMap itself; the next
`tools/fetch_map_data.py --only stores` picks them up.
