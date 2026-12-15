from __future__ import annotations

import sys
from pathlib import Path

# Add project root to import path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import schema_parser as sp

# Representative JSON LD fixture for offline parser tests
FIXTURE_JSONLD = """
{
  "@context": "https://schema.org",
  "@graph": [
    {"@type": "WebPage", "name": "The best waffles ever",
     "url": "https://example.test/waffles"},
    {"@type": ["Recipe", "SomethingElse"],
     "name": "  Fluffy   Sunday Waffles ",
     "url": "https://example.test/waffles",
     "image": [{"@type": "ImageObject", "url": "https://img.test/waffle.jpg"}],
     "author": {"@type": "Person", "name": "Jane Doe"},
     "description": "Crisp outside, custard inside.",
     "recipeCategory": "Breakfast",
     "recipeCuisine": "American",
     "keywords": ["waffles", "brunch"],
     "recipeYield": ["4 servings", "8 waffles"],
     "prepTime": "PT15M",
     "cookTime": "PT25M",
     "nutrition": {"@type": "NutritionInformation", "calories": "312 kcal",
                   "proteinContent": "7 g", "carbohydrateContent": "41 g",
                   "fatContent": "12.5 g", "fiberContent": "2 g",
                   "sodiumContent": "340 mg"},
     "recipeIngredient": [
        "2 cups all-purpose flour",
        "1 ½ cups whole milk",
        "3/4 cup melted butter, cooled",
        "2 large eggs",
        "¼ tsp fine salt",
        "Salt to taste"
     ],
     "recipeInstructions": [
        {"@type": "HowToSection", "name": "The batter",
         "itemListElement": [
            {"@type": "HowToStep", "text": "Whisk flour, sugar and salt."},
            {"@type": "HowToStep", "text": "Whisk in milk, eggs and butter."}]},
        {"@type": "HowToSection", "name": "Cooking",
         "itemListElement": [
            {"@type": "HowToStep", "text": "Pour batter onto a hot iron."}]}
     ]}
  ]
}
"""


# Verifies offline JSON LD extraction, fractions, durations, and nutrition
def offline_checks() -> None:
    node = sp.find_recipe_nodes(sp.extract_json_ld(
        f"<html><head><script type=\"application/ld+json\">{FIXTURE_JSONLD}"
        "</script></head><body>hello</body></html>"))[0]
    p = sp.parse_recipe_node(node, "https://example.test/waffles")

    assert p["title"] == "Fluffy Sunday Waffles", p["title"]
    assert p["servings"] == 4, p["servings"]
    assert p["prep_minutes"] == 15 and p["cook_minutes"] == 25, (p["prep_minutes"], p["cook_minutes"])
    assert "jane doe" == (p["author"] or "").lower(), p["author"]
    assert "waffles,brunch,American,Breakfast" == p["tags"], p["tags"]
    assert p["image_url"] == "https://img.test/waffle.jpg"

    ings = p["ingredients"]
    assert ings[0] == (2.0, "cup", "all-purpose flour"), ings[0]
    assert ings[1] == (1.5, "cup", "whole milk"), ings[1]
    assert ings[2] == (0.75, "cup", "melted butter, cooled"), ings[2]
    assert ings[4] == (0.25, "tsp", "fine salt"), ings[4]
    assert ings[5] == (None, "", "Salt to taste"), ings[5]

    assert p["steps"] == ["Whisk flour, sugar and salt.",
                          "Whisk in milk, eggs and butter.",
                          "Pour batter onto a hot iron."], p["steps"]
    nut = p["nutrition"]
    assert (nut["calories"], nut["protein_g"], nut["carbs_g"],
            nut["fat_g"]) == (312, 7.0, 41.0, 12.5), nut

    n2 = {"name": "Rice", "recipeYield": 6, "prepTime": "10 minutes",
          "totalTime": "30 min", "recipeIngredient": ["1 cup rice", "2 cups water"],
          "recipeInstructions": "Boil, then simmer covered for 15 minutes."}
    q = sp.parse_recipe_node(n2)
    assert (q["prep_minutes"], q["cook_minutes"]) == (10, 20), (q["prep_minutes"], q["cook_minutes"])
    assert len(q["steps"]) == 1

    cases = {
        "2 tbsp butter": (2.0, "tbsp", "butter"),
        "8 oz sharp cheddar, shredded": (8.0, "oz", "sharp cheddar, shredded"),
        "2-3 cups spinach": (2.0, "cup", "spinach"),
        "1/2 cup sugar": (0.5, "cup", "sugar"),
        "2 1/4 tsp yeast": (2.25, "tsp", "yeast"),
        "3 large eggs, beaten": (3.0, "", "large eggs, beaten"),
    }
    for text, want in cases.items():
        got = sp.split_ingredient(text)
        assert got == want, f"{text!r}: {got} != {want}"

    print("OFFLINE OK   — fixture JSON-LD, durations, fractions, nutrition")


# Fetches live recipe sites and prints parsed summary fields
def live_checks(urls: list[str]) -> int:
    ok = 0
    for url in urls:
        try:
            p = sp.parse_url(url)
        except Exception as exc:
            print(f"LIVE FAIL    {url}\n             -> {exc}")
            continue
        ok += 1
        print(f"LIVE OK      {p['title']!r} ({p['markup_type']})")
        print(f"             servings={p['servings']} prep={p['prep_minutes']}m "
              f"cook={p['cook_minutes']}m ingredients={len(p['ingredients'])} "
              f"steps={len(p['steps'])}")
        print(f"             nutrition={p['nutrition']}")
    return ok


# Runs offline fixture tests followed by live recipe site checks
def main() -> int:
    offline_checks()
    live = live_checks([
        "https://www.allrecipes.com/recipe/10813/best-chocolate-chip-cookies/",
        "https://www.simplyrecipes.com/recipes/perfect_guacamole/",
        "https://www.bbcgoodfood.com/recipes/classic-victoria-sandwich-recipe",
    ])
    print(f"\n{live}/3 live parses succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())