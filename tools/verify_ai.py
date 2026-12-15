from __future__ import annotations

import json
import sys
from pathlib import Path

# Add project root to import path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

from app import ai_parser

# Default live recipe URLs used for AI fallback smoke testing
DEFAULT_URLS = [
    "https://www.allrecipes.com/recipe/10813/best-chocolate-chip-cookies/",
    "https://www.simplyrecipes.com/recipes/perfect_guacamole/",
]


# Runs AI extraction on one URL and writes a sample JSON preview
def run(url: str) -> dict:
    print(f"== {url}")
    recipe = ai_parser.ai_parse_recipe(url)
    out_dir = ROOT / ".preview"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "ai_sample.json").write_text(
        json.dumps(recipe, indent=2, ensure_ascii=False), encoding="utf-8")

    assert recipe["title"], "missing title"
    assert recipe["ingredients"], "missing ingredients"
    assert all(isinstance(i, tuple) and len(i) == 3 for i in recipe["ingredients"])
    print(f"   title      : {recipe['title']}")
    print(f"   source     : {recipe['source']}")
    print(f"   servings   : {recipe['servings']}  category: {recipe['category']}")
    print(f"   times      : prep {recipe['prep_minutes']}m cook {recipe['cook_minutes']}m")
    print(f"   tags       : {recipe['tags']}")
    print(f"   nutrition  : {recipe['nutrition']}")
    for qty, unit, item in recipe["ingredients"][:4]:
        print(f"   ingredient : {qty}|{unit}|{item}")
    print(f"   … +{max(0, len(recipe['ingredients']) - 4)} more ingredients")
    print(f"   step 1     : {recipe['steps'][0][:90]}…"
          if recipe["steps"] else "   steps      : (none)")
    print("   → .preview/ai_sample.json")
    return recipe


# Runs AI extraction across CLI URLs or defaults and reports pass count
def main() -> int:
    urls = sys.argv[1:] or DEFAULT_URLS
    ok = 0
    for url in urls:
        try:
            run(url)
            ok += 1
        except Exception as exc:
            print(f"   FAIL: {type(exc).__name__}: {exc}")
    print(f"\n{ok}/{len(urls)} AI parses succeeded "
          f"(model {ai_parser.MODEL}, default effort)")
    return 0 if ok == len(urls) else 1


if __name__ == "__main__":
    raise SystemExit(main())