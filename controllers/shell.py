from __future__ import annotations

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QDialog, QLabel, QListWidget, QVBoxLayout

from app import db as dbm
from app.palette import ACCENT, TEXT
from app.ui_loader import load_ui
from controllers.editor import EditorController
from controllers.grocery_map import GroceryMapController
from controllers.importer import ImporterController
from controllers.library import LibraryController
from controllers.recipe import RecipeController

# Sidebar navigation mapping and default popup window titles and sizes
NAV_TO_POPUP = {1: "editor", 2: "import", 3: "grocery"}

POPUP_TITLES = {
    "library": "Whiskipedia — Recipe Library",
    "import":  "Whiskipedia — Import from URL",
    "grocery": "Whiskipedia — Grocery map",
}

POPUP_SIZES = {
    "library": (1160, 780),
    "recipe":  (1000, 700),
    "editor":  (980, 690),
    "import":  (960, 690),
    "grocery": (1120, 720),
}


# Composition root that owns the main window, sidebar nav, and modal popups
class Shell(QObject):
    # Loads main_window, mounts the home library view, and wires sidebar navigation
    def __init__(self, dbm_conn):
        super().__init__()
        self.db = dbm_conn

        self.win = load_ui("main_window.ui")
        self.nav: QListWidget = self.win.findChild(QListWidget, "NavList")

        logo = self.win.findChild(QLabel, "LogoLabel")
        if logo is not None:
            logo.setTextFormat(Qt.RichText)
            logo.setText(
                f'<span style="color:{TEXT};">WHISK</span>'
                f'<span style="color:{ACCENT};">IPEDIA</span>'
            )

        self._popups: dict[tuple, tuple] = {}

        self.library = LibraryController(
            self.db,
            open_recipe=self.open_recipe,
            new_recipe=lambda: self.open_editor(None),
            folders_changed=self._library_changed,
            favorite_changed=self._library_changed)
        self._host("libraryHost").addWidget(self.library.widget())

        self.nav.itemClicked.connect(
            lambda item: self._navigate(self.nav.row(item)))
        self.nav.itemActivated.connect(
            lambda item: self._navigate(self.nav.row(item)))
        self._set_nav_row(0)
        self.library.refresh(folders=dbm.folders(self.db))

        statusbar = self.win.statusBar()
        if statusbar is not None:
            statusbar.showMessage("Welcome to Whiskipedia", 6000)

    # Finds a named stacked host layout inside the main window
    def _host(self, layout_name: str) -> QVBoxLayout:
        return self.win.findChild(QVBoxLayout, layout_name)

    # Highlights a sidebar navigation row without retriggering navigation
    def _set_nav_row(self, row: int) -> None:
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)

    # Shows the main application window
    def show(self) -> None:
        self.win.show()

    # Creates and registers a sized modal popup dialog for a view key
    def _popup_dialog(self, key: tuple) -> QDialog:
        kind = key[0]
        dlg = QDialog(self.win)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setSizeGripEnabled(True)
        w, h = POPUP_SIZES[kind]
        dlg.resize(w, h)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(0, 0, 0, 0)
        self._popups[key] = (dlg, None)
        dlg.finished.connect(lambda *_: self._forget(key, dlg))
        return dlg

    # Unregisters a closed popup dialog and restores Library nav highlight
    def _forget(self, key: tuple, dlg: QDialog) -> None:
        entry = self._popups.get(key)
        if entry is not None and entry[0] is dlg:
            del self._popups[key]
        self._set_nav_row(0)

    # Looks up an already open popup dialog by key
    def _reuse(self, key: tuple):
        return self._popups.get(key)

    # Shows, raises, and activates a popup dialog
    def _present(self, dlg: QDialog) -> None:
        if dlg.isMinimized():
            dlg.showNormal()
        elif not dlg.isVisible():
            dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    # Routes sidebar row clicks to the matching popup view
    def _navigate(self, row: int):
        kind = NAV_TO_POPUP.get(row)
        if kind == "library":
            return self.open_library()
        if kind == "editor":
            return self.open_editor(None)
        if kind == "import":
            return self.open_import()
        if kind == "grocery":
            return self.open_grocery()
        return None

    # Opens or focuses a standalone library popup window
    def open_library(self):
        key = ("library", None)
        entry = self._reuse(key)
        if entry is not None:
            dlg, ctl = entry
            self._refresh_library_ctl(ctl)
        else:
            dlg = self._popup_dialog(key)
            ctl = LibraryController(
                self.db,
                open_recipe=self.open_recipe,
                new_recipe=lambda: self.open_editor(None),
                folders_changed=self._library_changed,
                favorite_changed=self._library_changed)
            dlg.layout().addWidget(ctl.widget())
            dlg.setWindowTitle(POPUP_TITLES["library"])
            self._popups[key] = (dlg, ctl)
            ctl.refresh(folders=dbm.folders(self.db))
        self._present(dlg)
        return dlg, ctl

    # Opens or reloads a recipe detail popup for the given recipe id
    def open_recipe(self, rid: int):
        key = ("recipe", rid)
        entry = self._reuse(key)
        if entry is not None:
            dlg, ctl = entry
        else:
            dlg = self._popup_dialog(key)
            ctl = RecipeController(self.db, back=dlg.close,
                                   edit=self.open_editor)
            dlg.layout().addWidget(ctl.widget())
            self._popups[key] = (dlg, ctl)
        ctl.load(rid)
        dlg.setWindowTitle(f"Whiskipedia — {ctl.title_label.text()}")
        self._present(dlg)
        return dlg, ctl

    # Opens the manual recipe editor popup for creating or editing a recipe
    def open_editor(self, rid: int | None):
        key = ("editor", rid)
        entry = self._reuse(key)
        if entry is not None:
            dlg, ctl = entry
        else:
            dlg = self._popup_dialog(key)
            ctl = EditorController(
                self.db,
                folders_provider=lambda: dbm.folder_names(self.db),
                on_saved=lambda saved_rid: self._editor_saved(dlg, saved_rid),
                cancel=dlg.close,
                on_deleted=lambda deleted_rid: self._editor_deleted(dlg, deleted_rid))
            dlg.layout().addWidget(ctl.widget())
            self._popups[key] = (dlg, ctl)
        ctl.open(rid)
        dlg.setWindowTitle(f"Whiskipedia — {ctl.title_label.text()}")
        self._present(dlg)
        return dlg, ctl

    # Opens or focuses the URL recipe importer popup
    def open_import(self):
        key = ("import", None)
        entry = self._reuse(key)
        if entry is not None:
            dlg, ctl = entry
        else:
            dlg = self._popup_dialog(key)
            ctl = ImporterController(
                self.db, on_saved=lambda rid: self._imported(dlg, rid),
                cancel=dlg.close)
            dlg.layout().addWidget(ctl.widget())
            dlg.setWindowTitle(POPUP_TITLES["import"])
            self._popups[key] = (dlg, ctl)
        self._present(dlg)
        return dlg, ctl

    # Opens or focuses the native grocery locator popup
    def open_grocery(self):
        key = ("grocery", None)
        entry = self._reuse(key)
        if entry is not None:
            dlg, ctl = entry
        else:
            dlg = self._popup_dialog(key)
            ctl = GroceryMapController(self.db, cancel=dlg.close)
            dlg.layout().addWidget(ctl.widget())
            dlg.setWindowTitle(POPUP_TITLES["grocery"])
            self._popups[key] = (dlg, ctl)
        self._present(dlg)
        return dlg, ctl

    # Refreshes libraries and opens the saved recipe after editing
    def _editor_saved(self, editor_dlg: QDialog, rid: int) -> None:
        self._refresh_libraries()
        editor_dlg.close()
        self.open_recipe(rid)

    # Closes editor and recipe popups and refreshes libraries after deleting a recipe
    def _editor_deleted(self, editor_dlg: QDialog, rid: int) -> None:
        self._refresh_libraries()
        editor_dlg.close()
        recipe_entry = self._popups.get(("recipe", rid))
        if recipe_entry is not None:
            recipe_entry[0].close()

    # Refreshes libraries and opens the saved recipe after URL import
    def _imported(self, import_dlg: QDialog, rid: int) -> None:
        self._refresh_libraries()
        import_dlg.close()
        self.open_recipe(rid)

    # Refreshes one library controller while ignoring deleted Qt wrappers
    def _refresh_library_ctl(self, ctl: LibraryController) -> None:
        try:
            ctl.refresh(folders=dbm.folders(self.db))
        except RuntimeError:
            pass

    # Propagates folder or favorite updates to all other open libraries
    def _library_changed(self, source: LibraryController) -> None:
        self._refresh_libraries(except_ctl=source)

    # Refreshes the main library and any open library popups
    def _refresh_libraries(self, except_ctl: LibraryController | None = None) -> None:
        folders = dbm.folders(self.db)
        if self.library is not except_ctl:
            self.library.refresh(folders=folders)
        for (kind, _rid), entry in list(self._popups.items()):
            if kind == "library" and entry[1] is not except_ctl:
                self._refresh_library_ctl(entry[1])

    # Refreshes and focuses the main library window
    def show_library(self) -> None:
        self.library.refresh()
        self._present(self.win)
