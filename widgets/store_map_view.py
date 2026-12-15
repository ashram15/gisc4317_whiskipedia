from __future__ import annotations

import math
import os

from PySide6.QtCore import QPointF, QRectF, QSize, QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtNetwork import (QNetworkAccessManager, QNetworkDiskCache,
                               QNetworkReply, QNetworkRequest)
from PySide6.QtWidgets import QPushButton, QToolTip, QWidget

from app.palette import (ACCENT, ACCENT_BRIGHT, BG_CARD, BG_CARD_2, BG_HOVER,
                         BG_PRESSED, BG_ROOT, BORDER, ON_ACCENT, TEXT,
                         TEXT_FAINT, TEXT_MUTED)

# Map projection and tile cache constants
TILE = 256
MIN_ZOOM = 9
MAX_ZOOM = 18
MAX_PARALLEL = 6
KM_TO_MI = 0.621371
_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
_UA = b"Whiskipedia/1.0 (desktop recipe app; native Qt map)"

# Major Dallas freeway corridors for offline vector drawing
_DALLAS_HIGHWAYS: tuple[tuple[str, tuple[tuple[float, float], ...]], ...] = (
    ("I-35E", ((32.60, -96.82), (32.70, -96.82), (32.78, -96.81), (32.86, -96.88), (32.95, -96.91), (33.04, -96.95))),
    ("I-30", ((32.75, -97.10), (32.76, -96.95), (32.77, -96.80), (32.80, -96.68), (32.84, -96.56))),
    ("I-635", ((32.92, -97.00), (32.92, -96.82), (32.91, -96.71), (32.84, -96.64), (32.74, -96.62), (32.67, -96.68))),
    ("I-20", ((32.67, -97.08), (32.66, -96.90), (32.64, -96.76), (32.68, -96.62), (32.72, -96.52))),
    ("US-75", ((32.78, -96.79), (32.84, -96.77), (32.92, -96.75), (33.02, -96.71), (33.10, -96.69))),
    ("DNT", ((32.79, -96.81), (32.86, -96.82), (32.94, -96.82), (33.04, -96.82))),
    ("I-45", ((32.78, -96.79), (32.70, -96.74), (32.60, -96.68))),
    ("PGBT", ((32.87, -97.00), (32.98, -96.91), (32.99, -96.76), (32.96, -96.63), (32.86, -96.56))),
)

# Dallas city and district labels for offline orientation
_DALLAS_PLACES: tuple[tuple[str, float, float], ...] = (
    ("DOWNTOWN DALLAS", 32.7767, -96.7970),
    ("UPTOWN", 32.8020, -96.8010),
    ("OAK CLIFF", 32.7420, -96.8420),
    ("IRVING", 32.8140, -96.9489),
    ("RICHARDSON", 32.9483, -96.7299),
    ("GARLAND", 32.9126, -96.6389),
    ("MESQUITE", 32.7668, -96.5992),
    ("PLANO", 33.0198, -96.6989),
    ("CARROLLTON", 32.9756, -96.8899),
    ("GRAND PRAIRIE", 32.7459, -96.9978),
    ("ARLINGTON", 32.7357, -97.1081),
    ("ALLEN", 33.1032, -96.6706),
)

# Stylesheet for overlaid HUD map buttons
_HUD_BTN_QSS = f"""
QPushButton {{
    background: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {TEXT};
    font: 600 11px "Segoe UI", "Noto Sans", sans-serif;
    padding: 0 8px;
}}
QPushButton:hover {{ background: {BG_HOVER}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BG_PRESSED}; }}
QPushButton:checked {{
    background: {ACCENT};
    color: {ON_ACCENT};
    border-color: {ACCENT};
    font-weight: 700;
}}
"""


# Clamps latitude to the Web Mercator range
def _clamp_lat(lat: float) -> float:
    return max(-85.05112878, min(85.05112878, float(lat)))


# Converts latitude and longitude to Web Mercator pixel coordinates
def latlng_to_world(lat: float, lng: float, zoom: int) -> tuple[float, float]:
    span = TILE * (2 ** zoom)
    x = (lng + 180.0) / 360.0 * span
    rad = math.radians(_clamp_lat(lat))
    y = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * span
    return x, y


