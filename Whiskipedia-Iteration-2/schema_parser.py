from __future__ import annotations

import html as html_lib
import json
import re
import time
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.request import Request, urlopen

try:                                   # optional: real Chrome TLS fingerprint
    from curl_cffi import requests as _curl_requests
except Exception:                      # noqa: BLE001 — fall back to urllib
    _curl_requests = None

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
IMPERSONATE = "chrome"


class SchemaParseError(Exception):
    """No usable schema.org Recipe markup on the page."""


class FetchError(SchemaParseError):
    """The page itself couldn't be downloaded (network, 403, timeout...).

    Subclasses SchemaParseError so older callers that catch SchemaParseError
    keep working, but new code can tell "page is down" from "no markup".
    """


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

def clean_text(value) -> str:
    """Decode HTML entities, drop stray tags, collapse whitespace."""
    if value is None:
        return ""
    text = html_lib.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


# A number that may use comma thousands separators ("1,250") or a decimal
# comma ("2,5"). Thousands form is tried first.
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?"


def _parse_number(text: str) -> float | None:
    text = (text or "").strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        return float(text.replace(",", ""))
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------

def _decode(raw: bytes, charset: str) -> str:
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:                      # unknown charset name
        return raw.decode("utf-8", errors="replace")


def _fetch_with_browser_tls(url: str, timeout_s: int) -> str:
    """Download using curl_cffi's Chrome TLS/JA3 fingerprint.

    Many recipe sites answer 403 to plain urllib requests because the TLS
    handshake looks like a bot. Matching a real Chrome handshake usually
    gets the page.
    """
    resp = _curl_requests.get(url, impersonate=IMPERSONATE, timeout=timeout_s,
                              allow_redirects=True)
    if resp.status_code >= 400:
        reason = getattr(resp, "reason", "") or ""
        raise FetchError(f"HTTP {resp.status_code} {reason} for {url}".strip())
    raw = resp.content[:MAX_HTML_BYTES]
    ctype = resp.headers.get("content-type", "") or ""
    match = re.search(r"charset=([\w-]+)", ctype, re.I)
    return _decode(raw, match.group(1) if match else "utf-8")


def fetch_html(url: str, timeout_s: int = TIMEOUT_S) -> str:
    if not re.match(r"^https?://", url, re.I):
        raise FetchError("Only http(s) URLs are supported.")

    browser_error: FetchError | None = None
    if _curl_requests is not None:
        try:
            return _fetch_with_browser_tls(url, timeout_s)
        except FetchError as exc:
            browser_error = exc

    last_error: FetchError | None = None
    for attempt in range(2):
        try:
            req = Request(url, headers=dict(BROWSER_HEADERS))
            with urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read(MAX_HTML_BYTES + 1)
                charset = resp.headers.get_content_charset() or "utf-8"
            return _decode(raw[:MAX_HTML_BYTES], charset)
        except HTTPError as exc:
            if attempt == 0 and exc.code in (403, 429):
                time.sleep(RETRY_AFTER_S)
                continue
            last_error = FetchError(f"HTTP {exc.code} {exc.reason} for {url}")
            break
        except Exception as exc:             # noqa: BLE001 — report any net woe
            last_error = FetchError(f"{exc.__class__.__name__}: {exc}")
            break

    if browser_error is not None and last_error is not None:
        raise FetchError(f"{browser_error} (urllib fallback: {last_error})")
    raise browser_error or last_error or FetchError(f"Gave up fetching {url}")


# --------------------------------------------------------------------------
# JSON-LD
# --------------------------------------------------------------------------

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
            text = text.strip().rstrip(";")
            try:
                # strict=False lets raw newlines/tabs inside strings through,
                # which plenty of real sites emit.
                self.blocks.append(json.loads(text, strict=False))
            except json.JSONDecodeError:
                pass
            self._buf = None


def extract_json_ld(html: str) -> list:
    collector = _LDJSONCollector()
    try:
        collector.feed(html)
        collector.close()
    except Exception:
        pass
    return collector.blocks


def _as_types(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).lower() for v in value]
    if value is not None:
        return [str(value).lower()]
    return []


def _iter_nodes(data):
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


def _is_recipe(node) -> bool:
    return isinstance(node, dict) and "recipe" in [
        t.split("/")[-1] for t in _as_types(node.get("@type"))]


def _recipe_score(node: dict) -> int:
    ings = node.get("recipeIngredient") or node.get("ingredients") or []
    steps = _flatten_instructions(node.get("recipeInstructions"))
    return (len(ings) if isinstance(ings, list) else 1) * 2 + len(steps)


