from __future__ import annotations

import html as html_lib
import json
import re
from html.parser import HTMLParser
from urllib.request import Request, urlopen

# HTTP headers and fetch limits for recipe pages
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Whiskipedia/1.0")
BROWSER_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}
MAX_HTML_BYTES = 2_000_000
TIMEOUT_S = 10
RETRY_AFTER_S = 2.5


# Raised when a page yields no usable recipe markup
class SchemaParseError(Exception):
    pass


# Downloads HTML with size capping and one retry on CDN rate limits
def fetch_html(url: str, timeout_s: int = TIMEOUT_S) -> str:
    url = str(url or "").strip().replace(" ", "%20")
    if not re.match(r"^https?://", url, re.I):
        raise SchemaParseError("Only http(s) URLs are supported.")
    import time
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            req = Request(url, headers=dict(BROWSER_HEADERS))
            with urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read(MAX_HTML_BYTES + 1)
            if len(raw) > MAX_HTML_BYTES:
                raw = raw[:MAX_HTML_BYTES]
            return raw.decode("utf-8", errors="replace")
        except Exception as exc:
            last_error = exc
            if attempt == 0 and re.search(r"\b(403|429)\b", str(exc)):
                time.sleep(RETRY_AFTER_S)
                continue
            raise SchemaParseError(f"{exc.__class__.__name__}: {exc}") from exc
    raise SchemaParseError(str(last_error))


# Collects JSON LD script blocks from raw HTML
class _LDJSONCollector(HTMLParser):

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list = []
        self._buf: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            for key, val in attrs:
                if key.lower() == "type" and val and "ld+json" in val.lower():
                    self._buf = []
                    break

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._buf is not None:
            text = "".join(self._buf).strip()
            if text.startswith("<!--"):
                text = text[4:]
            if text.endswith("-->"):
                text = text[:-3]
            try:
                self.blocks.append(json.loads(text, strict=False))
            except json.JSONDecodeError:
                pass
            self._buf = None


# Extracts all valid JSON LD payloads from HTML
def extract_json_ld(html: str) -> list:
    collector = _LDJSONCollector()
    try:
        collector.feed(html)
    except Exception:
        pass
    return collector.blocks


# Normalizes a schema type field into lowercase strings
def _as_types(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).lower() for v in value]
    if value is not None:
        return [str(value).lower()]
    return []


# Walks nested JSON LD containers yielding every dictionary node
def _iter_nodes(data) -> "iter":
    if isinstance(data, list):
        for item in data:
            yield from _iter_nodes(item)
    elif isinstance(data, dict):
        for key in ("@graph", "mainEntity"):
            if key in data:
                yield from _iter_nodes(data[key])
        items = data.get("itemListElement")
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict) and isinstance(entry.get("item"), dict):
                    yield from _iter_nodes(entry["item"])
                elif isinstance(entry, (dict, list)):
                    yield from _iter_nodes(entry)
        yield data


# Finds Recipe nodes ranked by ingredient and step completeness
def find_recipe_nodes(json_data) -> list[dict]:
    nodes = [n for n in _iter_nodes(json_data)
             if isinstance(n, dict) and "recipe" in [t.split("/")[-1] for t in _as_types(n.get("@type"))]]
    def score(n):
        ings = n.get("recipeIngredient") or []
        steps = _flatten_instructions(n.get("recipeInstructions"))
        return (len(ings) if isinstance(ings, list) else 1) * 2 + len(steps)
    nodes.sort(key=score, reverse=True)
    return nodes