# Converts Web Mercator pixel coordinates back to latitude and longitude
def world_to_latlng(x: float, y: float, zoom: int) -> tuple[float, float]:
    span = TILE * (2 ** zoom)
    lng = x / span * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * y / span
    lat = math.degrees(math.atan(math.sinh(n)))
    return _clamp_lat(lat), lng


# Recolors a standard OSM PNG tile into dark charcoal tones
def _darken_tile(data: bytes) -> QPixmap | None:
    img = QImage()
    if not img.loadFromData(data, "PNG"):
        return None
    gray = img.convertToFormat(QImage.Format.Format_Grayscale8)
    width, height = gray.width(), gray.height()
    out = QImage(width, height, QImage.Format.Format_RGB32)
    for y in range(height):
        for x in range(width):
            lum = gray.pixelColor(x, y).red()
            # Invert light street map tones into muted charcoal greys
            inv = 255 - lum
            val = 34 + int(inv * 0.30)
            if inv > 180:
                val = min(135, val + 18)
            out.setPixel(x, y, QColor(val, val, val).rgb())
    return QPixmap.fromImage(out)


# Formats kilometres as miles or kilometres
def format_distance(km: float | None, use_miles: bool) -> str:
    if km is None:
        return ""
    if use_miles:
        return f"{km * KM_TO_MI:.1f} mi"
    return f"{km:.1f} km"


