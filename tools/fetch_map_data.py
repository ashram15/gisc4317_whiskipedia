from __future__ import annotations

import argparse
import base64
import csv
import datetime
import gzip
import hashlib
import io
import json
import math
import sqlite3
import struct
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

# Add project root to import path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import osm_stores
UA = {"User-Agent": "Whiskipedia/1.0 offline-data-fetch"}

# Dallas bounding box and external data endpoints
DALLAS_BBOX = (-97.05, 32.60, -96.55, 33.05)
MAX_ZOOM = 15
ZIP_MARGIN = 0.25

LEAFLET = {
    "leaflet.js": ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
                   "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="),
    "leaflet.css": ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
                    "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="),
}
PROTOMAPS_LEAFLET = "https://unpkg.com/protomaps-leaflet@5.1.0/dist/protomaps-leaflet.js"
CENSUS_ZCTA = ("https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
               "2020_Gazetteer/2020_Gaz_zcta_national.zip")
OVERPASS = "https://overpass-api.de/api/interpreter"


# Downloads bytes over HTTP with optional byte range and exponential backoff
def http_get(url: str, *, data: bytes | None = None, rng: tuple[int, int] | None = None,
             tries: int = 6) -> bytes:
    headers = dict(UA)
    if rng is not None:
        headers["Range"] = f"bytes={rng[0]}-{rng[0] + rng[1] - 1}"
    delay = 5.0
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=180) as r:
                body = r.read()
            if rng is not None and len(body) != rng[1]:
                raise IOError(f"range returned {len(body)} bytes, wanted {rng[1]}")
            return body
        except Exception as exc:
            if attempt == tries - 1:
                raise
            print(f"  retry in {delay:.0f}s ({exc})", flush=True)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


# Computes a SHA256 subresource integrity digest
def sri(body: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(body).digest()).decode()


# Downloads Leaflet and Protomaps browser bundles if requested
def fetch_vendor() -> None:
    out = ROOT / "vendor" / "leaflet"
    out.mkdir(parents=True, exist_ok=True)
    for name, (url, want) in LEAFLET.items():
        body = http_get(url)
        if sri(body) != want:
            raise SystemExit(f"{name}: integrity mismatch ({sri(body)} != {want})")
        (out / name).write_bytes(body)
        print(f"vendor/leaflet/{name}: {len(body)} bytes, SRI ok")
    out = ROOT / "vendor" / "protomaps-leaflet"
    out.mkdir(parents=True, exist_ok=True)
    body = http_get(PROTOMAPS_LEAFLET)
    (out / "protomaps-leaflet.js").write_bytes(body)
    print(f"vendor/protomaps-leaflet/protomaps-leaflet.js: {len(body)} bytes, {sri(body)}")
    (ROOT / "vendor" / "SOURCES.txt").write_text(
        "leaflet 1.9.4 (BSD-2-Clause)  https://unpkg.com/leaflet@1.9.4/dist/\n"
        f"  leaflet.js  {LEAFLET['leaflet.js'][1]}\n"
        f"  leaflet.css {LEAFLET['leaflet.css'][1]}\n"
        f"protomaps-leaflet 5.1.0 (BSD-3-Clause)  {PROTOMAPS_LEAFLET}\n"
        f"  protomaps-leaflet.js {sri(body)}\n", encoding="utf-8")


