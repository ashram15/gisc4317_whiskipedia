"""Native slippy map widget: online OpenStreetMap tiles drawn with QPainter.

No QtWebEngine and no OpenGL needed, so the grocery map works in any Qt
session. Pins open a popup with the store name, address and distance.
"""

from __future__ import annotations

import math
import os

from PySide6.QtCore import (QPointF, QRect, QRectF, QSize, QStandardPaths,
                            Qt, QUrl, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics,
                           QPainter, QPen, QPixmap)
from PySide6.QtNetwork import (QNetworkAccessManager, QNetworkDiskCache,
                               QNetworkReply, QNetworkRequest)
from PySide6.QtWidgets import QPushButton, QWidget

ACCENT = "#1C1C1C"
ON_ACCENT = "#FFFFFF"
TEXT_MUTED = "#6E6E6E"

TILE = 256
MIN_ZOOM = 3
MAX_ZOOM = 19
MAX_PARALLEL = 6
_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
_UA = b"Whiskipedia/1.0 (desktop recipe app; native map)"
_ATTR = "\u00a9 OpenStreetMap contributors"
_OFFLINE_HINT = "Map tiles unavailable \u2014 check your connection"

_BUTTON_QSS = """
QPushButton { background: #ffffff; border: 1px solid #cfcfcf; border-radius: 4px;
              color: #1c1c1c; font: 600 12px "Segoe UI"; padding: 0 6px; }
QPushButton:hover { background: #f4f4f4; }
QPushButton:pressed { background: #e8e8e8; }
"""


def _clamp_lat(lat: float) -> float:
    return max(-85.05112878, min(85.05112878, float(lat)))


def latlng_to_world(lat: float, lng: float, zoom: int) -> tuple[float, float]:
    """Web-Mercator pixel coordinates for a point at an integer zoom level."""
    span = TILE * (2 ** zoom)
    x = (lng + 180.0) / 360.0 * span
    rad = math.radians(_clamp_lat(lat))
    y = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * span
    return x, y


def world_to_latlng(x: float, y: float, zoom: int) -> tuple[float, float]:
    span = TILE * (2 ** zoom)
    lng = x / span * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * y / span
    lat = math.degrees(math.atan(math.sinh(n)))
    return _clamp_lat(lat), lng


