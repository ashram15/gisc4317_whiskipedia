import re
from pathlib import Path

import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer

from ai_parser import AIError, ai_parse_recipe, load_api_key
from schema_parser import SchemaParseError, parse_html, parse_url, split_ingredient

nltk.download("stopwords", quiet=True)
STOP_WORDS = set(stopwords.words("english"))
STEMMER = PorterStemmer()


def clean_raw_text(text: str) -> str:
    """Strip <script>, <style>, HTML headers, and remaining tags using re.sub()."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[hH][1-4][^>]*>.*?</[hH][1-4]>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def preprocess_nlp(text: str) -> str:
    """Remove punctuation and stop words, then stem terms for search/DTM."""
    text = re.sub(r"[^\w\s]", "", text.lower())
    tokens = text.split()
    cleaned = [STEMMER.stem(w) for w in tokens if w not in STOP_WORDS]
    return " ".join(cleaned)


def parse_ingredient(line: str) -> tuple:
    """Split '2.5 cups flour' into (name, quantity, unit) -> ('flour', 2.5, 'cups')."""
    qty, unit, item = split_ingredient(clean_raw_text(line))
    return (item or line, qty if qty is not None else 1.0, unit)


def _numbered(steps) -> str:
    steps = [str(s).strip() for s in steps if str(s).strip()]
    return "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1))


def _draft_from_schema(parsed: dict) -> dict:
    """Stage 1 result: schema.org Recipe markup (JSON-LD or microdata)."""
    return {
        "title": parsed["title"],
        "source_url": parsed.get("url") or "",
        "servings": float(parsed.get("servings") or 1),
        "ingredients": [(item, qty, unit) for qty, unit, item in parsed["ingredients"]],
        "instructions": _numbered(parsed.get("steps") or []),
        "nutrition": parsed.get("nutrition") or {},
        "markup": f"schema.org ({parsed.get('markup_type', 'JSON-LD')})",
    }


def _draft_from_ai(parsed: dict) -> dict:
    """Stage 2 result: OpenAI extraction when no schema.org markup is usable."""
    return {
        "title": parsed["title"],
        "source_url": parsed.get("url") or "",
        "servings": float(parsed.get("servings") or 1),
        "ingredients": [(item, qty, unit) for qty, unit, item in parsed["ingredients"]],
        "instructions": _numbered(parsed.get("steps") or []),
        "nutrition": {k: v for k, v in (parsed.get("nutrition") or {}).items()
                      if v is not None},
        "markup": parsed.get("source") or "AI fallback",
    }


def _finalize_draft(draft: dict) -> dict:
    raw_combined = " ".join((
        draft["title"],
        " ".join(ingredient[0] for ingredient in draft["ingredients"]),
        draft["instructions"],
    ))
    draft["raw_text"] = raw_combined
    draft["cleaned_text"] = preprocess_nlp(raw_combined)
    return draft


def fetch_recipe_from_url(url: str) -> dict:
    """Try schema.org markup first; only if that fails, use the AI fallback."""
    try:
        return _draft_from_schema(parse_url(url))
    except SchemaParseError as schema_error:
        if not load_api_key():
            raise RuntimeError(
                f"{schema_error}\n\nThe AI fallback needs an OpenAI API key: add "
                "openai_key.txt next to app.py or set OPENAI_API_KEY."
            ) from schema_error
        try:
            return _draft_from_ai(ai_parse_recipe(url))
        except AIError as ai_error:
            raise RuntimeError(
                f"{schema_error}\n\nAI fallback failed: {ai_error}"
            ) from ai_error


def import_saved_page(path: str) -> dict:
    """Parse schema.org recipe markup from a locally saved HTML page."""
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    parsed = parse_html(html)
    draft = _draft_from_schema(parsed)
    draft["markup"] = f"saved page ({parsed['markup_type']})"
    return _finalize_draft(draft)


def import_pasted_text(text: str) -> dict:
    """Turn a pasted, optionally sectioned recipe into an editable draft."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("Paste a recipe title, ingredients, or instructions.")

    def heading(line: str, names: tuple[str, ...]) -> bool:
        normalized = line.lstrip("# ").strip().rstrip(":").strip().lower()
        return normalized in names

    title = "Imported recipe"
    if not heading(lines[0], ("ingredients", "ingredient", "instructions",
                              "instruction", "directions", "direction",
                              "method", "steps")):
        title = lines.pop(0).lstrip("# ").strip() or title

    ingredients = []
    instruction_lines = []
    section = None
    auto_ingredients = True
    for line in lines:
        if heading(line, ("ingredients", "ingredient")):
            section = "ingredients"
            continue
        if heading(line, ("instructions", "instruction", "directions",
                          "direction", "method", "steps")):
            section = "instructions"
            auto_ingredients = False
            continue
        if section == "instructions":
            instruction_lines.append(line)
            continue

        quantity, unit, name = split_ingredient(line)
        numbered_step = re.match(r"^\d+[.)]\s+", line) is not None
        if section == "ingredients" or (
            section is None and auto_ingredients and quantity is not None
            and not numbered_step
        ):
            ingredients.append((name, quantity if quantity is not None else 1.0, unit))
        else:
            if section is None:
                auto_ingredients = False
            instruction_lines.append(line)

    draft = {
        "title": title,
        "source_url": "",
        "servings": 1.0,
        "ingredients": ingredients,
        "instructions": _numbered(instruction_lines),
        "nutrition": {},
        "markup": "pasted text",
    }
    return _finalize_draft(draft)


def run_ingestion(source: str, is_url: bool = True) -> dict:
    """Run acquisition + parsing and return a draft for the GUI to verify."""
    if is_url:
        draft = fetch_recipe_from_url(source)
    else:
        draft = {
            "title": "Manual Recipe",
            "source_url": "",
            "servings": 1.0,
            "ingredients": [],
            "instructions": source,
            "nutrition": {},
            "markup": "manual entry",
        }

    return _finalize_draft(draft)


if __name__ == "__main__":
    draft = run_ingestion("https://www.bbcgoodfood.com/recipes/banana-bread")
    print("markup:", draft["markup"])
    print("title:", draft["title"], "| servings:", draft["servings"])
    print("ingredients:", draft["ingredients"][:3])
    print("nutrition:", draft["nutrition"])