# Native Qt tactical map widget with zero WebEngine dependencies and no animations
class StoreMapView(QWidget):
    storeActivated = Signal(int)
    overviewRequested = Signal()

    # Initializes map state, tile cache, and HUD buttons
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 320)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

        self._center = (32.7767, -96.7970)
        self._zoom = 12
        self._use_miles = True
        self._tiles_enabled = os.environ.get("QT_QPA_PLATFORM", "") != "offscreen"
        self._home: dict = {"lat": 32.7767, "lng": -96.7970, "label": "downtown Dallas"}
        self._stores: list[dict] = []
        self._highlight = -1
        self._hover = -1
        self._needs_fit = True

        # Tile cache and async request queues
        self._tiles: dict[tuple, QPixmap] = {}
        self._failed: set[tuple] = set()
        self._pending: dict[tuple, QNetworkReply] = {}
        self._queue: list[tuple] = []
        self._queued: set[tuple] = set()

        self._net = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        if not base:
            base = os.path.join(os.path.expanduser("~"), ".cache")
        tiles_dir = os.path.join(base, "whiskipedia-dark-tiles")
        try:
            os.makedirs(tiles_dir, exist_ok=True)
        except OSError:
            pass
        cache.setCacheDirectory(tiles_dir)
        cache.setMaximumCacheSize(150 * 1024 * 1024)
        self._net.setCache(cache)
        self._net.finished.connect(self._tile_finished)

        # Mouse drag state for instant panning
        self._drag_from: QPointF | None = None
        self._drag_center: tuple[float, float] | None = None

        # Overlaid HUD buttons for fit, home, tiles, and zoom
        self._btn_fit = self._make_hud_btn("Fit all", self._on_fit_clicked, width=64)
        self._btn_home = self._make_hud_btn("Home", self._on_home_clicked, width=56)
        self._btn_tiles = self._make_hud_btn("Tiles", self._on_tiles_toggled, width=54, checkable=True)
        self._btn_tiles.setChecked(self._tiles_enabled)
        self._btn_zoom_in = self._make_hud_btn("+", self._zoom_in, width=30)
        self._btn_zoom_out = self._make_hud_btn("−", self._zoom_out, width=30)

    # Creates one styled HUD overlay button
    def _make_hud_btn(self, text: str, slot, width: int, checkable: bool = False) -> QPushButton:
        btn = QPushButton(text, self)
        btn.setStyleSheet(_HUD_BTN_QSS)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(28)
        btn.setFixedWidth(width)
        btn.setCheckable(checkable)
        if checkable:
            btn.toggled.connect(slot)
        else:
            btn.clicked.connect(slot)
        return btn

    # Returns preferred map dimensions
    def sizeHint(self) -> QSize:
        return QSize(580, 480)

    # Normalizes a store mapping into internal fields
    @staticmethod
    def _store_payload(store) -> dict:
        get = store.get if isinstance(store, dict) else (lambda k, d=None: store[k] if k in store else d)
        lat, lng = get("lat"), get("lng")
        dist = get("distance_km")
        return {
            "name": str(get("name", "")),
            "brand": str(get("brand", "") or ""),
            "kind": str(get("kind", "") or ""),
            "address": str(get("address", "") or ""),
            "lat": None if lat is None else _clamp_lat(lat),
            "lng": None if lng is None else float(lng),
            "distance_km": None if dist is None else round(float(dist), 2),
        }

    # Switches distance rings and scale bar between miles and kilometres
    def setUseMiles(self, use_miles: bool) -> None:
        self._use_miles = bool(use_miles)
        self.update()

    # Sets the user home marker coordinate and label
    def setHome(self, lat: float, lng: float, label: str) -> None:
        self._home = {"lat": _clamp_lat(lat), "lng": float(lng), "label": str(label)}
        if not self._stores:
            self._center = (self._home["lat"], self._home["lng"])
        self.update()

    # Replaces displayed stores and refits the viewport
    def setStores(self, stores) -> None:
        self._stores = [self._store_payload(s) for s in stores]
        self._highlight = -1
        self._needs_fit = True
        self._fit_bounds()
        self.update()

    # Appends extra stores without changing pan or zoom
    def appendStores(self, stores) -> None:
        self._stores.extend(self._store_payload(s) for s in stores)
        self.update()

    # Highlights and centers immediately on a selected store
    def setHighlight(self, index: int) -> None:
        if index == self._highlight:
            return
        self._highlight = index
        if 0 <= index < len(self._stores) and self._stores[index]["lat"] is not None:
            store = self._stores[index]
            self._center = (store["lat"], store["lng"])
            self._zoom = max(self._zoom, 13)
        self.update()

    # Refits bounds to show home and every store pin
    def showAll(self) -> None:
        self._highlight = -1
        self._fit_bounds()
        self.update()

    # Computes the tightest zoom framing home and all visible pins
    def _fit_bounds(self) -> None:
        pts = [(s["lat"], s["lng"]) for s in self._stores if s["lat"] is not None]
        if self._home:
            pts.append((self._home["lat"], self._home["lng"]))
        if not pts or self.width() < 80 or self.height() < 80:
            self._needs_fit = True
            return
        self._needs_fit = False
        lats = [p[0] for p in pts]
        lngs = [p[1] for p in pts]
        lat0, lat1 = min(lats), max(lats)
        lng0, lng1 = min(lngs), max(lngs)
        self._center = ((lat0 + lat1) / 2.0, (lng0 + lng1) / 2.0)
        pad_x, pad_y = 90.0, 96.0
        chosen = MIN_ZOOM
        for zoom in range(min(MAX_ZOOM, 15), MIN_ZOOM - 1, -1):
            x0, y0 = latlng_to_world(lat0, lng0, zoom)
            x1, y1 = latlng_to_world(lat1, lng1, zoom)
            if abs(x1 - x0) <= self.width() - pad_x and abs(y1 - y0) <= self.height() - pad_y:
                chosen = zoom
                break
        self._zoom = chosen

    # Projects geographic coordinates onto widget pixels
    def _to_screen(self, lat: float, lng: float) -> QPointF:
        cx, cy = latlng_to_world(self._center[0], self._center[1], self._zoom)
        wx, wy = latlng_to_world(lat, lng, self._zoom)
        return QPointF(wx - cx + self.width() / 2.0, wy - cy + self.height() / 2.0)

    # Projects widget pixels back to latitude and longitude
    def _from_screen(self, x: float, y: float) -> tuple[float, float]:
        cx, cy = latlng_to_world(self._center[0], self._center[1], self._zoom)
        return world_to_latlng(cx + x - self.width() / 2.0, cy + y - self.height() / 2.0, self._zoom)

    # Calculates ground meters per pixel at current latitude and zoom
    def _meters_per_pixel(self) -> float:
        return 156543.03392 * math.cos(math.radians(self._center[0])) / (2 ** self._zoom)

    # Paints base map, rings, route vector, pins, callout, and HUD
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#1F1F1F"))

        tiles_drawn = self._paint_tiles(painter) if self._tiles_enabled else 0
        if tiles_drawn == 0:
            self._paint_tactical_grid(painter)
            self._paint_dallas_overlay(painter)

        self._paint_distance_rings(painter)
        self._paint_selected_vector(painter)
        self._paint_home_beacon(painter)
        self._paint_pins(painter)
        self._paint_selected_callout(painter)
        self._paint_hud_bars(painter, tiles_drawn > 0)
        painter.end()

    # Draws cached dark OSM tiles and queues missing tiles
    def _paint_tiles(self, painter: QPainter) -> int:
        cx, cy = latlng_to_world(self._center[0], self._center[1], self._zoom)
        left = cx - self.width() / 2.0
        top = cy - self.height() / 2.0
        span = 2 ** self._zoom
        x0 = int(math.floor(left / TILE))
        x1 = int(math.floor((left + self.width()) / TILE))
        y0 = int(math.floor(top / TILE))
        y1 = int(math.floor((top + self.height()) / TILE))
        drawn = 0
        for ty in range(y0, y1 + 1):
            if ty < 0 or ty >= span:
                continue
            for tx in range(x0, x1 + 1):
                px = tx * TILE - left
                py = ty * TILE - top
                key = (self._zoom, tx % span, ty)
                pixmap = self._tiles.get(key)
                if pixmap is not None:
                    painter.drawPixmap(int(round(px)), int(round(py)), pixmap)
                    drawn += 1
                else:
                    self._request_tile(key)
        return drawn

    # Draws the dark coordinate grid used when tiles are off or unavailable
    def _paint_tactical_grid(self, painter: QPainter) -> None:
        step = 64
        pen = QPen(QColor("#2B2B2B"), 1)
        painter.setPen(pen)
        for x in range(0, self.width(), step):
            painter.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), step):
            painter.drawLine(0, y, self.width(), y)

    # Draws simplified Dallas freeways and district names offline
    def _paint_dallas_overlay(self, painter: QPainter) -> None:
        if not (32.3 <= self._center[0] <= 33.4 and -97.5 <= self._center[1] <= -96.2):
            return
        road_pen = QPen(QColor("#434343"), 2.0)
        painter.setPen(road_pen)
        shield_font = QFont("Segoe UI", 8)
        shield_font.setBold(True)
        for name, coords in _DALLAS_HIGHWAYS:
            path = QPainterPath()
            pts = [self._to_screen(lat, lng) for lat, lng in coords]
            path.moveTo(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            painter.setPen(road_pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)

            # Highway shield badge at corridor midpoint
            mid = pts[len(pts) // 2]
            if 20 < mid.x() < self.width() - 20 and 40 < mid.y() < self.height() - 30:
                painter.setFont(shield_font)
                box = QRectF(mid.x() - 20, mid.y() - 9, 40, 18)
                painter.fillRect(box, QColor("#282828"))
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#595959"), 1))
                painter.drawRect(box)
                painter.setPen(QColor(TEXT_MUTED))
                painter.drawText(box, Qt.AlignCenter, name)

        # Muted city and district reference labels
        place_font = QFont("Segoe UI", 8)
        place_font.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
        painter.setFont(place_font)
        painter.setPen(QColor("#6E6A66"))
        for label, lat, lng in _DALLAS_PLACES:
            pt = self._to_screen(lat, lng)
            if 10 < pt.x() < self.width() - 10 and 36 < pt.y() < self.height() - 24:
                painter.drawText(QRectF(pt.x() - 70, pt.y() - 8, 140, 16), Qt.AlignCenter, label)

    # Draws dashed distance rings centered on home
    def _paint_distance_rings(self, painter: QPainter) -> None:
        if not self._home:
            return
        home_pt = self._to_screen(self._home["lat"], self._home["lng"])
        mpp = self._meters_per_pixel()
        rings = ((1.0, "1 mi"), (3.0, "3 mi"), (5.0, "5 mi"), (10.0, "10 mi")) if self._use_miles else (
            (2.0, "2 km"), (5.0, "5 km"), (10.0, "10 km"), (20.0, "20 km")
        )
        unit_meters = 1609.344 if self._use_miles else 1000.0
        ring_pen = QPen(QColor(232, 121, 63, 70), 1, Qt.DashLine)
        label_font = QFont("Segoe UI", 8)
        for dist, tag in rings:
            radius_px = (dist * unit_meters) / mpp
            if radius_px < 28 or radius_px > max(self.width(), self.height()) * 1.4:
                continue
            painter.setPen(ring_pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(home_pt, radius_px, radius_px)
            painter.setFont(label_font)
            painter.setPen(QColor(TEXT_FAINT))
            painter.drawText(
                QRectF(home_pt.x() - 26, home_pt.y() - radius_px - 14, 52, 14),
                Qt.AlignCenter,
                tag,
            )

    # Draws a dashed orange vector from home to the selected store
    def _paint_selected_vector(self, painter: QPainter) -> None:
        if not (0 <= self._highlight < len(self._stores)) or not self._home:
            return
        store = self._stores[self._highlight]
        if store["lat"] is None:
            return
        p0 = self._to_screen(self._home["lat"], self._home["lng"])
        p1 = self._to_screen(store["lat"], store["lng"])
        pen = QPen(QColor(ACCENT), 2, Qt.DashLine)
        painter.setPen(pen)
        painter.drawLine(p0, p1)

    # Draws the square home crosshair beacon
    def _paint_home_beacon(self, painter: QPainter) -> None:
        if not self._home:
            return
        pt = self._to_screen(self._home["lat"], self._home["lng"])
        painter.setPen(QPen(QColor(TEXT), 2))
        painter.setBrush(QColor(BG_ROOT))
        painter.drawRect(QRectF(pt.x() - 7, pt.y() - 7, 14, 14))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ACCENT))
        painter.drawEllipse(pt, 3.5, 3.5)

    # Draws numbered store pins with the active pin on top
    def _paint_pins(self, painter: QPainter) -> None:
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(10)
        painter.setFont(font)

        order = [i for i in range(len(self._stores)) if i != self._highlight]
        if 0 <= self._highlight < len(self._stores):
            order.append(self._highlight)

        for index in order:
            store = self._stores[index]
            if store["lat"] is None:
                continue
            pt = self._to_screen(store["lat"], store["lng"])
            if pt.x() < -30 or pt.x() > self.width() + 30 or pt.y() < -30 or pt.y() > self.height() + 30:
                continue
            active = index == self._highlight
            hovered = index == self._hover
            radius = 14 if active else (12 if hovered else 11)
            if active:
                painter.setPen(QPen(QColor(TEXT), 2.5))
                painter.setBrush(QColor(ACCENT))
                text_color = QColor(ON_ACCENT)
            elif hovered:
                painter.setPen(QPen(QColor(ACCENT_BRIGHT), 2))
                painter.setBrush(QColor(BG_HOVER))
                text_color = QColor(TEXT)
            else:
                painter.setPen(QPen(QColor(ACCENT), 1.8))
                painter.setBrush(QColor(BG_CARD_2))
                text_color = QColor(TEXT)
            painter.drawEllipse(pt, radius, radius)
            painter.setPen(text_color)
            painter.drawText(QRectF(pt.x() - radius, pt.y() - radius, 2 * radius, 2 * radius),
                             Qt.AlignCenter, str(index + 1))

    # Draws a summary callout box above the selected store pin
    def _paint_selected_callout(self, painter: QPainter) -> None:
        if not (0 <= self._highlight < len(self._stores)):
            return
        store = self._stores[self._highlight]
        if store["lat"] is None:
            return
        pt = self._to_screen(store["lat"], store["lng"])
        dist = format_distance(store["distance_km"], self._use_miles)
        title = f"{self._highlight + 1}. {store['name']}"
        sub = f"{dist}  ·  {store['address']}" if store["address"] else dist

        title_font = QFont("Segoe UI", 9)
        title_font.setBold(True)
        sub_font = QFont("Segoe UI", 8)
        painter.setFont(title_font)
        w1 = painter.fontMetrics().horizontalAdvance(title)
        painter.setFont(sub_font)
        w2 = painter.fontMetrics().horizontalAdvance(sub)
        box_w = min(290, max(130, max(w1, w2) + 20))
        box_h = 40 if sub else 24

        bx = max(10.0, min(self.width() - box_w - 10.0, pt.x() - box_w / 2.0))
        by = pt.y() - 22 - box_h
        if by < 44:
            by = pt.y() + 20
        box = QRectF(bx, by, box_w, box_h)
        painter.fillRect(box, QColor(BG_ROOT))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(ACCENT), 1.5))
        painter.drawRect(box)

        painter.setFont(title_font)
        painter.setPen(QColor(TEXT))
        painter.drawText(box.adjusted(8, 3, -8, -18 if sub else -3), Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(title, Qt.ElideRight, int(box_w - 16)))
        if sub:
            painter.setFont(sub_font)
            painter.setPen(QColor(TEXT_MUTED))
            painter.drawText(box.adjusted(8, 20, -8, -3), Qt.AlignLeft | Qt.AlignVCenter,
                             painter.fontMetrics().elidedText(sub, Qt.ElideRight, int(box_w - 16)))

    # Draws the top info bar, scale bar, and attribution badge
    def _paint_hud_bars(self, painter: QPainter, has_tiles: bool) -> None:
        info_font = QFont("Segoe UI", 8)
        info_font.setBold(True)
        painter.setFont(info_font)
        unit_tag = "MI" if self._use_miles else "KM"
        hud_text = f"HOME: {self._home['label'].upper()}  |  Z{self._zoom}  |  {len(self._stores)} PINS  |  {unit_tag}"
        hud_w = min(self.width() - 260, painter.fontMetrics().horizontalAdvance(hud_text) + 18)
        hud_box = QRectF(10, 10, max(140, hud_w), 24)
        painter.fillRect(hud_box, QColor(36, 36, 36, 230))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.drawRect(hud_box)
        painter.setPen(QColor(TEXT_MUTED))
        painter.drawText(hud_box.adjusted(8, 0, -8, 0), Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(hud_text, Qt.ElideRight, int(hud_box.width() - 16)))

        # Dynamic scale bar in miles or kilometres
        mpp = self._meters_per_pixel()
        target_m = mpp * 90.0
        unit_m = 1609.344 if self._use_miles else 1000.0
        steps = (0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0)
        raw_units = target_m / unit_m
        chosen = min(steps, key=lambda s: abs(s - raw_units))
        bar_px = max(36.0, min(140.0, (chosen * unit_m) / mpp))
        label = f"{chosen:g} {'mi' if self._use_miles else 'km'}   N↑"

        scale_box = QRectF(10, self.height() - 32, bar_px + 54, 22)
        painter.fillRect(scale_box, QColor(36, 36, 36, 225))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.drawRect(scale_box)
        painter.setPen(QPen(QColor(ACCENT), 2))
        y_line = self.height() - 16
        painter.drawLine(QPointF(18, y_line), QPointF(18 + bar_px, y_line))
        painter.drawLine(QPointF(18, y_line - 4), QPointF(18, y_line))
        painter.drawLine(QPointF(18 + bar_px, y_line - 4), QPointF(18 + bar_px, y_line))
        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(QColor(TEXT))
        painter.drawText(QRectF(18, self.height() - 31, bar_px + 42, 14), Qt.AlignLeft | Qt.AlignVCenter, label)

        # Attribution badge in bottom right corner
        attr = "© OpenStreetMap contributors" if has_tiles else "Offline tactical grid"
        painter.setFont(QFont("Segoe UI", 8))
        aw = painter.fontMetrics().horizontalAdvance(attr) + 14
        attr_box = QRectF(self.width() - aw - 10, self.height() - 28, aw, 18)
        painter.fillRect(attr_box, QColor(36, 36, 36, 225))
        painter.setPen(QColor(TEXT_MUTED))
        painter.drawText(attr_box, Qt.AlignCenter, attr)

    # Queues an uncached OSM tile for download
    def _request_tile(self, key: tuple) -> None:
        if (not self._tiles_enabled or key in self._tiles or key in self._failed
                or key in self._pending or key in self._queued):
            return
        self._queued.add(key)
        self._queue.append(key)
        self._pump_queue()

    # Dispatches queued tile downloads up to the concurrency limit
    def _pump_queue(self) -> None:
        while self._queue and len(self._pending) < MAX_PARALLEL:
            key = self._queue.pop(0)
            self._queued.discard(key)
            zoom, x, y = key
            request = QNetworkRequest(QUrl(_TILE_URL.format(z=zoom, x=x, y=y)))
            request.setRawHeader(b"User-Agent", _UA)
            reply = self._net.get(request)
            reply.setProperty("tile", key)
            self._pending[key] = reply

    # Darkens downloaded tile images and schedules a repaint
    def _tile_finished(self, reply: QNetworkReply) -> None:
        key = reply.property("tile")
        self._pending.pop(key, None)
        if reply.error() == QNetworkReply.NetworkError.NoError:
            pixmap = _darken_tile(bytes(reply.readAll()))
            if pixmap is not None:
                self._tiles[key] = pixmap
            else:
                self._failed.add(key)
        else:
            self._failed.add(key)
        reply.deleteLater()
        self._pump_queue()
        self.update()

    # Finds the closest store pin within click radius
    def _pin_at(self, position: QPointF) -> int | None:
        best, best_dist = None, 16.0
        for index, store in enumerate(self._stores):
            if store["lat"] is None:
                continue
            pt = self._to_screen(store["lat"], store["lng"])
            dist = math.hypot(pt.x() - position.x(), pt.y() - position.y())
            if dist <= best_dist:
                best, best_dist = index, dist
        return best

    # Activates a clicked pin or begins map dragging
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        hit = self._pin_at(event.position())
        if hit is not None:
            self._highlight = hit
            self.update()
            self.storeActivated.emit(hit)
            return
        self._drag_from = event.position()
        self._drag_center = latlng_to_world(self._center[0], self._center[1], self._zoom)
        self.setCursor(Qt.ClosedHandCursor)

    # Pans while dragging or shows store tooltips on hover
    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None and self._drag_center is not None:
            dx = event.position().x() - self._drag_from.x()
            dy = event.position().y() - self._drag_from.y()
            self._center = world_to_latlng(self._drag_center[0] - dx, self._drag_center[1] - dy, self._zoom)
            self.update()
            return
        hit = self._pin_at(event.position())
        if hit != self._hover:
            self._hover = hit
            self.update()
            if hit is not None:
                s = self._stores[hit]
                dist = format_distance(s["distance_km"], self._use_miles)
                tip = f"{hit + 1}. {s['name']}"
                if dist:
                    tip += f" ({dist})"
                if s["address"]:
                    tip += f"\n{s['address']}"
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            else:
                QToolTip.hideText()

    # Finishes map panning on mouse release
    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._drag_from is not None:
            self._drag_from = None
            self._drag_center = None
            self.setCursor(Qt.OpenHandCursor)

    # Zooms in on left double click
    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._zoom_towards(1, event.position())

    # Zooms toward the cursor on wheel scroll
    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self._zoom_towards(1 if delta > 0 else -1, event.position())

    # Steps zoom while keeping the geographic point under anchor fixed
    def _zoom_towards(self, step: int, anchor: QPointF) -> None:
        lat, lng = self._from_screen(anchor.x(), anchor.y())
        old = self._zoom
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, self._zoom + step))
        if self._zoom != old:
            wx, wy = latlng_to_world(lat, lng, self._zoom)
            self._center = world_to_latlng(
                wx - (anchor.x() - self.width() / 2.0),
                wy - (anchor.y() - self.height() / 2.0),
                self._zoom,
            )
            self.update()

    # Zooms in around the viewport center
    def _zoom_in(self) -> None:
        self._zoom_towards(1, QPointF(self.width() / 2.0, self.height() / 2.0))

    # Zooms out around the viewport center
    def _zoom_out(self) -> None:
        self._zoom_towards(-1, QPointF(self.width() / 2.0, self.height() / 2.0))

    # Fits all stores and notifies listeners
    def _on_fit_clicked(self) -> None:
        self.showAll()
        self.overviewRequested.emit()

    # Centers immediately on the home point
    def _on_home_clicked(self) -> None:
        if self._home:
            self._center = (self._home["lat"], self._home["lng"])
            self._zoom = max(self._zoom, 13)
            self.update()

    # Toggles dark OSM raster tiles on or off
    def _on_tiles_toggled(self, enabled: bool) -> None:
        self._tiles_enabled = bool(enabled)
        self.update()

    # Repositions HUD buttons and performs initial fit on resize
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        margin = 10
        right = self.width() - margin
        self._btn_tiles.move(right - 54, margin)
        self._btn_home.move(right - 54 - 6 - 56, margin)
        self._btn_fit.move(right - 54 - 6 - 56 - 6 - 64, margin)
        self._btn_zoom_in.move(right - 30, margin + 36)
        self._btn_zoom_out.move(right - 30, margin + 70)
        if self._needs_fit:
            self._fit_bounds()
            self.update()
