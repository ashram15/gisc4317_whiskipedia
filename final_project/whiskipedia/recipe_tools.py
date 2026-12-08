import re
from database import connect, get_recipe


# --- 1. SEARCH & FILTER (REGEX + FOLDER FILTER) ---
def search_recipes(pattern: str, folder_id: int = None) -> list[dict]:
    """Filter by folder and match recipes using re.search()."""
    with connect() as conn:
        if folder_id is not None:
            rows = conn.execute("SELECT * FROM recipes WHERE folder_id = ?", (folder_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM recipes").fetchall()

    matches = []
    for row in rows:
        text = f"{row['title']} {row['cleaned_text']} {row['raw_text']}"
        if re.search(pattern, text, re.IGNORECASE):
            matches.append(dict(row))
    return matches


# --- 2. BAG-OF-WORDS & DOCUMENT-TERM MATRIX (DTM) ---
def build_dtm() -> tuple[list[str], dict[int, list[int]]]:
    """
    Build a vocabulary and Document-Term Matrix from all saved recipes.
    Each recipe's cleaned_text is a unit of analysis in the corpus.
    Returns (vocabulary, {recipe_id: count_vector}).
    """
    with connect() as conn:
        rows = conn.execute("SELECT id, cleaned_text FROM recipes").fetchall()

    # Create sorted vocabulary of unique terms across the corpus
    vocab = sorted({word for row in rows for word in (row["cleaned_text"] or "").split()})

    # Build a count vector for each document (row = document, col = term)
    dtm = {}
    for row in rows:
        words = (row["cleaned_text"] or "").split()
        dtm[row["id"]] = [words.count(term) for term in vocab]

    return vocab, dtm


# --- 3. SERVING SCALER (REGEX + STRUCTURED) ---
def scale_text_quantities(text: str, factor: float) -> str:
    """Use re.sub() to find numbers (\d+ with optional decimals) and multiply by factor."""
    def multiply(match):
        val = float(match.group()) * factor
        return f"{val:g}"  # Drops unnecessary trailing zeros (e.g., 4.0 -> '4')

    return re.sub(r"\d+(\.\d+)?", multiply, text)


def scale_recipe(recipe_id: int, target_servings: float) -> list[dict]:
    """Scale stored ingredient quantities for a recipe based on target servings."""
    data = get_recipe(recipe_id)
    if not data:
        return []

    base_servings = data["recipe"]["servings"] or 1.0
    factor = target_servings / base_servings

    return [
        {
            "name": ing["name"],
            "quantity": round(ing["quantity"] * factor, 2),
            "unit": ing["unit"],
        }
        for ing in data["ingredients"]
    ]


# --- 4. NUTRITION VIEWER ---
def get_nutrition(recipe_id: int) -> dict | None:
    """Retrieve stored nutrition facts for a recipe from sqlite3."""
    data = get_recipe(recipe_id)
    return data["nutrition"] if data else None


# --- QUICK STANDALONE TEST ---
if __name__ == "__main__":
    print("Regex search for 'garlic':", [r["title"] for r in search_recipes(r"garlic")])

    vocab, dtm = build_dtm()
    print("Vocabulary:", vocab)
    print("DTM:", dtm)

    print("Scaled text (2x):", scale_text_quantities("2.5 cups flour and 1 tsp salt", 2))
    print("Scaled recipe #1 (4 servings):", scale_recipe(1, 4))
    print("Nutrition #1:", get_nutrition(1))