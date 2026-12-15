# Whiskipedia

Whiskipedia is a dark themed Qt desktop cookbook built with PySide6 and SQLite.

## Setup

Install Python 3.10 or newer.

### Linux and macOS

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### Windows

Run `WindowsSetup.bat` to create `.venv`, install dependencies, and create `Whiskipedia.lnk`.

## Running

- Linux: `./LinuxRun.sh`
- macOS: double click `Whiskipedia.app` or run `./AppleRun.command`
- Windows: double click `WindowsRun.bat` or `Whiskipedia.lnk`

First launch creates `recipes.db`, seeds sample recipes and folders, and loads bundled Dallas grocery stores. Delete `recipes.db` to reseed.

## Optional AI Import

To enable AI fallback and YouTube recipe imports, set `OPENAI_API_KEY` or place your key in `openai_key.txt` at the project root.

## Features

- Library with search, favorites, user folders, sorting, and range filters
- Recipe view with serving scaler, temporary Imperial and Metric quick conversion, scaled nutrition table, compact steps list, and source link
- Cook mode with 42 px text, wider ingredients pane, scaled nutrition bar, and automatic scrolling at 100 WPM with 7 second holds at top and bottom
- Recipe editor with Quantity, filterable Unit dropdown, and Ingredient rows plus Delete recipe support
- URL importer using schema.org markup with OpenAI fallback for pages and YouTube videos (descriptions, captions, and linked recipe pages)
- Native Qt grocery map with ZIP lookup, store search, type and radius filters, miles and km switch, dark map tiles with offline Dallas grid fallback, store details, and a merged recipe shopping list popup

## Project Layout

```text
whiskipedia/
├── main.py                      App entry point
├── LinuxRun.sh                  Linux launcher
├── AppleRun.command             macOS terminal launcher
├── Whiskipedia.app/             macOS app bundle
├── WindowsRun.bat               Windows launcher
├── WindowsSetup.bat             Windows setup script
├── requirements.txt             Python dependencies
├── recipes.db                   Local SQLite database
├── app/
│   ├── ai_parser.py             OpenAI webpage and YouTube recipe extraction
│   ├── db.py                    Database queries, seeding, and metadata storage
│   ├── ingredient_data.py       Ingredient nutrition lookup table
│   ├── location.py              ZIP home location storage and Dallas ZIP lookup
│   ├── nutrition.py             Stored and estimated per serving nutrition
│   ├── osm_stores.py            OpenStreetMap store queries and parsing
│   ├── palette.py               Dark theme tokens, QSS, and combobox chevron painter
│   ├── recipe_filters.py        Library filtering and sorting logic
│   ├── schema_and_crud.py       Core SQLite recipes table CRUD operations
│   ├── schema_parser.py         JSON LD and microdata recipe parser
│   ├── settings.py              Per user INI settings
│   ├── ui_loader.py             Custom QUiLoader for promoted widgets
│   └── unit_converter.py        Cooking units, fraction parsing, and unit conversion
├── controllers/
│   ├── shell.py                 Main window, sidebar navigation, and popups
│   ├── library.py               Search, filters, folders, and card grid
│   ├── recipe.py                Recipe view, scaling, conversion, and cook mode
│   ├── editor.py                Recipe creation, editing, and deletion
│   ├── importer.py              URL and YouTube import flow
│   ├── filter_dialog.py         Library filter and sort popup
│   ├── grocery_map.py           Store table, filters, inspector, and map sync
│   └── shopping_list_dialog.py  Merged recipe shopping list popup
├── widgets/
│   ├── range_stepper.py         Min and max stepper input
│   ├── recipe_card.py           Clickable library card with favorite star
│   ├── serving_scaler.py        Servings stepper emitting scale changes
│   ├── store_map_view.py        Native Qt map with dark tiles and offline grid
│   └── unit_combo.py            Typable filterable unit dropdown
├── ui/                          Qt Designer forms for all views
├── icons/                       PNG, ICO, and ICNS application icons
├── data/                        Bundled Dallas stores and ZIP centroids
├── designer/                    Qt Designer launcher and custom widget plugin
└── tools/
    ├── verify_ui.py             Headless UI check and preview screenshots
    ├── verify_schema.py         Offline and live schema parser checks
    ├── verify_ai.py             Live AI parser check
    ├── build_icons.py           Generates PNG, ICO, and ICNS icons
    └── fetch_map_data.py        Refreshes bundled store and ZIP data
```

## Qt Designer

```bash
.venv/bin/python designer/launch_designer.py
```

## Verification

```bash
.venv/bin/python tools/verify_ui.py
.venv/bin/python tools/verify_schema.py
.venv/bin/python tools/verify_ai.py
```
