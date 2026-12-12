from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from schema_parser import fetch_html, split_ingredient  # noqa: E402

API_URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-6-luna"
TEXT_CAP_CHARS = 45_000
TEXT_BUDGETS = (TEXT_CAP_CHARS, 12_000, 8_000)
TIMEOUT_S = 240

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
    import os
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    key_file = Path(__file__).resolve().parent / "openai_key.txt"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip() or None
    return None


def _page_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\r\f]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:TEXT_CAP_CHARS]


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"\d+(?:\.\d+)?", str(value))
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

    steps = [" ".join(str(s).split()) for s in data.get("steps") or [] if str(s).strip()]
    nutrition = None
    nut_raw = data.get("nutrition")
    if isinstance(nut_raw, dict):
        nutrition = {key: _num(nut_raw.get(key))
                     for key in ("calories", "protein_g", "carbs_g", "fat_g",
                                 "fiber_g", "sugar_g", "cholesterol_mg",
                                 "sodium_mg")}

    title = " ".join(str(data.get("title") or "").split()) or "Imported recipe"
    if not ingredients:
        raise AIError("model payload listed no ingredients")

    servings = _num(data.get("servings"))
    return {
        "title": title,
        "url": url,
        "source": f"AI fallback ({MODEL})",
        "servings": int(servings) if servings else None,
        "category": str(data.get("category") or "").strip() or "Imported",
        "prep_minutes": int(_num(data.get("prep_minutes")) or 0),
        "cook_minutes": int(_num(data.get("cook_minutes")) or 0),
        "ingredients": ingredients,
        "steps": steps,
        "nutrition": nutrition or {},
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


def _request(key: str, url: str, page_text: str) -> dict:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",
             "content": f"URL: {url}\n\nPAGE TEXT:\n{page_text}"},
        ],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": 8000,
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
    except Exception as exc:                                  # noqa: BLE001
        raise AIError(f"OpenAI request failed: {exc}") from exc


def ai_parse_recipe(url: str, *, api_key: str | None = None) -> dict:
    key = api_key or load_api_key()
    if not key:
        raise AIError(
            "No OpenAI API key: set OPENAI_API_KEY or create openai_key.txt "
            "beside the project root.")

    html = fetch_html(url)
    page_text = _page_text(html)
    last_error = "the model returned no usable recipe"
    for budget in TEXT_BUDGETS:
        text = page_text[:budget]
        if not text.strip():
            continue
        body = _request(key, url, text)
        try:
            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError) as exc:
            raise AIError(f"unexpected completion shape: {body}") from exc
        finish = choice.get("finish_reason")
        try:
            data = json.loads(_clean_payload(content))
        except json.JSONDecodeError:
            last_error = (
                "the model's JSON came back incomplete "
                f"(finish_reason={finish}, {len(text)} chars of page text)")
            continue
        try:
            return _normalize(data, url)
        except AIError as exc:
            last_error = str(exc)
            continue
    raise AIError(last_error)