def find_recipe_nodes(json_data) -> list[dict]:
    """All Recipe nodes in one JSON-LD block, best first."""
    nodes = [n for n in _iter_nodes(json_data) if _is_recipe(n)]
    nodes.sort(key=_recipe_score, reverse=True)
    return nodes


# --------------------------------------------------------------------------
# Microdata
# --------------------------------------------------------------------------

_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
              "link", "meta", "param", "source", "track", "wbr"}
# Tags that start a new "line" inside a captured block, so an
# <ol itemprop="recipeInstructions"> with <li> children splits into steps.
_BREAK_TAGS = {"li", "p", "br", "div", "tr"}


class _MicrodataCollector(HTMLParser):
    """Reads the first schema.org/Recipe microdata item on the page.

    Keeps a stack of open tags so a captured itemprop runs until *its own*
    element closes (not the first </span> inside it), and tracks nested
    itemscopes so e.g. the author's itemprop="name" isn't taken as the title.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ingredients: list[str] = []
        self.steps: list[str] = []
        self.name: str = ""
        self._stack: list[str] = []
        self._recipe_depth: int | None = None
        self._done = False
        self._nested_scopes: list[int] = []
        self._cap: tuple[str, int, bool] | None = None   # (itemprop, depth, nested)
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr = {k.lower(): (v or "") for k, v in attrs}
        void = tag in _VOID_TAGS
        if self._cap is not None and tag in _BREAK_TAGS:
            self._buf.append("\n")
        if not void:
            self._stack.append(tag)
        depth = len(self._stack)

        if self._recipe_depth is None:
            if (not self._done and not void
                    and "schema.org/recipe" in attr.get("itemtype", "").lower()):
                self._recipe_depth = depth
            return

        itemprop = attr.get("itemprop")
        nested = bool(self._nested_scopes)
        if itemprop and self._cap is None:
            value = attr.get("content") or attr.get("datetime")
            if value:
                self._take(itemprop, value, nested)
            elif not void:
                self._cap = (itemprop, depth, nested)
                self._buf = []
        if "itemscope" in attr and not void:
            self._nested_scopes.append(depth)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self._cap is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag in _VOID_TAGS or tag not in self._stack:
            return
        # Pop up to and including the matching tag; this also closes any
        # unclosed <li>/<p> left open inside it.
        while self._stack:
            depth = len(self._stack)
            popped = self._stack.pop()
            self._close_at(depth)
            if popped == tag:
                break

    def _close_at(self, depth: int) -> None:
        if self._cap is not None and self._cap[1] == depth:
            itemprop, _, nested = self._cap
            self._cap = None
            self._take(itemprop, "".join(self._buf), nested)
        if self._nested_scopes and self._nested_scopes[-1] == depth:
            self._nested_scopes.pop()
        if self._recipe_depth == depth:
            self._recipe_depth = None
            self._done = True

    def _take(self, itemprop: str, text: str, nested: bool) -> None:
        if self._recipe_depth is None:
            return
        ip = itemprop.lower()
        if ip in ("recipeingredient", "ingredients"):
            line = clean_text(text)
            if line:
                self.ingredients.append(line)
        elif ip in ("recipinstructions", "recipeinstructions"):
            for part in text.split("\n"):
                step = clean_text(part)
                if len(step) > 1:
                    self.steps.append(step)
        elif ip == "name" and not nested and not self.name:
            self.name = clean_text(text)


def extract_microdata(html: str) -> dict | None:
    collector = _MicrodataCollector()
    try:
        collector.feed(html)
        collector.close()
    except Exception:
        pass
    if not (collector.name and (collector.ingredients or collector.steps)):
        return None
    return {"name": collector.name,
            "recipeIngredient": collector.ingredients,
            "recipeInstructions": collector.steps}


# --------------------------------------------------------------------------
# Ingredient lines
# --------------------------------------------------------------------------

_UNICODE_FRACS = {"¼": 0.25, "½": 0.5, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3,
                  "⅕": 0.2, "⅖": 0.4, "⅗": 0.6, "⅘": 0.8, "⅙": 1 / 6,
                  "⅛": 0.125, "⅜": 0.375, "⅝": 0.625, "⅞": 0.875, "⅚": 5 / 6,
                  "⅐": 1 / 7, "⅑": 1 / 9}
_FRAC_CHARS = "".join(_UNICODE_FRACS)
_UNIT_ALIASES = {
    "tbsp": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp", "tbs": "tbsp",
    "tsps": "tsp", "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp",
    "cup": "cup", "cups": "cup", "c": "cup",
    "g": "g", "gram": "g", "grams": "g", "kg": "kg", "kilogram": "kg",
    "kilograms": "kg", "milligram": "mg", "milligrams": "mg", "mg": "mg",
    "ml": "ml", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml",
    "millilitres": "ml", "l": "l", "liter": "l", "litre": "l", "liters": "l",
    "litres": "l",
    "oz": "oz", "ounce": "oz", "ounces": "oz",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
    "quart": "qt", "quarts": "qt", "qt": "qt",
    "pint": "pt", "pints": "pt", "gallon": "gal", "gallons": "gal",
    "clove": "clove", "cloves": "clove", "pinch": "pinch", "dash": "dash",
    "can": "can", "cans": "can", "package": "pkg", "packages": "pkg",
    "stick": "stick", "sticks": "stick", "slice": "slice", "slices": "slice",
    "sprig": "sprig", "sprigs": "sprig", "bunch": "bunch", "head": "head",
    "stalk": "stalk", "stalks": "stalk", "envelope": "envelope",
    "sheet": "sheet", "sheets": "sheet",
}
_QTY_WORD = re.compile(
    rf"^(?P<num>"
    rf"\d+\s*[{_FRAC_CHARS}]"
    rf"|\d+\s+\d+/\d+"
    rf"|[0-9]+/[0-9]+"
    rf"|{_NUMBER}"
    rf"|[{_FRAC_CHARS}]"
    rf")"
    rf"(?:\s*(?P<frac>[{_FRAC_CHARS}]))?"
    rf"(?:\s*[-–—]\s*\d+(?:[.,]\d+)?)?")


def _to_float(num: str, extra_frac: str | None = None) -> float:
    text = (num or "").strip()
    extra = _UNICODE_FRACS.get(extra_frac or "", 0.0)
    fm = re.fullmatch(r"(?:(\d+)\s+)?(\d+)/(\d+)", text)
    if fm:
        den = int(fm.group(3))
        val = float(fm.group(1) or 0)
        if den:
            val += int(fm.group(2)) / den
        return round(val + extra, 3)
    um = re.fullmatch(rf"(?:(\d+)\s*)?([{_FRAC_CHARS}])", text)
    if um:
        return round(float(um.group(1) or 0)
                     + _UNICODE_FRACS[um.group(2)] + extra, 3)
    val = _parse_number(text)
    return round((val or 0.0) + extra, 3)


def split_ingredient(line: str) -> tuple[float | None, str, str]:
    text = clean_text(line).lstrip("•*-· ").strip()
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


# --------------------------------------------------------------------------
# Field helpers
# --------------------------------------------------------------------------

def _duration_minutes(value) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    iso = re.fullmatch(
        r"P(?:(\d+(?:\.\d+)?)D)?T?(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?"
        r"(?:(\d+(?:\.\d+)?)S)?", text, re.I)
    if iso and any(iso.groups()):
        d, h, m, s = (float(g or 0) for g in iso.groups())
        return int(d * 1440 + h * 60 + m + s / 60)
    total, found = 0.0, False
    # (?![a-z]) instead of \b so "1h30m" works.
    for num, unit in re.findall(
            r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)(?![a-z])",
            text, re.I):
        found = True
        total += float(num) * (60 if unit.lower().startswith("h") else 1)
    return int(total) if found and total > 0 else None


def _first_number(value, cap: int = 999) -> float | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return None
    m = re.search(_NUMBER, str(value))
    num = _parse_number(m.group()) if m else None
    return min(num, cap) if num is not None else None


def _flatten_instructions(node, out: list | None = None) -> list[str]:
    out = [] if out is None else out
    if node is None:
        return out
    if isinstance(node, str):
        cleaned = clean_text(node)
        if cleaned:
            out.append(cleaned)
        return out
    if isinstance(node, list):
        for item in node:
            _flatten_instructions(item, out)
        return out
    if isinstance(node, dict):
        joined = " ".join(_as_types(node.get("@type")))
        if "howtosection" in joined:
            _flatten_instructions(node.get("itemListElement"), out)
            return out
        text = node.get("text")
        if isinstance(text, dict):
            text = text.get("text") or next(iter(text.values()), "")
        if isinstance(text, str) and text.strip():
            out.append(clean_text(text))
        elif "itemListElement" in node:
            # ItemList, or a HowToStep built from HowToDirection/HowToTip parts
            _flatten_instructions(node.get("itemListElement"), out)
        elif "howtostep" in joined and isinstance(node.get("name"), str):
            out.append(clean_text(node["name"]))
    return out


# field -> (unit the app stores it in)
_NUTRITION_FIELDS = {
    "calories": ("calories", "kcal"),
    "protein_g": ("proteinContent", "g"),
    "carbs_g": ("carbohydrateContent", "g"),
    "fat_g": ("fatContent", "g"),
    "fiber_g": ("fiberContent", "g"),
    "sugar_g": ("sugarContent", "g"),
    "cholesterol_mg": ("cholesterolContent", "mg"),
    "sodium_mg": ("sodiumContent", "mg"),
}


def _nutrient(raw, want: str) -> float | None:
    """'1,250 mg' -> 1250.0; converts g<->mg and kJ->kcal. None if missing."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = re.search(rf"({_NUMBER})\s*([a-zµ]*)", str(raw), re.I)
    if not m:
        return None
    val = _parse_number(m.group(1))
    if val is None:
        return None
    unit = m.group(2).lower()
    if want == "mg" and unit == "g":
        val *= 1000
    elif want == "g" and unit in ("mg", "µg"):
        val /= 1000 if unit == "mg" else 1_000_000
    elif want == "kcal" and unit == "kj":
        val /= 4.184
    return round(val, 2)