# Fallback HTML parser for schema microdata attributes
class _MicrodataCollector(HTMLParser):

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ingredients: list[str] = []
        self.steps: list[str] = []
        self.name: str = ""
        self._in_recipe = False
        self._cap_itemprop: str | None = None
        self._buf: list[str] = []

    def _attr(self, attrs, key):
        for k, v in attrs:
            if k == key:
                return v
        return None

    def handle_starttag(self, tag, attrs):
        itemtype = self._attr(attrs, "itemtype") or ""
        if "schema.org/recipe" in itemtype.lower():
            self._in_recipe = True
        itemprop = self._attr(attrs, "itemprop")
        if itemprop:
            content = self._attr(attrs, "content") or self._attr(attrs, "datetime")
            if content:
                self._take(itemprop, content)
            else:
                self._cap_itemprop = itemprop
                self._buf = []

    def handle_data(self, data):
        if self._cap_itemprop:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if self._cap_itemprop:
            self._take(self._cap_itemprop, " ".join("".join(self._buf).split()))
            self._cap_itemprop = None

    def _take(self, itemprop: str, text: str) -> None:
        if not self._in_recipe or not text:
            return
        ip = itemprop.lower()
        if ip == "recipeingredient":
            self.ingredients.append(text)
        elif ip in ("recipinstructions", "recipeinstructions"):
            self.steps.append(text)
        elif ip == "name" and not self.name:
            self.name = text


# Extracts a recipe node from microdata when JSON LD is absent
def extract_microdata(html: str) -> dict | None:
    collector = _MicrodataCollector()
    try:
        collector.feed(html)
    except Exception:
        pass
    if not (collector.name and (collector.ingredients or collector.steps)):
        return None
    return {"name": collector.name,
            "recipeIngredient": collector.ingredients,
            "recipeInstructions": collector.steps}


# Fraction glyphs, unit aliases, and leading quantity pattern
_UNICODE_FRACS = {"¼": 0.25, "½": 0.5, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3,
                  "⅛": 0.125, "⅜": 0.375, "⅝": 0.625, "⅚": 5 / 6,
                  "⅐": 1 / 7, "⅑": 1 / 9}
_FRAC_CHARS = "".join(_UNICODE_FRACS)
_UNIT_ALIASES = {
    "tbsp": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp", "tbs": "tbsp",
    "tsps": "tsp", "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp",
    "cup": "cup", "cups": "cup", "c": "cup",
    "tbsp.": "tbsp", "tsps.": "tsp", "tsp.": "tsp",
    "g": "g", "gram": "g", "grams": "g", "kg": "kg", "kilogram": "kg",
    "milligram": "mg", "mg": "mg",
    "ml": "ml", "l": "l", "liter": "l", "litre": "l", "liters": "l",
    "oz": "oz", "ounce": "oz", "ounces": "oz",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
    "quart": "qt", "quarts": "qt", "qt": "qt",
    "pint": "pt", "pints": "pt", "gallon": "gal", "gallons": "gal",
    "clove": "clove", "cloves": "clove", "pinch": "pinch", "dash": "dash",
    "can": "can", "cans": "can", "package": "pkg", "packages": "pkg",
    "stick": "stick", "sticks": "stick", "slice": "slice", "slices": "slice",
    "sprig": "sprig", "sprigs": "sprig", "bunch": "bunch", "head": "head",
    "stalk": "stalk", "stalks": "stalk", "envelope": "envelope",
    "sheet": "sheet", "sheets": "sheet", "drop": "drop", "drops": "drop",
}
_QTY_WORD = re.compile(
    rf"^(?P<num>"
    rf"\d+\s*[{_FRAC_CHARS}]"
    rf"|\d+\s+\d+/\d+"
    rf"|[0-9]+/[0-9]+"
    rf"|\d+(?:[.,]\d+)?"
    rf"|[{_FRAC_CHARS}]"
    rf")"
    rf"(?:\s*(?P<frac>[{_FRAC_CHARS}]))?"
    rf"(?:\s*[-–—]\s*\d+(?:[.,]\d+)?)?")