# Decodes an unsigned protobuf varint from a byte buffer
def _varint(buf: bytes, pos: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


# Decompresses gzipped PMTiles sections when compression flag is 2
def _decompress(raw: bytes, compression: int) -> bytes:
    return gzip.decompress(raw) if compression == 2 else raw


# Parses a PMTiles v3 directory block into tile entry tuples
def _parse_dir(raw: bytes, compression: int) -> list[tuple[int, int, int, int]]:
    buf = _decompress(raw, compression)
    n, pos = _varint(buf, 0)
    ids, runs, lens, offs = [], [], [], []
    last = 0
    for _ in range(n):
        v, pos = _varint(buf, pos)
        last += v
        ids.append(last)
    for _ in range(n):
        v, pos = _varint(buf, pos)
        runs.append(v)
    for _ in range(n):
        v, pos = _varint(buf, pos)
        lens.append(v)
    for i in range(n):
        v, pos = _varint(buf, pos)
        offs.append(offs[i - 1] + lens[i - 1] if v == 0 and i > 0 else v - 1)
    return list(zip(ids, runs, lens, offs))


# Converts a slippy map tile coordinate into a PMTiles Hilbert id
def _zxy_to_id(z: int, x: int, y: int) -> int:
    acc = (4 ** z - 1) // 3
    n = 2 ** z
    d = 0
    s = n // 2
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                x, y = n - 1 - x, n - 1 - y
            x, y = y, x
        s //= 2
    return acc + d


# Converts longitude and latitude into slippy map tile indices
def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


# Finds the most recent available daily Protomaps PMTiles archive
def _latest_build() -> str:
    day = datetime.date.today()
    for _ in range(10):
        url = f"https://build.protomaps.com/{day:%Y%m%d}.pmtiles"
        try:
            urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers=UA),
                                   timeout=60)
            return url
        except Exception:
            day -= datetime.timedelta(days=1)
    raise SystemExit("no Protomaps daily build found in the last 10 days")


