# Whiskipedia (GISC 4317 final project)

A small PySide6 cookbook app built around the class's GIS + NLP pipeline.

## Purpose

Whiskipedia helps users collect, organize, and use recipes in one desktop application.
Users can create and edit recipe cards, import recipes from web pages, scale
ingredient quantities, convert units, estimate or display nutrition information,
and find nearby grocery stores in the Dallas area.

The primary potential users are home cooks and students who want a simple recipe
workspace to save and scale recipes. 

## Programming and Execution Environment

- **Programming language:** Python 3
- **Graphical interface:** PySide6 (Qt)
- **Data storage:** A local SQLite database (`whiskipedia.db`)
- **Recipe processing:** Regular expressions and NLTK-based text processing (from NLTK - natural language toolkit libary)
- **Geospatial libraries:** GeoPandas, PyProj, Shapely, and Folium
- **Map features:** Interactive Qt tiles for the in-app map, plus optional
  Folium/Leaflet HTML export
- **Optional external service:** OpenAI for fallback recipe extraction when a
  web page does not provide usable schema.org recipe markup
- **Supported platform:** A desktop environment that can run Python and PySide6

## Features

- **Saved recipes** with regex/keyword search (title, ingredients, instructions).
- **Manual recipe cards**: *New*, *Edit* and *Delete* (with confirmation) next to the list.
- **URL import**: schema.org Recipe markup (JSON-LD or microdata) is always tried
  first; only if the page has no usable markup does the **AI fallback** open the
  page with OpenAI (`gpt-6-luna`) and extract the recipe. The parsed draft is shown
  in an editable verification form before saving.
- **Scale Servings**: rescales ingredient quantities (fraction-aware) from the
  recipe's base servings to any target.
- **Convert units**: switch recognized ingredient amounts between metric and
  imperial units, including while a recipe is scaled.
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

### Clone the Repository
```bash
git clone https://github.com/ashram15/gisc4317_whiskipedia.git
cd gisc4317_whiskipedia/Whiskipedia
```

### Install Requirements and Run
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

## AI fallback key
The app runs fully without an API key. URL import first reads the page's schema.org recipe markup, which works for most recipe sites. The OpenAI key is only used as a fallback for pages with no usable recipe markup, including some video recipe pages like YouTube.
Without a key, those pages show an "Import failed" message, and you can add/enter the recipe manually or paste its text instead.

To enable the AI fallback:
1. Create a text file named `openai_key.txt`.
2. Place the text file next to `app.py` in the same folder.
3. Paste your OpenAI API key into the text file (alternatively, set the `OPENAI_API_KEY` environment variable).

## Data

Store and ZIP data are bundled in `data/` and derive from OpenStreetMap

## Resources
### OpenStreetMap contributors, ODbL
- For the grocery store locator feature in the application
### Schema.org Recipe Markup 
- When analyzing and extracting information from imported URLs, recipe markup is extracted using schema.org markup and regex processing. 
- Nutrition values also come from schema.org data if present. 
### Open AI Fallback
- In the case recipe markup or regex cannot process or extract information from the URL, an AI fallback opens the URL and extracts the information. 