# Parses decimal, ASCII fraction, or unicode fraction numbers
def _to_float(num: str, extra_frac: str | None = None) -> float:
    text = (num or "").strip()
    fm = re.fullmatch(r"(?:(\d+)\s+)?(\d+)/(\d+)", text)
    if fm:
        den = int(fm.group(3))
        val = float(fm.group(1) or 0)
        if den:
            val += int(fm.group(2)) / den
        return round(val, 3)
    um = re.fullmatch(rf"(?:(\d+)\s*)?([{_FRAC_CHARS}])", text)
    if um and (um.group(2) or not um.group(1)):
        return round(float(um.group(1) or 0)
                     + _UNICODE_FRACS[um.group(2)], 3)
    try:
        return round(float(text.replace(",", ".")), 3)
    except ValueError:
        return 0.0


# Decodes HTML entities and normalizes whitespace in schema strings
def _clean_text(value) -> str:
    text = html_lib.unescape(str(value or ""))
    text = text.replace("\xa0", " ")
    return " ".join(text.split())


# Splits an ingredient line into quantity, unit, and item text
def split_ingredient(line: str) -> tuple[float | None, str, str]:
    text = _clean_text(line).lstrip("•*-· ").strip()
    m = _QTY_WORD.match(text)
    qty: float | None = None
    rest = text
    if m:
        qty = _to_float(m.group("num"), m.group("frac"))
        rest = text[m.end():].strip()
    unit = ""
    word, _, tail = rest.partition(" ")
    alias = _UNIT_ALIASES.get(word.lower().rstrip("."))
    if qty is not None and alias:
        unit = alias
        rest = tail.strip()
    rest = re.sub(r"^(?:of\s+|,\s*)", "", rest).strip(" ,;")
    if not rest and qty is None:
        return (None, "", text)
    return (qty, unit, rest or text)


# Converts ISO 8601 or plain text durations into whole minutes
def _duration_minutes(value) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    iso = re.fullmatch(
        r"P(?:(\d+(?:\.\d+)?)D)?T?(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?"
        r"(?:(\d+(?:\.\d+)?)S)?", text)
    if iso and any(iso.groups()):
        d, h, m, s = (float(g or 0) for g in iso.groups())
        return int(d * 1440 + h * 60 + m + s / 60)
    total, found = 0.0, False
    for num, unit in re.findall(
            r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h\b|minutes?|mins?|m\b)", text, re.I):
        found = True
        total += float(num) * (60 if unit.lower().startswith("h") else 1)
    return int(total) if found and total > 0 else None


# Extracts the first bounded number from yield fields
def _first_number(value, cap: int = 999) -> float | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(value))
    return min(float(m.group().replace(",", ".")), cap) if m else None


# Flattens strings, steps, and sections into an ordered step list
def _flatten_instructions(node, out: list | None = None) -> list[str]:
    out = [] if out is None else out
    if node is None:
        return out
    if isinstance(node, str):
        cleaned = _clean_text(node)
        if cleaned:
            out.append(cleaned)
        return out
    if isinstance(node, list):
        for item in node:
            _flatten_instructions(item, out)
        return out
    if isinstance(node, dict):
        types = _as_types(node.get("@type"))
        joined = " ".join(types)
        if "howtosection" in joined:
            _flatten_instructions(node.get("itemListElement"), out)
            return out
        if "howtostep" in joined or "text" in node:
            text = node.get("text")
            if isinstance(text, dict):
                text = text.get("text") or next(iter(text.values()), "")
            if isinstance(text, str) and text.strip():
                out.append(_clean_text(text))
        elif "itemlistelement" in joined:
            _flatten_instructions(node.get("itemListElement"), out)
    return out


