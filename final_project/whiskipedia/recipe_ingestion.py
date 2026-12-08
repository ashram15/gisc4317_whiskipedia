import json
import re
import urllib.request
import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer
from database import init_db, create_folder, save_recipe

nltk.download("stopwords", quiet=True)
STOP_WORDS = set(stopwords.words("english"))
STEMMER = PorterStemmer()


def fetch_recipe_from_url(url: str) -> dict:
    """Find recipe details in a webpage's JSON-LD data."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req).read().decode("utf-8", errors="ignore")

    blocks = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.IGNORECASE,
    )

    for block in blocks:
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue

        items = data if isinstance(data, list) else [data]
        candidates = []
        for item in items:
            if isinstance(item, dict):
                candidates.extend(item.get("@graph", []))
                candidates.append(item)

        for item in candidates:
            if not isinstance(item, dict):
                continue
            item_type = item.get("@type", "")
            is_recipe = item_type == "Recipe" or (isinstance(item_type, list) and "Recipe" in item_type)
            if is_recipe:
                return {
                    "title": item.get("name", "Untitled"),
                    "servings": _extract_servings(str(item.get("recipeYield", "1"))),
                    "raw_ingredients": item.get("recipeIngredient", []),
                    "raw_instructions": _format_instructions(item.get("recipeInstructions", "")),
                }

    return 0

def _format_instructions(raw_inst) -> str:
    """Convert recipe instructions to text."""
    if isinstance(raw_inst, str):
        return raw_inst
    if isinstance(raw_inst, list):
        steps = []
        for step in raw_inst:
            if isinstance(step, str):
                steps.append(step)
            elif isinstance(step, dict) and "text" in step:
                steps.append(step["text"])
        return "\n".join(steps)
    return str(raw_inst)

def clean_raw_text(text: str) -> str:
    """Remove HTML tags and extra spaces."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[hH][1-4][^>]*>.*?</[hH][1-4]>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_servings(yield_text: str) -> float:
    """Get the first number from serving text."""
    m = re.search(r"(\d+(?:\.\d+)?)", yield_text)
    return float(m.group(1)) if m else 1.0


def parse_ingredient(line: str) -> tuple:
    """Read an ingredient line as (name, quantity, unit)."""
    line = clean_raw_text(line)
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?\s+(.*)$", line)
    if m:
        qty = float(m.group(1))
        unit = m.group(2) or ""
        name = m.group(3).strip()
        return (name, qty, unit)
    return (line, 1.0, "")


def normalize_search_text(text: str) -> str:
    """Prepare text for recipe search."""
    text = re.sub(r"[^\w\s]", "", text.lower())
    tokens = text.split()
    cleaned = [STEMMER.stem(w) for w in tokens if w not in STOP_WORDS]
    return " ".join(cleaned)


def run_ingestion(source: str, is_url: bool = True) -> dict:
    """Create a recipe draft from a URL or entered text."""
    if is_url:
        raw = fetch_recipe_from_url(source)
        source_url = source
    else:
        raw = {
            "title": "Manual Recipe",
            "servings": 1.0,
            "raw_ingredients": [],
            "raw_instructions": source,
        }
        source_url = ""

    instructions = clean_raw_text(raw["raw_instructions"])
    ingredients = [parse_ingredient(line) for line in raw["raw_ingredients"]]
    raw_combined = f"{raw['title']} {' '.join(raw['raw_ingredients'])} {instructions}"

    return {
        "title": raw["title"],
        "source_url": source_url,
        "servings": raw["servings"],
        "raw_text": raw_combined,
        "cleaned_text": normalize_search_text(raw_combined),
        "instructions": instructions,
        "ingredients": ingredients,
        "nutrition": None,
    }


if __name__ == "__main__":
    init_db()

    draft = {
        "title": "Simple Tomato Pasta",
        "source_url": "https://example.com/tomato-pasta",
        "servings": 2.0,
        "raw_ingredients": ["200 g pasta", "3 cloves garlic", "2 tbsp olive oil"],
        "raw_instructions": "<h1>Steps</h1> Boil the pasta. Saute garlic in olive oil.",
    }

    parsed_ingredients = [parse_ingredient(i) for i in draft["raw_ingredients"]]
    cleaned_instructions = clean_raw_text(draft["raw_instructions"])
    search_text = normalize_search_text(f"{draft['title']} {cleaned_instructions}")

    print("Parsed for user verification:", parsed_ingredients)
    print("Search text:", search_text)

    folder_id = create_folder("Quick Meals")
    rid = save_recipe(
        title=draft["title"],
        source_url=draft["source_url"],
        servings=draft["servings"],
        raw_text=draft["raw_instructions"],
        cleaned_text=search_text,
        instructions=cleaned_instructions,
        ingredients=parsed_ingredients,
        folder_id=folder_id,
    )
    print(f"Saved recipe with ID: {rid}")