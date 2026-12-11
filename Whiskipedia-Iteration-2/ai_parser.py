from __future__ import annotations

import html as html_lib
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from schema_parser import FetchError, fetch_html, split_ingredient

API_URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-6-luna"
TEXT_BUDGETS = (45_000, 12_000, 8_000)
MAX_OUTPUT_TOKENS = 8_000
MAX_OUTPUT_TOKENS_CAP = 32_000
TIMEOUT_S = 240
# note: worst case is a few calls x TIMEOUT_S. Run ingestion on a worker
# thread so the GUI doesn't freeze while this waits.

KEY_FILE = Path(__file__).resolve().parent / "openai_key.txt"
KEY_HINT = (f"set OPENAI_API_KEY or put the key in {KEY_FILE.name} "
            f"in the same folder as ai_parser.py ({KEY_FILE.parent})")

_SYSTEM_PROMPT = """You extract recipes from webpage text for the Whiskipedia cookbook app.
Return ONLY one JSON object with EXACTLY these keys:
{"title": str,
 "servings": int or null,
 "category": str,            // one short word: Dessert/Breakfast/Dinner/Snack...
 "prep_minutes": int or null,
 "cook_minutes": int or null,
 "ingredients": [{"qty": number or null, "unit": str, "item": str}, ...],
 "steps": [str, ...],
 "nutrition": {"calories": number or null, "protein_g": number or null,
               "carbs_g": number or null, "fat_g": number or null,
               "fiber_g": number or null, "sugar_g": number or null,
               "cholesterol_mg": number or null, "sodium_mg": number or null}
              or null}   // per serving; grams except cholesterol/sodium in mg

Rules:
- quantities are decimal numbers (0.5 = 1/2); strip the number out of item
- unit lowercase and short: cup, tbsp, tsp, g, kg, ml, l, oz, lb, clove...
- if a value is not stated on the page use null / [] / ""
- never invent ingredients, steps or nutrition values
- output raw JSON only, no markdown fences"""


class AIError(Exception):
    pass


def load_api_key() -> str | None:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding="utf-8").strip() or None
    return None


def _page_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t\r\f\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


_SOCIAL_HOSTS = ("youtube.", "youtu.be", "instagram.", "tiktok.", "facebook.",
                 "twitter.", "x.com", "amzn.", "amazon.", "patreon.", "linktr.ee")


def _youtube_details(html: str) -> dict | None:
    """Title + description of a YouTube video page, or None if not YouTube.

    YouTube pages are a JavaScript app: the description lives inside the
    ytInitialPlayerResponse JSON in a <script>, which _page_text() strips,
    so the model used to see almost nothing.
    """
    m = re.search(r"ytInitialPlayerResponse\s*=\s*\{", html)
    if not m:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html, m.end() - 1)
    except ValueError:
        return None
    details = data.get("videoDetails") or {}
    desc = details.get("shortDescription") or ""
    if not desc:
        micro = (data.get("microformat") or {}).get("playerMicroformatRenderer") or {}
        desc = (micro.get("description") or {}).get("simpleText") or ""
    return {"title": details.get("title") or "", "description": desc}


def _recipe_link(text: str) -> str | None:
    """First link in a video description that isn't a social/shop link."""
    for link in re.findall(r"https?://[^\s)\]>\"']+", text):
        if not any(host in link.lower() for host in _SOCIAL_HOSTS):
            return link
    return None