# Extracts numeric nutrition values from a Recipe node
def _nutrition_from(node) -> dict:
    nut_node = node.get("nutrition") or {}
    if isinstance(nut_node, list):
        nut_node = nut_node[0] if nut_node else {}
    def grams(key: str) -> float:
        val = (nut_node.get(key) if isinstance(nut_node, dict) else None)
        if val is None:
            return 0.0
        m = re.search(r"\d+(?:\.\d+)?", str(val))
        return float(m.group()) if m else 0.0
    cal = grams("calories") or grams("Calories")
    return {"calories": int(cal), "protein_g": grams("proteinContent"),
            "carbs_g": grams("carbohydrateContent"), "fat_g": grams("fatContent"),
            "fiber_g": grams("fiberContent"),
            "sugar_g": grams("sugarContent"),
            "cholesterol_mg": grams("cholesterolContent"),
            "sodium_mg": grams("sodiumContent")}


# Builds a deduplicated comma separated tag string
def _tags_from(node) -> str:
    parts = []
    for key in ("keywords", "recipeCuisine", "recipeCategory", "suitableForDiet"):
        val = node.get(key)
        if not val:
            continue
        if isinstance(val, list):
            parts += [str(v).strip() for v in val]
        else:
            parts.append(str(val))
    return ",".join(dict.fromkeys(p for p in (s.strip() for s in parts) if p))


# Maps a schema Recipe node onto the Whiskipedia recipe dictionary
def parse_recipe_node(node: dict, source_url: str = "") -> dict:
    ingredients = []
    raw_ings = node.get("recipeIngredient") or []
    if isinstance(raw_ings, str):
        raw_ings = [raw_ings]
    for line in raw_ings:
        qty, unit, item = split_ingredient(line)
        if item:
            ingredients.append((qty, unit, item))

    steps = [s for s in _flatten_instructions(node.get("recipeInstructions")) if len(s) > 1]

    prep = _duration_minutes(node.get("prepTime"))
    cook = _duration_minutes(node.get("cookTime"))
    total = _duration_minutes(node.get("totalTime"))
    if cook is None and prep is not None and total is not None:
        cook = max(total - prep, 0)
    if prep is None and cook is not None and total is not None:
        prep = max(total - cook, 0)

    category = (node.get("recipeCategory")
                or node.get("recipeCuisine") or "Imported")
    if isinstance(category, list):
        category = str(category[0]) if category else "Imported"

    image = node.get("image")
    if isinstance(image, list):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("url") or (image.get("contentUrl"))

    author = node.get("author")
    if isinstance(author, list):
        author = author[0] if author else None
    if isinstance(author, dict):
        author = author.get("name")

    title = _clean_text(node.get("name"))

    return {
        "title": title or "Imported recipe",
        "url": node.get("url") or source_url,
        "image_url": image if isinstance(image, str) else None,
        "author": _clean_text(author) if isinstance(author, str) else "",
        "description": _clean_text(node.get("description")),
        "category": _clean_text(category),
        "tags": _clean_text(_tags_from(node)),
        "servings": int(_first_number(node.get("recipeYield")) or 0) or None,
        "prep_minutes": prep or 0,
        "cook_minutes": cook or 0,
        "total_minutes": total or 0,
        "ingredients": ingredients,
        "steps": steps,
        "nutrition": _nutrition_from(node),
    }


# Extracts and normalizes the best Recipe node from HTML
def parse_html(html: str, source_url: str = "") -> dict:
    blocks = extract_json_ld(html)
    nodes: list[dict] = []
    for block in blocks:
        nodes += find_recipe_nodes(block)
    markup_type = "JSON-LD"
    node: dict | None = nodes[0] if nodes else None
    if node is None:
        md = extract_microdata(html)
        if md is not None:
            markup_type, node = "microdata", md
    if node is None or not (node.get("recipeIngredient") or node.get("recipeInstructions")):
        raise SchemaParseError(
            "No schema.org Recipe markup (JSON-LD or microdata) found on the page.")
    parsed = parse_recipe_node(node, source_url)
    parsed["markup_type"] = markup_type
    if not parsed["ingredients"]:
        raise SchemaParseError("Recipe markup found, but it lists no ingredients.")
    return parsed


# Fetches a recipe URL and parses its structured markup
def parse_url(url: str) -> dict:
    return parse_html(fetch_html(url), source_url=url)