from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSpinBox)

from app import db as dbm
from app.ui_loader import load_ui

# Stage delays and offline demo recipe payloads for URL import
_STAGE_MS = [650, 750, 0, 500, 450]

SAMPLE_PARSE = {
    "title": "Copycat Panera Broccoli Cheddar Soup",
    "servings": 6,
    "category": "Weeknight dinners",
    "url": "https://www.allrecipes.com/recipe/13321/broccoli-cheddar-soup/",
    "ingredients": [
        (2.0, "tbsp", "butter"), (1, "", "yellow onion, diced"),
        (2, "", "garlic cloves, minced"), (3.0, "cup", "broccoli florets, chopped"),
        (1.0, "carrot", "grated"), (3.0, "cup", "chicken or vegetable broth"),
        (2.0, "cup", "half-and-half"), (8.0, "oz", "sharp cheddar, shredded"),
        (0.25, "tsp", "nutmeg"), (1.0, "tsp", "Dijon mustard"),
    ],
    "steps": [
        "Sweat onion in butter until translucent; add garlic for 30 seconds.",
        "Add broth, broccoli and carrot; simmer 12 minutes until tender.",
        "Stir in half-and-half, Dijon and nutmeg; heat gently (do not boil).",
        "Blend a ladleful and stir it back for body, or blend half the pot.",
        "Off heat, fold in cheddar until melted. Season and serve with bread.",
    ],
}


# Background thread that fetches and parses schema Recipe markup
class _FetchWorker(QThread):
    found = Signal(int, object, str)

    def __init__(self, url: str, run_id: int):
        super().__init__()
        self.url = url
        self.run_id = run_id

    def run(self) -> None:
        try:
            from app import schema_parser
            self.found.emit(self.run_id, schema_parser.parse_url(self.url), "")
        except Exception as exc:
            self.found.emit(self.run_id, None,
                            str(exc) or exc.__class__.__name__)


# Background thread for the OpenAI recipe extraction fallback
class _AIWorker(QThread):
    found = Signal(int, object, str)

    def __init__(self, url: str, run_id: int):
        super().__init__()
        self.url = url
        self.run_id = run_id

    def run(self) -> None:
        try:
            from app import ai_parser
            self.found.emit(self.run_id, ai_parser.ai_parse_recipe(self.url), "")
        except Exception as exc:
            self.found.emit(self.run_id, None,
                            str(exc) or exc.__class__.__name__)


# Formats ingredient tuples as pipe delimited verification lines
def _fmt_ingredients(ings) -> str:
    lines = []
    for row in ings:
        q, u, item = (row + ("", ""))[:3] if isinstance(row, tuple) else row
        if q is None:
            qty = ""
        elif isinstance(q, (int, float)):
            qty = f"{q:g}"
        else:
            qty = str(q)
        lines.append(f"{qty}|{u}|{item}")
    return "\n".join(lines)


