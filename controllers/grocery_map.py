from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QByteArray, QRegularExpression, Qt, QTimer, QUrl, QUrlQuery
from PySide6.QtGui import QDesktopServices, QRegularExpressionValidator
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from app import db as dbm
from app import location
from app import osm_stores
from app.ui_loader import load_ui
from controllers.shopping_list_dialog import ShoppingListDialog
from widgets.store_map_view import KM_TO_MI, StoreMapView, format_distance

# Pagination and network timing constants for store lookups
PAGE_FIRST = 40
PAGE_MORE = 25
FETCH_DEBOUNCE_MS = 600
FETCH_RETRY_MS = 1500
NOMINATIM_GAP_MS = 1100
FETCH_TIMEOUT_MS = 30000
_FAR_KM = 40.0


# Estimates driving and walking travel times from straight line distance
def _estimate_eta(km: float) -> str:
    drive_min = max(1, int(round((km / 40.0) * 60.0)))
    walk_min = max(1, int(round((km / 4.8) * 60.0)))
    return f"~{drive_min} min drive · ~{walk_min} min walk"


# Controls the grocery locator, store filters, live OSM lookups, and map view
class GroceryMapController:
    # Loads grocery_map_view, configures table columns, and connects controls
    def __init__(self, dbm_conn,
                 cancel: Callable[[], None] | None = None):
        self.db = dbm_conn

        self.w: QWidget = load_ui("grocery_map_view.ui")
        self.store_table: QTableWidget = self.w.findChild(QTableWidget, "StoreTable")
        self.count_badge: QLabel = self.w.findChild(QLabel, "StoreCountBadge")
        self.status: QLabel = self.w.findChild(QLabel, "StoreStatus")
        self.load_more_btn: QPushButton = self.w.findChild(QPushButton, "LoadMoreButton")

        self.zip_input: QLineEdit = self.w.findChild(QLineEdit, "ZipInput")
        self.zip_input.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"\d{0,5}"), self.zip_input))
        self.zip_button: QPushButton = self.w.findChild(QPushButton, "SetZipButton")
        self.search_input: QLineEdit = self.w.findChild(QLineEdit, "StoreSearchInput")
        self.kind_combo: QComboBox = self.w.findChild(QComboBox, "StoreKindCombo")
        self.radius_combo: QComboBox = self.w.findChild(QComboBox, "RadiusCombo")
        self.unit_combo: QComboBox = self.w.findChild(QComboBox, "UnitModeCombo")
        self.shopping_btn: QPushButton = self.w.findChild(QPushButton, "ShoppingListButton")
        self.map: StoreMapView = self.w.findChild(StoreMapView, "MapView")

        self.sel_name: QLabel = self.w.findChild(QLabel, "SelectedStoreName")
        self.sel_meta: QLabel = self.w.findChild(QLabel, "SelectedStoreMeta")
        self.sel_address: QLabel = self.w.findChild(QLabel, "SelectedStoreAddress")
        self.copy_addr_btn: QPushButton = self.w.findChild(QPushButton, "CopyAddressButton")
        self.directions_btn: QPushButton = self.w.findChild(QPushButton, "DirectionsButton")
        self.details_btn: QPushButton = self.w.findChild(QPushButton, "StoreInfoButton")

        self._configure_table()

        self._use_miles = True
        self._limit = PAGE_FIRST
        self._all_stores: list[dict] = []
        self._filtered: list[dict] = []
        self._visible: list[dict] = []
        self._selected_index = -1

        self._net = QNetworkAccessManager(self.w)
        self._reply: QNetworkReply | None = None
        self._fetched_areas: set[tuple[float, float]] = set()
        self._online_note = ""
        self._fetch_tries = 0
        self._found: list[dict] = []
        self._fetch_timer = QTimer(self.w)
        self._fetch_timer.setSingleShot(True)
        self._fetch_timer.timeout.connect(self._send_fetch)

        self.home = location.load_home()
        if self.home.source == "zip":
            self.zip_input.setText(self.home.zip)

        self._populate_radius_options()
        self.map.setUseMiles(self._use_miles)

        self.store_table.currentCellChanged.connect(self._on_table_row_changed)
        self.store_table.cellDoubleClicked.connect(lambda _r, _c: self._open_store_details())
        self.map.storeActivated.connect(self._select_row)
        self.map.overviewRequested.connect(self._clear_selection)

        self.zip_input.returnPressed.connect(self._apply_zip)
        self.zip_button.clicked.connect(self._apply_zip)
        self.search_input.textChanged.connect(lambda _t: self._apply_filters(reset_limit=True))
        self.kind_combo.currentIndexChanged.connect(lambda _i: self._apply_filters(reset_limit=True))
        self.radius_combo.currentIndexChanged.connect(lambda _i: self._apply_filters(reset_limit=True))
        self.unit_combo.currentIndexChanged.connect(self._on_unit_mode_changed)
        self.load_more_btn.clicked.connect(self._load_more)
        self.shopping_btn.clicked.connect(self.open_shopping_list)
        self.copy_addr_btn.clicked.connect(self._copy_address)
        self.directions_btn.clicked.connect(self._open_directions)
        self.details_btn.clicked.connect(self._open_store_details)

        if cancel is not None:
            close_btn: QPushButton | None = self.w.findChild(QPushButton, "CancelButton")
            if close_btn is not None:
                close_btn.clicked.connect(cancel)

        self._reload()

    # Sets fixed and stretch column widths on the store directory table
    def _configure_table(self) -> None:
        self.store_table.verticalHeader().setVisible(False)
        self.store_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        header = self.store_table.horizontalHeader()
        if header is not None:
            header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            header.setSectionResizeMode(0, QHeaderView.Fixed)
            header.setSectionResizeMode(1, QHeaderView.Stretch)
            header.setSectionResizeMode(2, QHeaderView.Fixed)
            header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.store_table.setColumnWidth(0, 34)
        self.store_table.setColumnWidth(2, 100)
        self.store_table.setColumnWidth(3, 62)

    # Populates radius filter options using the active unit system
    def _populate_radius_options(self) -> None:
        prev_idx = max(0, self.radius_combo.currentIndex())
        unit = "mi" if self._use_miles else "km"
        self.radius_combo.blockSignals(True)
        self.radius_combo.clear()
        self.radius_combo.addItem("Any distance", None)
        for val in (3, 5, 10, 25):
            km = val / KM_TO_MI if self._use_miles else float(val)
            self.radius_combo.addItem(f"Within {val} {unit}", km)
        self.radius_combo.setCurrentIndex(min(prev_idx, self.radius_combo.count() - 1))
        self.radius_combo.blockSignals(False)

    # Switches distances across the table, filters, inspector, and map
    def _on_unit_mode_changed(self, _index: int) -> None:
        self._use_miles = self.unit_combo.currentText().strip().lower() == "mi"
        self._populate_radius_options()
        self.map.setUseMiles(self._use_miles)
        self._apply_filters(reset_limit=False)

    # Reloads stored grocery locations sorted by distance from home
    def _reload(self, fetch: bool = True) -> None:
        total = dbm.store_count(self.db)
        self._all_stores = dbm.nearest_stores(
            self.db, self.home.lat, self.home.lng, max(1, total))
        self.map.setHome(self.home.lat, self.home.lng, self.home.label)
        self._apply_filters(reset_limit=True)
        if fetch:
            self._fetch_online()

    # Filters stores by search query, shop type, and maximum radius
    def _apply_filters(self, reset_limit: bool = False) -> None:
        if reset_limit:
            self._limit = PAGE_FIRST
        query = self.search_input.text().strip().casefold()
        kind_filter = self.kind_combo.currentText().strip().casefold()
        radius_km = self.radius_combo.currentData()

        matched: list[dict] = []
        for s in self._all_stores:
            if kind_filter != "all types" and (s.get("kind") or "").casefold() != kind_filter:
                continue
            if radius_km is not None and float(s.get("distance_km") or 0) > float(radius_km):
                continue
            if query:
                hay = " ".join((s.get("name") or "", s.get("brand") or "", s.get("address") or "")).casefold()
                if query not in hay:
                    continue
            matched.append(s)

        self._filtered = matched
        self._visible = matched[:self._limit]
        self._render_table()
        self.map.setStores(self._visible)
        self._update_status()
        if self._visible:
            self._select_row(0, focus_map=False)
        else:
            self._clear_selection()

    # Renders visible store rows into the table and updates pagination button
    def _render_table(self) -> None:
        self.store_table.blockSignals(True)
        self.store_table.setRowCount(len(self._visible))
        for i, s in enumerate(self._visible):
            num_item = QTableWidgetItem(str(i + 1))
            num_item.setTextAlignment(Qt.AlignCenter)
            name_item = QTableWidgetItem(s["name"])
            kind_raw = (s.get("kind") or "store").capitalize()
            kind_item = QTableWidgetItem(kind_raw)
            dist_item = QTableWidgetItem(format_distance(s["distance_km"], self._use_miles))
            dist_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            tip = "\n".join(p for p in (s["name"], s.get("address") or "") if p)
            for col, item in enumerate((num_item, name_item, kind_item, dist_item)):
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setToolTip(tip)
                self.store_table.setItem(i, col, item)
        self.store_table.blockSignals(False)

        remaining = len(self._filtered) - len(self._visible)
        self.load_more_btn.setVisible(remaining > 0)
        if remaining > 0:
            step = min(PAGE_MORE, remaining)
            self.load_more_btn.setText(f"Load {step} more ({remaining} remaining)")
        self.count_badge.setText(f"{len(self._visible)} / {len(self._filtered)}")

    # Expands the visible store page without dropping the active selection
    def _load_more(self) -> None:
        keep = self._selected_index
        self._limit += PAGE_MORE
        self._visible = self._filtered[:self._limit]
        self._render_table()
        self.map.setStores(self._visible)
        self._update_status()
        if 0 <= keep < len(self._visible):
            self._select_row(keep, focus_map=False)

    # Syncs inspector and map highlight when selecting a table row
    def _on_table_row_changed(self, row: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        if row < 0 or row >= len(self._visible):
            self._selected_index = -1
            self._update_inspector(None)
            self.map.setHighlight(-1)
            return
        self._selected_index = row
        self._update_inspector(self._visible[row])
        self.map.setHighlight(row)

    # Selects a store row programmatically and optionally centers the map
    def _select_row(self, index: int, focus_map: bool = True) -> None:
        if not (0 <= index < len(self._visible)):
            self._clear_selection()
            return
        self._selected_index = index
        self.store_table.blockSignals(True)
        self.store_table.selectRow(index)
        self.store_table.blockSignals(False)
        self._update_inspector(self._visible[index])
        if focus_map:
            self.map.setHighlight(index)

    # Clears the active store selection and resets the inspector
    def _clear_selection(self) -> None:
        self._selected_index = -1
        self.store_table.blockSignals(True)
        self.store_table.clearSelection()
        self.store_table.setCurrentCell(-1, -1)
        self.store_table.blockSignals(False)
        self._update_inspector(None)

    # Returns the currently selected store dict or None
    def _selected_store(self) -> dict | None:
        if 0 <= self._selected_index < len(self._visible):
            return self._visible[self._selected_index]
        return None

    # Updates the selected store summary card and action button states
    def _update_inspector(self, store: dict | None) -> None:
        if store is None:
            self.sel_name.setText("No store selected")
            self.sel_meta.setText("Pick a row in the table or a pin on the map")
            self.sel_address.setText("")
            for btn in (self.copy_addr_btn, self.directions_btn, self.details_btn):
                btn.setEnabled(False)
            return
        dist = format_distance(store["distance_km"], self._use_miles)
        eta = _estimate_eta(float(store["distance_km"] or 0))
        kind = (store.get("kind") or "store").capitalize()
        self.sel_name.setText(f"{self._selected_index + 1}. {store['name']}")
        self.sel_meta.setText(f"{kind}  ·  {dist}  ·  {eta}")
        self.sel_address.setText(store.get("address") or "Street address unavailable")
        self.copy_addr_btn.setEnabled(bool(store.get("address")))
        self.directions_btn.setEnabled(True)
        self.details_btn.setEnabled(True)

    # Copies the selected store address to the system clipboard
    def _copy_address(self) -> None:
        store = self._selected_store()
        if store is None:
            return
        text = store.get("address") or store["name"]
        QApplication.clipboard().setText(text)
        self.status.setText(f"Copied address: {text}")

    # Opens turn by turn directions in OpenStreetMap in the default browser
    def _open_directions(self) -> None:
        store = self._selected_store()
        if store is None:
            return
        url = (
            f"https://www.openstreetmap.org/directions?"
            f"from={self.home.lat},{self.home.lng}&to={store['lat']},{store['lng']}"
        )
        QDesktopServices.openUrl(QUrl(url))

    # Shows a popup dialog with full metadata for the selected store
    def _open_store_details(self) -> None:
        store = self._selected_store()
        if store is None:
            return
        dlg = QDialog(self.w)
        dlg.setWindowTitle(f"Whiskipedia — {store['name']}")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.resize(440, 270)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        head = QLabel(store["name"], dlg)
        head.setObjectName("VerifyHeading")
        head.setWordWrap(True)
        lay.addWidget(head)

        card = QFrame(dlg)
        card.setObjectName("SelectedStoreCard")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(12, 10, 12, 10)
        c_lay.setSpacing(6)
        dist = format_distance(store["distance_km"], self._use_miles)
        rows = [
            f"Type: {(store.get('kind') or 'store').capitalize()}",
            f"Brand: {store.get('brand') or '—'}",
            f"Address: {store.get('address') or 'Not listed'}",
            f"Distance: {dist} ({_estimate_eta(float(store['distance_km'] or 0))})",
            f"Coordinates: {store['lat']:.5f}, {store['lng']:.5f}",
        ]
        for line in rows:
            lbl = QLabel(line, card)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            c_lay.addWidget(lbl)
        lay.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_shop = QPushButton("Build shopping list", dlg)
        btn_shop.setObjectName("Primary")
        btn_dir = QPushButton("Directions", dlg)
        btn_close = QPushButton("Close", dlg)
        btn_shop.clicked.connect(lambda: (dlg.accept(), self.open_shopping_list()))
        btn_dir.clicked.connect(self._open_directions)
        btn_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_shop)
        btn_row.addWidget(btn_dir)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)
        dlg.exec()

    # Opens the merged recipe shopping list popup for the selected store
    def open_shopping_list(self) -> ShoppingListDialog:
        dlg = ShoppingListDialog(self.db, store=self._selected_store(), parent=self.w)
        dlg.exec()
        return dlg

    # Updates the status summary line under the nearby stores heading
    def _update_status(self) -> None:
        total = len(self._all_stores)
        if not total:
            self.status.setText("No store data. Run tools/fetch_map_data.py --only stores.")
            return
        text = f"Nearest to {self.home.label} · {len(self._filtered)} matched"
        if self._online_note:
            text += f" · {self._online_note}"
        elif self._visible and self._visible[0]["distance_km"] > _FAR_KM:
            text += " · saved dataset covers Dallas area"
        self.status.setText(text)

    # Schedules a debounced background OpenStreetMap store lookup
    def _fetch_online(self) -> None:
        key = osm_stores.area_key(self.home.lat, self.home.lng)
        if self._reply is not None:
            reply, self._reply = self._reply, None
            reply.abort()
            reply.deleteLater()
        if key in self._fetched_areas:
            self._fetch_timer.stop()
            self._online_note = ""
            self._update_status()
            return
        self._fetch_tries = 0
        self._found = []
        self._online_note = "checking OpenStreetMap…"
        self._update_status()
        self._fetch_timer.start(FETCH_DEBOUNCE_MS)

    _PLAN = ([("overpass", url) for url in osm_stores.OVERPASS_URLS[:2]]
             + [("nominatim", term) for term in osm_stores.NOMINATIM_TERMS])

    # Dispatches the next Overpass or Nominatim request in the lookup plan
    def _send_fetch(self) -> None:
        source, arg = self._PLAN[self._fetch_tries]
        self._fetch_tries += 1
        lat, lng = self.home.lat, self.home.lng
        if source == "overpass":
            req = QNetworkRequest(QUrl(arg))
            req.setHeader(QNetworkRequest.ContentTypeHeader,
                          "application/x-www-form-urlencoded")
            form = QUrlQuery()
            form.addQueryItem("data", osm_stores.query_around(lat, lng))
            body = QByteArray(form.query(QUrl.FullyEncoded).encode())
        else:
            req = QNetworkRequest(QUrl(osm_stores.nominatim_url(lat, lng, arg)))
            body = None
        req.setRawHeader(b"User-Agent", osm_stores.USER_AGENT)
        req.setTransferTimeout(FETCH_TIMEOUT_MS)
        reply = self._net.post(req, body) if body is not None else self._net.get(req)
        reply.setProperty("source", source)
        reply.finished.connect(lambda r=reply: self._fetch_done(r))
        self._reply = reply

    # Handles a finished lookup reply and falls back across mirrors when busy
    def _fetch_done(self, reply: QNetworkReply) -> None:
        if reply is not self._reply:
            reply.deleteLater()
            return
        self._reply = None
        reply.deleteLater()
        source = reply.property("source")
        status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        stores = None
        if reply.error() == QNetworkReply.NoError and status == 200:
            parse = osm_stores.parse if source == "overpass" else osm_stores.parse_nominatim
            try:
                stores = parse(bytes(reply.readAll()))
            except (ValueError, KeyError, TypeError):
                stores = None
        if status is None and reply.error() != QNetworkReply.TimeoutError:
            self._online_note = "offline (saved stores)"
            self._update_status()
            return
        if stores is not None:
            self._found += stores
            if source == "overpass":
                self._fetch_finished(complete=True)
                return
        more = self._fetch_tries < len(self._PLAN)
        if source == "overpass":
            self._fetch_timer.start(FETCH_RETRY_MS)
        elif more:
            self._fetch_timer.start(NOMINATIM_GAP_MS)
        else:
            self._fetch_finished(complete=False)

    # Saves newly fetched stores to SQLite and refreshes the view
    def _fetch_finished(self, complete: bool) -> None:
        found, self._found = self._found, []
        if not found and not complete:
            self._online_note = "OSM busy (saved stores)"
            self._update_status()
            return
        self._fetched_areas.add(osm_stores.area_key(self.home.lat, self.home.lng))
        dbm.upsert_stores(self.db, found)
        self._online_note = ""
        self._reload(fetch=False)

    # Persists a new home coordinate and reloads nearby stores
    def _set_home(self, home: location.Home) -> None:
        self.home = home
        location.save_home(home)
        self._reload()

    # Resolves a five digit Dallas ZIP code as the active home point
    def _apply_zip(self) -> None:
        code = self.zip_input.text().strip()
        if len(code) != 5:
            self.status.setText("Enter a 5-digit ZIP code.")
            return
        point = location.zip_location(code)
        if point is None:
            self.status.setText(f"ZIP {code} isn't in the Dallas-area data.")
            return
        self._set_home(location.Home(point[0], point[1], "zip", code))

    # Returns the root grocery map widget
    def widget(self):
        return self.w