def _recipe_window(text: str, budget: int) -> str:
    """Return at most `budget` chars, centred on the recipe card.

    Recipe blogs put a long story first, so cutting from the front tends to
    drop the recipe. Start a little before the first "Ingredients" heading.
    """
    if len(text) <= budget:
        return text
    m = re.search(r"(?im)^\s*ingredients\b", text) or re.search(r"(?i)ingredients", text)
    if not m:
        return text[:budget]
    start = max(0, m.start() - budget // 6)      # keep the title/yield above it
    return text[start:start + budget]


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
        return float(m.group()) if m else None


def _normalize(data: dict, url: str) -> dict:
    if not isinstance(data, dict):
        raise AIError("model returned a non-object JSON payload")

    ingredients: list[tuple[float | None, str, str]] = []
    for row in data.get("ingredients") or []:
        if isinstance(row, dict):
            qty = _num(row.get("qty"))
            unit = str(row.get("unit") or "").strip()
            item = " ".join(str(row.get("item") or "").split())
        elif isinstance(row, str):
            qty, unit, item = split_ingredient(row)
        else:
            continue
        if item:
            ingredients.append((qty, unit, item))

    if not ingredients:
        raise AIError("model payload listed no ingredients")

    steps = [" ".join(str(s).split()) for s in data.get("steps") or [] if str(s).strip()]
    nutrition: dict = {}
    nut_raw = data.get("nutrition")
    if isinstance(nut_raw, dict):
        nutrition = {key: _num(nut_raw.get(key))
                     for key in ("calories", "protein_g", "carbs_g", "fat_g",
                                 "fiber_g", "sugar_g", "cholesterol_mg",
                                 "sodium_mg")}

    title = " ".join(str(data.get("title") or "").split()) or "Imported recipe"
    servings = _num(data.get("servings"))
    prep = int(_num(data.get("prep_minutes")) or 0)
    cook = int(_num(data.get("cook_minutes")) or 0)
    return {
        "title": title,
        "url": url,
        "source": f"AI fallback ({MODEL})",
        "servings": int(servings) if servings else None,
        "category": str(data.get("category") or "").strip() or "Imported",
        "prep_minutes": prep,
        "cook_minutes": cook,
        "total_minutes": prep + cook,
        "ingredients": ingredients,
        "steps": steps,
        "nutrition": nutrition,
    }


def _clean_payload(content: str) -> str:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start:end + 1]
    return text


def _request(key: str, url: str, page_text: str, max_tokens: int) -> dict:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",
             "content": f"URL: {url}\n\nPAGE TEXT:\n{page_text}"},
        ],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": max_tokens,
    }
    req = Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        # OpenAI explains the problem in the body; str(exc) alone hides it.
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = (body.get("error") or {}).get("message") or ""
        except Exception:                                     # noqa: BLE001
            pass
        raise AIError(f"OpenAI returned HTTP {exc.code}: {detail or exc.reason}") from exc
    except Exception as exc:                                  # noqa: BLE001
        raise AIError(f"OpenAI request failed: {exc}") from exc


def ai_parse_html(html: str, url: str, *, api_key: str | None = None) -> dict:
    """Extract a recipe from already-downloaded HTML."""
    key = api_key or load_api_key()
    if not key:
        raise AIError(f"No OpenAI API key: {KEY_HINT}.")

    video = _youtube_details(html)
    if video is not None:
        page_text = (f"YOUTUBE VIDEO TITLE: {video['title']}\n\n"
                     f"VIDEO DESCRIPTION:\n{video['description']}").strip()
    else:
        page_text = _page_text(html)
    if not page_text:
        raise AIError("the page has no readable text")
    try:
        return _ai_extract(key, url, page_text)
    except AIError as exc:
        if video is None or "no ingredients" not in str(exc):
            raise
        hint = ("this video's description doesn't list the ingredients. Many "
                "YouTube cooks only say the recipe out loud, so there's nothing "
                "to import from the page.")
        link = _recipe_link(video["description"])
        if link:
            hint += f"\n\nThe description links to {link} — try importing that instead."
        raise AIError(hint) from exc


def _ai_extract(key: str, url: str, page_text: str) -> dict:

    last_error = "the model returned no usable recipe"
    max_tokens = MAX_OUTPUT_TOKENS
    tried: set[str] = set()
    for budget in TEXT_BUDGETS:
        text = _recipe_window(page_text, budget)
        if text in tried:            # short page: smaller budgets add nothing
            continue
        tried.add(text)
        for _ in range(2):
            body = _request(key, url, text, max_tokens)
            try:
                choice = body["choices"][0]
                content = choice["message"].get("content") or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise AIError(f"unexpected completion shape: {body}") from exc
            finish = choice.get("finish_reason")
            try:
                data = json.loads(_clean_payload(content))
            except json.JSONDecodeError:
                if finish == "length" and max_tokens < MAX_OUTPUT_TOKENS_CAP:
                    # Output was cut off: give it more room, same input.
                    max_tokens = min(max_tokens * 2, MAX_OUTPUT_TOKENS_CAP)
                    continue
                last_error = (
                    "the model's JSON came back incomplete "
                    f"(finish_reason={finish}, {len(text)} chars of page text)")
                break
            try:
                return _normalize(data, url)
            except AIError as exc:
                last_error = str(exc)
                break
    raise AIError(last_error)


def ai_parse_recipe(url: str, *, api_key: str | None = None) -> dict:
    """Download the page and extract a recipe from it."""
    try:
        html = fetch_html(url)
    except FetchError as exc:
        raise AIError(f"couldn't download the page: {exc}") from exc
    return ai_parse_html(html, url, api_key=api_key)