def _nutrition_from(node) -> dict:
    """Per-serving nutrition. Missing values are None, not 0."""
    nut_node = node.get("nutrition") or {}
    if isinstance(nut_node, list):
        nut_node = nut_node[0] if nut_node else {}
    if not isinstance(nut_node, dict):
        nut_node = {}
    out: dict = {}
    for field, (key, unit) in _NUTRITION_FIELDS.items():
        raw = nut_node.get(key)
        if raw is None and key == "calories":
            raw = nut_node.get("Calories")
        out[field] = _nutrient(raw, unit)
    if out["calories"] is not None:
        out["calories"] = int(round(out["calories"]))
    return out


def _tags_from(node) -> str:
    parts: list[str] = []
    for key in ("keywords", "recipeCuisine", "recipeCategory", "suitableForDiet"):
        val = node.get(key)
        if not val:
            continue
        values = val if isinstance(val, list) else [val]
        for v in values:
            # keywords usually arrive as one "a, b, c" string
            parts += str(v).split(",")
    cleaned = (clean_text(p) for p in parts)
    # schema.org diet URLs -> "VeganDiet"
    cleaned = (p.rsplit("/", 1)[-1] for p in cleaned if p)
    return ",".join(dict.fromkeys(cleaned))


def _first_str(value) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl") or value.get("name")
    return value if isinstance(value, str) else None