# Downloads Dallas vector tiles into an MBTiles SQLite archive
def fetch_map() -> None:
    url = _latest_build()
    print("source build:", url)
    h = http_get(url, rng=(0, 127))
    if h[:7] != b"PMTiles" or h[7] != 3:
        raise SystemExit("not a PMTiles v3 archive")
    (root_off, root_len, meta_off, meta_len, leaf_off, _leaf_len, data_off, _data_len,
     *_counts) = struct.unpack_from("<11Q", h, 8)
    _clustered, internal_c, tile_c, tile_type, _minz, maxz = struct.unpack_from("<6B", h, 96)
    if tile_type != 1:
        raise SystemExit(f"unexpected tile type {tile_type} (want MVT)")
    meta = json.loads(_decompress(http_get(url, rng=(meta_off, meta_len)), internal_c))
    root = _parse_dir(http_get(url, rng=(root_off, root_len)), internal_c)
    leaves: dict[int, list] = {}

    def find(entries, tid):
        lo, hi = 0, len(entries) - 1
        while lo <= hi:
            m = (lo + hi) // 2
            if entries[m][0] < tid:
                lo = m + 1
            elif entries[m][0] > tid:
                hi = m - 1
            else:
                return entries[m]
        if hi >= 0 and (entries[hi][1] == 0 or tid - entries[hi][0] < entries[hi][1]):
            return entries[hi]
        return None

    def lookup(tid):
        entries = root
        for _ in range(4):
            e = find(entries, tid)
            if e is None:
                return None
            if e[1] > 0:
                return e
            if e[3] not in leaves:
                leaves[e[3]] = _parse_dir(http_get(url, rng=(leaf_off + e[3], e[2])),
                                          internal_c)
            entries = leaves[e[3]]
        return None

    wanted: dict[tuple[int, int, int], tuple[int, int]] = {}
    minlon, minlat, maxlon, maxlat = DALLAS_BBOX
    for z in range(0, min(MAX_ZOOM, maxz) + 1):
        x0, y0 = _tile_xy(minlon, maxlat, z)
        x1, y1 = _tile_xy(maxlon, minlat, z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                e = lookup(_zxy_to_id(z, x, y))
                if e is not None:
                    wanted[(z, x, y)] = (e[3], e[2])
    unique = sorted(set(wanted.values()))
    total = sum(length for _off, length in unique)
    print(f"{len(wanted)} tiles, {len(unique)} distinct, {total / 1e6:.1f} MB")

    groups: list[list[tuple[int, int]]] = []
    for off, length in unique:
        if groups:
            g_start = groups[-1][0][0]
            g_end = groups[-1][-1][0] + groups[-1][-1][1]
            if off - g_end <= 256 * 1024 and off + length - g_start <= 16 * 1024 * 1024:
                groups[-1].append((off, length))
                continue
        groups.append([(off, length)])
    blobs: dict[tuple[int, int], bytes] = {}
    for i, g in enumerate(groups, 1):
        start = g[0][0]
        end = max(off + length for off, length in g)
        body = http_get(url, rng=(data_off + start, end - start))
        for off, length in g:
            blobs[(off, length)] = body[off - start: off - start + length]
        print(f"  range {i}/{len(groups)}: {(end - start) / 1e6:.1f} MB", flush=True)

    out = ROOT / "data" / "maps" / "dallas.mbtiles"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE metadata (name TEXT, value TEXT);
        CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER,
                            tile_row INTEGER, tile_data BLOB);
        CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row);
    """)
    for (z, x, y), key in wanted.items():
        data = blobs[key]
        if tile_c != 2:
            data = gzip.compress(_decompress(data, tile_c))
        db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (z, x, (2 ** z - 1) - y, data))
    meta_rows = {
        "name": "Dallas, TX (Protomaps basemap)",
        "format": "pbf",
        "minzoom": "0",
        "maxzoom": str(min(MAX_ZOOM, maxz)),
        "bounds": ",".join(str(v) for v in DALLAS_BBOX),
        "center": f"{(minlon + maxlon) / 2},{(minlat + maxlat) / 2},11",
        "attribution": "© OpenStreetMap contributors; Protomaps",
        "source": url,
        "json": json.dumps({"vector_layers": meta.get("vector_layers", [])}),
        "basemap_version": str(meta.get("version", "")),
    }
    db.executemany("INSERT INTO metadata VALUES (?,?)", meta_rows.items())
    db.commit()
    db.close()
    tmp.replace(out)
    print(f"data/maps/dallas.mbtiles: {out.stat().st_size / 1e6:.1f} MB")


# Fetches Dallas grocery stores from Overpass and writes dallas_stores JSON
def fetch_stores() -> None:
    query = osm_stores.query_bbox(*DALLAS_BBOX)
    body = http_get(OVERPASS, data=urllib.parse.urlencode({"data": query}).encode(), tries=8)
    stores = osm_stores.parse(body)
    out = ROOT / "data" / "dallas_stores.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "attribution": "© OpenStreetMap contributors, ODbL 1.0 (openstreetmap.org/copyright)",
        "fetched": datetime.date.today().isoformat(),
        "bbox": DALLAS_BBOX,
        "stores": stores,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"data/dallas_stores.json: {len(stores)} stores")


# Downloads US Census ZCTA centroids for the Dallas region
def fetch_zips() -> None:
    raw = http_get(CENSUS_ZCTA)
    print(f"census gazetteer zip: {len(raw) / 1e6:.2f} MB")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".txt"))
        text = zf.read(name).decode("utf-8")
    minlon, minlat, maxlon, maxlat = DALLAS_BBOX
    rows = []
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in next(reader)]
    i_zip, i_lat, i_lng = header.index("GEOID"), header.index("INTPTLAT"), header.index("INTPTLONG")
    for r in reader:
        lat, lng = float(r[i_lat]), float(r[i_lng].strip())
        if (minlat - ZIP_MARGIN <= lat <= maxlat + ZIP_MARGIN
                and minlon - ZIP_MARGIN <= lng <= maxlon + ZIP_MARGIN):
            rows.append((r[i_zip].strip(), round(lat, 6), round(lng, 6)))
    rows.sort()
    out = ROOT / "data" / "dallas_zips.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["zip", "lat", "lng"])
        w.writerows(rows)
    print(f"data/dallas_zips.csv: {len(rows)} ZIP codes")


# Available CLI download steps
STEPS = {"vendor": fetch_vendor, "map": fetch_map, "stores": fetch_stores, "zips": fetch_zips}


# Parses CLI flags and runs the requested download steps
def main() -> int:
    ap = argparse.ArgumentParser(description='Download the offline grocery-map data for Dallas, TX.')
    ap.add_argument("--only", choices=sorted(STEPS), action="append")
    args = ap.parse_args()
    for name in args.only or list(STEPS):
        print(f"== {name}", flush=True)
        STEPS[name]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
