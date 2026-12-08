# Whiskipedia (GISC 4317 final project)

A small PySide6 cookbook app built around the class's GIS + NLP pipeline.

## Features

- **Saved recipes** with regex/keyword search (title, ingredients, instructions).
- **Manual recipe cards**: *New*, *Edit* and *Delete* (with confirmation) next to the list.
- **URL import**: schema.org Recipe markup (JSON-LD or microdata) is always tried
  first; only if the page has no usable markup does the **AI fallback** open the
  page with OpenAI (`gpt-6-luna`) and extract the recipe. The parsed draft is shown
  in an editable verification form before saving.
- **Scale Servings**: rescales ingredient quantities (fraction-aware) from the
  recipe's base servings to any target.
- **Nutrition**: shows the eight nutrients per serving. Values come from the
  recipe's schema.org data when present; anything missing is estimated from the
  bundled ingredient table and marked *(estimated)*.
- **Grocery Map**: pick a Dallas-area ZIP code and the map opens in an in-app
  popup (no browser). The stores are selected with `pyproj` (EPSG:3857) and a
  `shapely` buffer — starting at 5 km and widening (up to 20 km) until at least
  five stores are found — then drawn on an interactive OpenStreetMap built with
  Qt tiles. Drag to pan, scroll to zoom, and click a pin to see the store's
  name, address and distance. `grocery_map.create_grocery_map` still offers an
  optional folium/Leaflet HTML export.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

## Downloading recipe pages

Sites often answer plain `urllib` requests with **403 Forbidden** because the
TLS handshake looks like a bot. When `curl_cffi` is installed the downloader
uses a real Chrome TLS fingerprint first and falls back to `urllib`, so most
recipe sites import normally. If a site still refuses programmatic downloads,
use *Import → From saved web page* (save the page with Ctrl+S) or paste the
recipe text.

## AI fallback key

Create `openai_key.txt` next to `app.py` (or set `OPENAI_API_KEY`). Without a key
the schema.org import still works; pages without markup report that the AI
fallback is unavailable.

## Data

Store and ZIP data are bundled in `data/` and derive from OpenStreetMap
(© OpenStreetMap contributors, ODbL).