# --------------------------------------------------------------------------
# Main entry points
# --------------------------------------------------------------------------

def parse_recipe_node(node: dict, source_url: str = "") -> dict:
    ingredients = []
    raw_ings = node.get("recipeIngredient") or node.get("ingredients") or []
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
    if total is None and (prep or cook):
        total = (prep or 0) + (cook or 0)

    category = (node.get("recipeCategory")
                or node.get("recipeCuisine") or "Imported")
    if isinstance(category, list):
        category = str(category[0]) if category else "Imported"

    title = clean_text(node.get("name"))
    url = _first_str(node.get("url")) or source_url

    return {
        "title": title or "Imported recipe",
        "url": url,
        "image_url": _first_str(node.get("image")),
        "author": clean_text(_first_str(node.get("author")) or ""),
        "description": clean_text(node.get("description")),
        "category": clean_text(category) or "Imported",
        "tags": _tags_from(node),
        "servings": int(_first_number(node.get("recipeYield")) or 0) or None,
        "prep_minutes": prep or 0,
        "cook_minutes": cook or 0,
        "total_minutes": total or 0,
        "ingredients": ingredients,
        "steps": steps,
        "nutrition": _nutrition_from(node),
    }


def parse_html(html: str, source_url: str = "") -> dict:
    # Gather Recipe nodes from *every* JSON-LD block, then rank them together,
    # so a teaser recipe in an early <script> can't beat the real one.
    nodes: list[dict] = []
    for block in extract_json_ld(html):
        nodes += find_recipe_nodes(block)
    nodes = [n for n in nodes
             if n.get("recipeIngredient") or n.get("ingredients")]
    nodes.sort(key=_recipe_score, reverse=True)

    markup_type, node = "JSON-LD", (nodes[0] if nodes else None)
    if node is None:
        md = extract_microdata(html)
        if md is not None and md["recipeIngredient"]:
            markup_type, node = "microdata", md
    if node is None:
        raise SchemaParseError(
            "No schema.org Recipe markup (JSON-LD or microdata) with "
            "ingredients found on the page.")

    parsed = parse_recipe_node(node, source_url)
    parsed["markup_type"] = markup_type
    if not parsed["ingredients"]:
        raise SchemaParseError("Recipe markup found, but it lists no ingredients.")
    return parsed


def parse_url(url: str) -> dict:
    return parse_html(fetch_html(url), source_url=url)