class StoreRasterMap(QWidget):
    """Slippy map drawn with QPainter over cached OpenStreetMap PNG tiles."""

    storeActivated = Signal(int)
    overviewRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

        self._center = (32.7767, -96.7970)      # downtown Dallas
        self._zoom = 11
        self._home: dict | None = None
        self._stores: list[dict] = []
        self._highlight = -1
        self._selected: int | None = None
        self._popup_rect: QRectF | None = None
        self._link_rect: QRectF | None = None

        self._tiles: dict[tuple, QPixmap] = {}
        self._failed: set[tuple] = set()
        self._pending: dict[tuple, QNetworkReply] = {}
        self._queue: list[tuple] = []
        self._queued: set[tuple] = set()
        self._needs_fit = True

        self._net = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.CacheLocation)
        if not base:
            base = os.path.join(os.path.expanduser("~"), ".cache")
        tiles_dir = os.path.join(base, "whiskipedia-tiles")
        try:
            os.makedirs(tiles_dir, exist_ok=True)
        except OSError:
            pass
        cache.setCacheDirectory(tiles_dir)
        cache.setMaximumCacheSize(200 * 1024 * 1024)
        self._net.setCache(cache)
        self._net.finished.connect(self._tile_finished)

        self._drag_from: QPointF | None = None
        self._drag_center: tuple[float, float] | None = None

        self._zoom_in = self._button("+", self._zoom_step_in)
        self._zoom_out = self._button("\u2212", self._zoom_step_out)
        self._overview = self._button("All stores", self._show_all_clicked, wide=True)

    # -- construction helpers -------------------------------------------------

    def _button(self, text: str, slot, wide: bool = False) -> QPushButton:
        btn = QPushButton(text, self)
        btn.setStyleSheet(_BUTTON_QSS)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(slot)
        btn.setFixedHeight(30)
        btn.setFixedWidth(84 if wide else 30)
        return btn

    def sizeHint(self) -> QSize:
        return QSize(560, 460)

    # -- public API (mirrors StoreMapView) ------------------------------------

    def setHome(self, lat: float, lng: float, label: str) -> None:
        self._home = {"lat": _clamp_lat(lat), "lng": float(lng), "label": str(label)}
        if not self._stores:
            self._center = (self._home["lat"], self._home["lng"])
        self.update()

    def setStores(self, stores) -> None:
        self._stores = [self._payload(s) for s in stores]
        self._highlight = -1
        self._selected = None
        self._needs_fit = True
        self._fit()
        self.update()

    def appendStores(self, stores) -> None:
        self._stores.extend(self._payload(s) for s in stores)
        self.update()

    def setHighlight(self, index: int) -> None:
        if index == self._highlight:
            return
        self._highlight = index
        self._selected = index if index >= 0 else None
        if 0 <= index < len(self._stores) and self._stores[index]["lat"] is not None:
            store = self._stores[index]
            self._center = (store["lat"], store["lng"])
            self._zoom = max(self._zoom, 13)
        self.update()

    def showAll(self) -> None:
        self._fit()
        self.update()

    @property
    def raster_enabled(self) -> bool:
        return True

    # -- data ----------------------------------------------------------------

    @staticmethod
    def _payload(s) -> dict:
        get = s.get if isinstance(s, dict) else (lambda k, d=None: s[k] if k in s else d)
        lat, lng = get("lat"), get("lng")
        dist = get("distance_km")
        return {"name": str(get("name", "")),
                "lat": None if lat is None else _clamp_lat(lat),
                "lng": None if lng is None else float(lng),
                "address": str(get("address", "") or ""),
                "distance_km": None if dist is None else round(float(dist), 2)}

    def _fit(self) -> None:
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
        pad_x, pad_y = 70.0, 70.0
        chosen = MIN_ZOOM
        for zoom in range(min(MAX_ZOOM, 15), MIN_ZOOM - 1, -1):
            x0, y0 = latlng_to_world(lat0, lng0, zoom)
            x1, y1 = latlng_to_world(lat1, lng1, zoom)
            if (x1 - x0) <= self.width() - pad_x and (y1 - y0) <= self.height() - pad_y:
                chosen = zoom
                break
        self._zoom = chosen

    # -- geometry -------------------------------------------------------------

    def _center_world(self) -> tuple[float, float]:
        return latlng_to_world(self._center[0], self._center[1], self._zoom)

    def _to_screen(self, lat: float, lng: float) -> QPointF:
        cx, cy = self._center_world()
        wx, wy = latlng_to_world(lat, lng, self._zoom)
        return QPointF(wx - cx + self.width() / 2.0, wy - cy + self.height() / 2.0)

    def _from_screen(self, x: float, y: float) -> tuple[float, float]:
        cx, cy = self._center_world()
        return world_to_latlng(cx + x - self.width() / 2.0,
                               cy + y - self.height() / 2.0, self._zoom)

    # -- painting -------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#eceae4"))
        self._paint_tiles(painter)
        self._paint_pins(painter)
        self._paint_attribution(painter)
        self._paint_popup(painter)
        if self._failed and not self._tiles:
            painter.setPen(QColor(TEXT_MUTED))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(self.rect().adjusted(12, 0, -12, -10),
                             Qt.AlignLeft | Qt.AlignBottom, _OFFLINE_HINT)
        painter.end()

    def _paint_tiles(self, painter: QPainter) -> None:
        cx, cy = self._center_world()
        left = cx - self.width() / 2.0
        top = cy - self.height() / 2.0
        span = 2 ** self._zoom
        x0 = int(math.floor(left / TILE))
        x1 = int(math.floor((left + self.width()) / TILE))
        y0 = int(math.floor(top / TILE))
        y1 = int(math.floor((top + self.height()) / TILE))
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
                else:
                    painter.fillRect(QRectF(px, py, TILE + 1, TILE + 1),
                                     QColor("#e3e1da"))
                    self._request_tile(key)

    def _paint_pins(self, painter: QPainter) -> None:
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(10)
        for index, store in enumerate(self._stores):
            if store["lat"] is None:
                continue
            point = self._to_screen(store["lat"], store["lng"])
            if (point.x() < -40 or point.x() > self.width() + 40
                    or point.y() < -40 or point.y() > self.height() + 40):
                continue
            active = index == self._highlight
            radius = 15 if active else 12
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.setBrush(QColor(ACCENT))
            painter.drawEllipse(point, radius, radius)
            painter.setPen(QColor(ON_ACCENT))
            painter.setFont(font)
            painter.drawText(QRectF(point.x() - radius, point.y() - radius,
                                    2 * radius, 2 * radius),
                             Qt.AlignCenter, str(index + 1))
        if self._home:
            point = self._to_screen(self._home["lat"], self._home["lng"])
            painter.setPen(QPen(QColor("#ffffff"), 3))
            painter.setBrush(QColor("#2b6cb0"))
            painter.drawEllipse(point, 7, 7)

    def _paint_attribution(self, painter: QPainter) -> None:
        painter.setFont(QFont("Segoe UI", 8))
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(_ATTR) + 12
        box = QRectF(self.width() - width - 6, self.height() - 20, width, 16)
        painter.fillRect(box, QColor(255, 255, 255, 200))
        painter.setPen(QColor("#4a4a4a"))
        painter.drawText(box, Qt.AlignCenter, _ATTR)

    def _paint_popup(self, painter: QPainter) -> None:
        self._popup_rect = None
        self._link_rect = None
        if self._selected is None or not (0 <= self._selected < len(self._stores)):
            return
        store = self._stores[self._selected]
        if store["lat"] is None:
            return
        point = self._to_screen(store["lat"], store["lng"])
        if (point.x() < -40 or point.x() > self.width() + 40
                or point.y() < -40 or point.y() > self.height() + 40):
            return

        name_font = QFont("Segoe UI")
        name_font.setBold(True)
        name_font.setPixelSize(12)
        body_font = QFont("Segoe UI")
        body_font.setPixelSize(11)
        name_fm = QFontMetrics(name_font)
        body_fm = QFontMetrics(body_font)

        width = 270
        pad = 10
        address = store["address"] or "No address listed"
        text_width = width - 2 * pad
        address_rect = body_fm.boundingRect(
            QRect(0, 0, text_width, 600), Qt.TextWordWrap, address)
        distance = store["distance_km"]
        dist_text = f"{distance:.1f} km away" if distance is not None else ""
        link_text = "Directions in OpenStreetMap \u2197"

        height = pad + name_fm.height() + 3 + address_rect.height()
        if dist_text:
            height += 3 + body_fm.height()
        height += 8 + body_fm.height() + pad

        x = point.x() - width / 2.0
        y = point.y() - height - 16
        if y < 6:
            y = point.y() + 18
        x = max(6.0, min(x, self.width() - width - 6.0))
        y = max(6.0, min(y, self.height() - height - 6.0))
        rect = QRectF(x, y, width, height)

        painter.setPen(QPen(QColor("#c9c9c9"), 1))
        painter.setBrush(QColor(255, 255, 255, 246))
        painter.drawRoundedRect(rect, 6, 6)

        text_x = x + pad
        cursor_y = y + pad
        painter.setFont(name_font)
        painter.setPen(QColor("#1c1c1c"))
        painter.drawText(QRectF(text_x, cursor_y, text_width, name_fm.height()),
                         Qt.AlignLeft | Qt.AlignVCenter, store["name"])
        cursor_y += name_fm.height() + 3
        painter.setFont(body_font)
        painter.setPen(QColor("#4a4a4a"))
        painter.drawText(QRectF(text_x, cursor_y, text_width,
                                address_rect.height()),
                         Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, address)
        cursor_y += address_rect.height()
        if dist_text:
            cursor_y += 3
            painter.setPen(QColor(TEXT_MUTED))
            painter.drawText(QRectF(text_x, cursor_y, text_width,
                                    body_fm.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, dist_text)
            cursor_y += body_fm.height()
        cursor_y += 8
        link_rect = QRectF(text_x, cursor_y, text_width, body_fm.height())
        painter.setPen(QColor("#2b6cb0"))
        painter.drawText(link_rect, Qt.AlignLeft | Qt.AlignVCenter, link_text)
        painter.setPen(QPen(QColor("#2b6cb0"), 1))
        painter.drawLine(int(text_x), int(link_rect.bottom() - 1),
                         int(text_x + body_fm.horizontalAdvance(link_text)),
                         int(link_rect.bottom() - 1))

        self._popup_rect = rect
        self._link_rect = link_rect

    def _open_directions(self, store: dict) -> None:
        query = []
        if self._home:
            query.append(f"from={self._home['lat']},{self._home['lng']}")
        query.append(f"to={store['lat']},{store['lng']}")
        QDesktopServices.openUrl(
            QUrl("https://www.openstreetmap.org/directions?" + "&".join(query)))

    # -- tiles ----------------------------------------------------------------

    def _request_tile(self, key: tuple) -> None:
        if (key in self._tiles or key in self._failed or key in self._pending
                or key in self._queued):
            return
        self._queued.add(key)
        self._queue.append(key)
        self._pump_queue()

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

    def _tile_finished(self, reply: QNetworkReply) -> None:
        key = reply.property("tile")
        self._pending.pop(key, None)
        if reply.error() == QNetworkReply.NetworkError.NoError:
            data = bytes(reply.readAll())
            pixmap = QPixmap()
            if pixmap.loadFromData(data, "PNG"):
                self._tiles[key] = pixmap
            else:
                self._failed.add(key)
        else:
            self._failed.add(key)
        reply.deleteLater()
        self._pump_queue()
        self.update()

    # -- interaction ----------------------------------------------------------

    def _pin_at(self, position: QPointF) -> int | None:
        best, best_dist = None, 16.0
        for index, store in enumerate(self._stores):
            if store["lat"] is None:
                continue
            point = self._to_screen(store["lat"], store["lng"])
            dist = math.hypot(point.x() - position.x(), point.y() - position.y())
            if dist <= best_dist:
                best, best_dist = index, dist
        return best

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        pos = event.position()
        if self._link_rect is not None and self._link_rect.contains(pos):
            if self._selected is not None:
                self._open_directions(self._stores[self._selected])
            return
        if self._popup_rect is not None and self._popup_rect.contains(pos):
            return
        hit = self._pin_at(pos)
        if hit is not None:
            self._selected = hit
            self._highlight = hit
            self.update()
            self.storeActivated.emit(hit)
            return
        self._selected = None
        self.update()
        self._drag_from = pos
        self._drag_center = self._center_world()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None and self._drag_center is not None:
            dx = event.position().x() - self._drag_from.x()
            dy = event.position().y() - self._drag_from.y()
            self._center = world_to_latlng(self._drag_center[0] - dx,
                                           self._drag_center[1] - dy, self._zoom)
            self.update()
            return
        over_link = (self._link_rect is not None
                     and self._link_rect.contains(event.position()))
        self.setCursor(Qt.PointingHandCursor if over_link
                       else Qt.OpenHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._drag_from is not None:
            self._drag_from = None
            self._drag_center = None
            self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._zoom_towards(1, event.position())

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self._zoom_towards(1 if delta > 0 else -1, event.position())

    def _zoom_towards(self, step: int, anchor: QPointF) -> None:
        lat, lng = self._from_screen(anchor.x(), anchor.y())
        old = self._zoom
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, self._zoom + step))
        if self._zoom != old:
            wx, wy = latlng_to_world(lat, lng, self._zoom)
            self._center = world_to_latlng(
                wx - (anchor.x() - self.width() / 2.0),
                wy - (anchor.y() - self.height() / 2.0), self._zoom)
        self.update()

    def _zoom_step_in(self) -> None:
        self._zoom_towards(1, QPointF(self.width() / 2.0, self.height() / 2.0))

    def _zoom_step_out(self) -> None:
        self._zoom_towards(-1, QPointF(self.width() / 2.0, self.height() / 2.0))

    def _show_all_clicked(self) -> None:
        self.showAll()
        self.overviewRequested.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        margin = 8
        self._overview.move(self.width() - margin - 84, margin)
        self._zoom_in.move(self.width() - margin - 30, margin + 38)
        self._zoom_out.move(self.width() - margin - 30, margin + 72)
        if self._needs_fit:
            self._fit()
            self.update()
