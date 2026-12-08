import html as html_lib
import re

import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer

from ai_parser import KEY_HINT, AIError, ai_parse_html, load_api_key
from schema_parser import (FetchError, SchemaParseError, fetch_html,
                           parse_html, split_ingredient)


# Used only if NLTK's list can't be loaded or downloaded (e.g. offline).
_FALLBACK_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "has", "have", "if", "in", "into", "is", "it", "its", "of", "on", "or",
    "so", "than", "that", "the", "then", "there", "these", "this", "to",
    "until", "up", "was", "were", "will", "with", "you", "your",
}


def _load_stop_words() -> set:
    """Use the local copy; only hit the network the first time."""
    try:
        return set(stopwords.words("english"))
    except LookupError:
        pass
    try:
        nltk.download("stopwords", quiet=True)
        return set(stopwords.words("english"))
    except Exception:                                         # noqa: BLE001
        return set(_FALLBACK_STOP_WORDS)


STOP_WORDS = _load_stop_words()
STEMMER = PorterStemmer()

NUTRITION_KEYS = ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g",
                  "sugar_g", "cholesterol_mg", "sodium_mg")


def clean_raw_text(text: str) -> str:
    """Strip <script>, <style>, HTML headers, and remaining tags using re.sub()."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[hH][1-4][^>]*>.*?</[hH][1-4]>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def preprocess_nlp(text: str) -> str:
    """Remove punctuation and stop words, then stem terms for search/DTM."""
    text = re.sub(r"[^\w\s]", "", text.lower())
    tokens = text.split()
    cleaned = [STEMMER.stem(w) for w in tokens if w not in STOP_WORDS]
    return " ".join(cleaned)


def parse_ingredient(line: str) -> tuple:
    """Split '2.5 cups flour' into (name, quantity, unit) -> ('flour', 2.5, 'cup').

    Quantity is None when the line has none ("salt to taste"), the same as
    in drafts from run_ingestion(), so the GUI only has one case to handle.
    """
    qty, unit, item = split_ingredient(clean_raw_text(line))
    return (item or line, qty, unit)


def _numbered(steps) -> str:
    steps = [str(s).strip() for s in steps if str(s).strip()]
    return "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1))


def _draft(parsed: dict, markup: str) -> dict:
    """Turn either parser's output into the draft the GUI verifies."""
    nutrition = parsed.get("nutrition") or {}
    return {
        "title": parsed["title"],
        "source_url": parsed.get("url") or "",
        "servings": float(parsed.get("servings") or 1),
        "ingredients": [(item, qty, unit) for qty, unit, item in parsed["ingredients"]],
        "instructions": _numbered(parsed.get("steps") or []),
        # Missing values are left out (not 0), so "unknown" != "zero".
        "nutrition": {k: nutrition[k] for k in NUTRITION_KEYS
                      if nutrition.get(k) is not None},
        "category": parsed.get("category") or "Imported",
        "tags": parsed.get("tags") or "",
        "description": parsed.get("description") or "",
        "author": parsed.get("author") or "",
        "image_url": parsed.get("image_url"),
        "prep_minutes": parsed.get("prep_minutes") or 0,
        "cook_minutes": parsed.get("cook_minutes") or 0,
        "total_minutes": parsed.get("total_minutes") or 0,
        "markup": markup,
    }


BLOCKED_HINT = (
    "This site blocks downloads from apps, so it can't be imported by URL.\n"
    "Open the recipe in your browser, press Ctrl+S to save the page, then use "
    "Import → From saved web page.")


def fetch_recipe_from_url(url: str) -> dict:
    """Download once, then parse. Always raises RuntimeError on failure."""
    try:
        html = fetch_html(url)
    except FetchError as exc:
        msg = f"Couldn't download the page.\n\n{exc}"
        if re.search(r"HTTP (401|403|429)\b", str(exc)):
            msg += f"\n\n{BLOCKED_HINT}"
        raise RuntimeError(msg) from exc
    return recipe_from_html(html, url)


def _saved_page_url(html: str) -> str:
    """Original URL of a page saved from a browser, if it recorded one."""
    m = re.search(r"<!--\s*saved from url=\(\d+\)(\S+?)\s*-->", html, re.I)
    if m:
        return m.group(1)
    for tag in re.findall(r"<(?:link|meta)\b[^>]*>", html, re.I):
        if re.search(r"""rel=["']?canonical|property=["']og:url""", tag, re.I):
            href = re.search(r"""(?:href|content)=["']([^"']+)""", tag, re.I)
            if href and href.group(1).startswith("http"):
                return html_lib.unescape(href.group(1))
    return ""


def import_saved_page(path: str) -> dict:
    """Import a page the user saved from their browser (Ctrl+S)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            html = fh.read()
    except OSError as exc:
        raise RuntimeError(f"Couldn't open that file.\n\n{exc}") from exc
    return _finish(recipe_from_html(html, _saved_page_url(html)))


def import_pasted_text(text: str) -> dict:
    """Turn recipe text copied from anywhere into a draft (needs the AI)."""
    text = text.strip()
    if not load_api_key():
        # No AI: drop the text in so the user can tidy it up by hand.
        draft = _draft({"title": "Pasted recipe", "ingredients": [], "steps": []},
                       "pasted text (no AI key, edit by hand)")
        draft["instructions"] = text
        return _finish(draft)
    try:
        parsed = ai_parse_html(f"<pre>{html_lib.escape(text)}</pre>", "")
    except AIError as exc:
        raise RuntimeError(f"Couldn't read a recipe from that text: {exc}") from exc
    return _finish(_draft(parsed, parsed.get("source") or "AI (pasted text)"))


def recipe_from_html(html: str, url: str = "") -> dict:
    """Schema.org markup first, AI fallback second."""
    try:
        parsed = parse_html(html, source_url=url)
        return _draft(parsed, f"schema.org ({parsed.get('markup_type', 'JSON-LD')})")
    except SchemaParseError as schema_error:
        if not load_api_key():
            raise RuntimeError(
                f"{schema_error}\n\nThe AI fallback needs an OpenAI API key: {KEY_HINT}."
            ) from schema_error
        try:
            parsed = ai_parse_html(html, url)
        except AIError as ai_error:
            raise RuntimeError(
                f"{schema_error}\n\nAI fallback failed: {ai_error}"
            ) from ai_error
        return _draft(parsed, parsed.get("source") or "AI fallback")


def run_ingestion(source: str, is_url: bool = True) -> dict:
    """Run acquisition + parsing and return a draft for the GUI to verify."""
    if is_url:
        draft = fetch_recipe_from_url(source)
    else:
        draft = _draft({"title": "Manual Recipe", "ingredients": [], "steps": []},
                       "manual entry")
        draft["instructions"] = source
    return _finish(draft)


def _finish(draft: dict) -> dict:
    """Add the search text fields every draft carries."""
    raw_combined = " ".join((
        draft["title"],
        " ".join(ing[0] for ing in draft["ingredients"]),
        draft["instructions"],
    ))
    draft["raw_text"] = raw_combined
    draft["cleaned_text"] = preprocess_nlp(raw_combined)
    return draft


if __name__ == "__main__":
    draft = run_ingestion("https://www.bbcgoodfood.com/recipes/banana-bread")
    print("markup:", draft["markup"])
    print("title:", draft["title"], "| servings:", draft["servings"])
    print("ingredients:", draft["ingredients"][:3])
    print("nutrition:", draft["nutrition"])