# Drives the URL recipe import pipeline and user verification form
class ImporterController:
    # Loads import_view and connects fetch, reparse, confirm, and cancel actions
    def __init__(self, dbm_conn, on_saved: Callable[[int], None],
                 cancel: Callable[[], None] | None = None):
        self.db = dbm_conn
        self._on_saved_cb = on_saved
        self._run_id = 0
        self._workers: list[_FetchWorker] = []

        self.w = load_ui("import_view.ui")
        url_box: QLineEdit = self.w.findChild(QLineEdit, "UrlBox")
        fetch_btn: QPushButton = self.w.findChild(QPushButton, "FetchButton")
        reparse_btn: QPushButton = self.w.findChild(QPushButton, "ReparseButton")
        confirm_btn: QPushButton = self.w.findChild(QPushButton, "ConfirmImportButton")

        self.pipeline = self._find("PipelineWidget")
        self.status: QLabel | None = self.w.findChild(QLabel, "PipelineStatusLabel")
        self.error_banner: QLabel = self.w.findChild(QLabel, "ImportErrorLabel")
        self.verify_card = self._find("VerifyCard")
        self.title_box: QLineEdit = self.w.findChild(QLineEdit, "VerifyTitleBox")
        self.servings_spin: QSpinBox = self.w.findChild(QSpinBox, "VerifyServingsSpin")
        self.category_box: QLineEdit = self.w.findChild(QLineEdit, "VerifyCategoryBox")
        self.ingredients_edit: QPlainTextEdit = self.w.findChild(QPlainTextEdit, "VerifyIngredientsEdit")
        self.steps_edit: QPlainTextEdit = self.w.findChild(QPlainTextEdit, "VerifyStepsEdit")

        if self.pipeline is not None:
            self.pipeline.setStages(dbm.PIPELINE_STAGES)

        self.url_box = url_box
        fetch_btn.clicked.connect(self.start)
        reparse_btn.clicked.connect(lambda: self.start(fast=True))
        confirm_btn.clicked.connect(self._confirm)
        url_box.returnPressed.connect(self.start)

        if cancel is not None:
            close_btn: QPushButton | None = self.w.findChild(QPushButton, "pushButton")
            if close_btn is not None:
                close_btn.clicked.connect(cancel)

        self.error_banner.setVisible(False)
        self.verify_card.setVisible(False)
        self._current = None

    # Finds a child widget by object name
    def _find(self, name: str):
        from PySide6.QtWidgets import QWidget
        return self.w.findChild(QWidget, name)

    # Updates optional pipeline status text when present in the form
    def _status(self, text: str) -> None:
        if self.status is not None:
            self.status.setText(text)

    # Marks an optional pipeline stage indicator when present
    def _stage(self, idx: int, state: str) -> None:
        if self.pipeline is not None:
            self.pipeline.setState(idx, state)

    # Returns the root importer widget
    def widget(self):
        return self.w

    # Validates the entered URL and starts schema fetch or demo import
    def start(self, fast: bool = False, demo: bool = False) -> None:
        url = self.url_box.text().strip()
        if not url or ("." not in url and "://" not in url):
            self.error_banner.setText(
                "That doesn't look like a URL — paste a full recipe-site or "
                "YouTube link, or enter the recipe manually (New recipe).")
            self.error_banner.setVisible(True)
            return

        if demo:
            parse = dict(SAMPLE_PARSE, url=url or SAMPLE_PARSE["url"])
            self._run_pipeline(parse, fast=fast)
            return

        self._run_id += 1
        run_id = self._run_id
        if self.pipeline is not None:
            self.pipeline.reset()
        self.error_banner.setVisible(False)
        self.verify_card.setVisible(False)

        fetch_btn: QPushButton = self.w.findChild(QPushButton, "FetchButton")
        fetch_btn.setEnabled(False)

        # Route YouTube links straight to AI extraction because YouTube has no Recipe schema markup
        from app import ai_parser
        if ai_parser._youtube_video_id(url):
            self._fetched(run_id, None, "YouTube video detected")
            return

        self._status(f"Fetching recipe markup from {url} …")
        self._stage(0, "active")

        worker = _FetchWorker(url, run_id)
        self._workers.append(worker)
        worker.found.connect(self._fetched)
        worker.finished.connect(
            lambda w=worker: (self._workers.remove(w) if w in self._workers
                              else None))
        worker.start()

    # Handles schema parse results or triggers the AI fallback stage
    def _fetched(self, run_id: int, parse, err: str) -> None:
        if run_id != self._run_id:
            return
        fetch_btn: QPushButton = self.w.findChild(QPushButton, "FetchButton")
        if parse:
            parse.setdefault("url", self.url_box.text().strip())
            self._run_pipeline(parse, fetched=True)
            return

        from app import ai_parser
        message = err or "No schema.org Recipe markup found on that page."
        self._stage(0, "done")
        if ai_parser.load_api_key() is None:
            self._stage(1, "error")
            self.verify_card.setVisible(False)
            self.error_banner.setText(
                f"{message} No OpenAI API key is configured. "
                "Please try again or use an alternative recipe.")
            self.error_banner.setVisible(True)
            self._status("Could not import this recipe.")
            fetch_btn.setEnabled(True)
            return

        self._run_id += 1
        ai_run = self._run_id
        self._stage(1, "active")
        self._status(
            f"No schema markup ({message}) — AI fallback: gpt-6-luna is "
            "reading the page…")
        worker = _AIWorker(self.url_box.text().strip(), ai_run)
        self._workers.append(worker)
        worker.found.connect(self._ai_fetched)
        worker.finished.connect(
            lambda w=worker: (self._workers.remove(w) if w in self._workers
                              else None))
        worker.start()

    # Handles AI fallback completion or displays a clear retry error
    def _ai_fetched(self, run_id: int, parse, err: str) -> None:
        if run_id != self._run_id:
            return
        fetch_btn: QPushButton = self.w.findChild(QPushButton, "FetchButton")
        if parse:
            parse.setdefault("url", self.url_box.text().strip())
            self._run_pipeline(parse, fetched=True, via="AI")
        else:
            self._stage(1, "error")
            self.verify_card.setVisible(False)
            detail = f" ({err})" if err else ""
            self.error_banner.setText(
                f"Could not extract a recipe from this URL{detail}. "
                "Please try again or use an alternative recipe.")
            self.error_banner.setVisible(True)
            self._status("Recipe extraction failed.")
            fetch_btn.setEnabled(True)

    # Steps through ingestion stages and reveals editable verification fields
    def _run_pipeline(self, parse: dict, fast: bool = False,
                      fetched: bool = False, via: str = "schema") -> None:
        self._run_id += 1
        run_id = self._run_id
        self._current = parse
        self.error_banner.setVisible(False)
        self.verify_card.setVisible(False)

        fetch_btn: QPushButton = self.w.findChild(QPushButton, "FetchButton")
        fetch_btn.setEnabled(False)

        if via == "AI":
            parsed_msg = (f"AI fallback parser ({self._current.get('source', 'GPT')}) "
                          "extracted the recipe ✓ — please verify, then save.")
        else:
            parsed_msg = ("Recipe schema markup parsed ✓ — please verify the "
                          "fields below, then save.")

        def status(text: str) -> None:
            self._status(text)

        def stage(idx: int, state: str) -> None:
            if run_id == self._run_id:
                self._stage(idx, state)

        def chain(idx: int) -> None:
            if run_id != self._run_id or idx >= len(dbm.PIPELINE_STAGES):
                return
            if idx > 0:
                stage(idx - 1, "done")
            stage(idx, "active")

            if idx == 0:
                status(f"Fetching recipe markup from {parse['url']} …")
            elif idx == 1:
                status("No usable schema markup on this page — engaging AI fallback parser…")
            elif idx == 2:
                status("Parsed! Please verify the fields below, then save.")
                self._reveal(parse)
                fetch_btn.setEnabled(True)
                return
            elif idx == 3:
                status("Cleaning quantities, units and duplicates…")
            else:
                status("Storing in the local database…")

            delay = 0 if fast else _STAGE_MS[idx + 1] if idx + 1 < len(_STAGE_MS) else 350
            QTimer.singleShot(delay, lambda: chain(idx + 1))

        if self.pipeline is not None:
            self.pipeline.reset()
        if fetched:
            stage(0, "done")
            stage(1, "done")
            status(parsed_msg)
            QTimer.singleShot(0 if fast else 450,
                              lambda: self._reveal_verified(run_id, parse,
                                                            fetch_btn,
                                                            status_msg=parsed_msg))
            return
        chain(0)

    # Reveals verified fields once network parsing finishes
    def _reveal_verified(self, run_id: int, parse: dict, fetch_btn,
                         status_msg: str = "") -> None:
        if run_id != self._run_id:
            return
        self._stage(2, "active")
        self._status(status_msg or
                     "Parsed! Please verify the fields below, then save.")
        self._reveal(parse)
        fetch_btn.setEnabled(True)

    # Fills the verification card inputs from parsed recipe data
    def _reveal(self, parse: dict) -> None:
        self.title_box.setText(parse["title"])
        self.servings_spin.setValue(int(parse.get("servings") or 4))
        category = parse.get("category", parse.get("folder", ""))
        self.category_box.setText(category)
        self.ingredients_edit.setPlainText(_fmt_ingredients(parse["ingredients"]))
        self.steps_edit.setPlainText("\n".join(parse["steps"]))
        self.verify_card.setVisible(True)

    # Cleans verified fields, saves the recipe to SQLite, and notifies the shell
    def _confirm(self) -> None:
        parse = dict(self._current or SAMPLE_PARSE)
        run_id = self._run_id

        def mark(idx: int, state: str) -> None:
            if run_id == self._run_id:
                self._stage(idx, state)

        mark(1, "done")
        mark(2, "done")
        mark(3, "active")
        self._status("Cleaning quantities and units…")

        ingredients = []
        for line in self.ingredients_edit.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            parts = (line.split("|") + ["", "", ""])[:3]
            try:
                qty: float = float(parts[0].strip() or 0)
            except ValueError:
                qty = 0.0
            ingredients.append((qty, parts[1].strip(), parts[2].strip()))

        def finish() -> None:
            if run_id != self._run_id:
                return
            mark(3, "done")
            mark(4, "active")

            rid = dbm.save_recipe(self.db, {
                "title": self.title_box.text().strip() or "Imported recipe",
                "description": parse.get("description", ""),
                "source_url": parse.get("url", ""),
                "category": self.category_box.text().strip(),
                "tags": parse.get("tags", "") or "imported",
                "base_servings": self.servings_spin.value(),
                "prep_minutes": int(parse.get("prep_minutes") or 0),
                "cook_minutes": int(parse.get("cook_minutes") or 0),
                "ingredients": ingredients,
                "steps": [s.strip() for s in self.steps_edit.toPlainText().splitlines()
                          if s.strip()],
                "nutrition": parse.get("nutrition") or {},
            })

            mark(4, "done")
            self._status("Saved to your library ✓  Opening the recipe…")
            self.verify_card.setVisible(False)
            QTimer.singleShot(500, lambda: (run_id == self._run_id)
                              and self._on_saved_cb(rid))

        QTimer.singleShot(450, finish)