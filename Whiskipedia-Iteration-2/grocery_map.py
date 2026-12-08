import html
import json
from pathlib import Path

import folium
import geopandas as gpd
from pyproj import CRS, Transformer
from shapely.geometry import Point

HERE = Path(__file__).resolve().parent
STORES_JSON = HERE / "data" / "dallas_stores.json"
WGS84 = "EPSG:4326"
WEB_MERCATOR = "EPSG:3857"


# --- 1. LOAD GROCERY STORE VECTOR DATA (POINTS) ---
def load_stores(filepath: str = None) -> gpd.GeoDataFrame:
    """Load store points from a GIS file, or the bundled Dallas supermarket data."""
    if filepath:
        return gpd.read_file(filepath).to_crs(WGS84)

    with STORES_JSON.open(encoding="utf-8") as f:
        payload = json.load(f)
    stores = [s for s in payload.get("stores", [])
              if s.get("lat") is not None and s.get("lng") is not None]
    if not stores:  # keep a tiny fallback so the map still opens
        stores = [{"name": "Kroger", "lon": -96.7970, "lat": 32.8150},
                  {"name": "Whole Foods", "lon": -96.8080, "lat": 32.7990}]

    geometry = [Point(s["lng"], s["lat"]) for s in stores]
    return gpd.GeoDataFrame(stores, geometry=geometry, crs=WGS84)


# --- 2. TRANSFORM CRS (PYPROJ) & BUFFER (SHAPELY) ---
def find_nearby_stores(user_lon: float, user_lat: float, radius_m: float,
                       stores_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Transform to metres (EPSG:3857), buffer, filter, then return EPSG:4326."""
    transformer = Transformer.from_crs(CRS(WGS84), CRS(WEB_MERCATOR), always_xy=True)
    user_x, user_y = transformer.transform(user_lon, user_lat)
    user_point = Point(user_x, user_y)
    search_buffer = user_point.buffer(radius_m)

    projected = stores_gdf.to_crs(WEB_MERCATOR)
    nearby = projected[projected.geometry.within(search_buffer)].copy()
    if nearby.empty:
        nearby["distance_km"] = []
        return nearby.to_crs(WGS84)

    nearby["distance_km"] = (nearby.geometry.distance(user_point) / 1000.0).round(2)
    return nearby.sort_values("distance_km").to_crs(WGS84)


# --- 3. GENERATE INTERACTIVE WEB MAP (FOLIUM / LEAFLET) ---
def create_grocery_map(user_lon: float, user_lat: float, radius_m: float,
                       nearby_gdf: gpd.GeoDataFrame,
                       output_html: str = "grocery_map.html") -> str:
    """Build an interactive Folium map (name, address and distance popups)."""
    m = folium.Map(location=[user_lat, user_lon], zoom_start=13,
                   tiles="OpenStreetMap", control_scale=True)

    folium.Marker(
        [user_lat, user_lon],
        popup="Your search location",
        tooltip="Your search location",
        icon=folium.Icon(color="blue", icon="home"),
    ).add_to(m)
    folium.Circle(
        [user_lat, user_lon], radius=radius_m, color="blue",
        fill=True, fill_opacity=0.06, weight=1, dash_array="6",
    ).add_to(m)

    for _, row in nearby_gdf.iterrows():
        lon, lat = row.geometry.x, row.geometry.y
        name = html.escape(str(row.get("name") or "Grocery store"))
        address = html.escape(str(row.get("address") or "Address not listed"))
        distance = row.get("distance_km")
        distance_line = (f"<br><span style='color:#555'>{float(distance):.1f} km away"
                         "</span>") if distance is not None else ""
        popup = folium.Popup(f"<b>{name}</b><br>{address}{distance_line}", max_width=280)
        folium.Marker(
            [lat, lon], popup=popup, tooltip=name,
            icon=folium.Icon(color="green", icon="shopping-cart"),
        ).add_to(m)

    if not nearby_gdf.empty:
        lats = [user_lat] + [g.y for g in nearby_gdf.geometry]
        lons = [user_lon] + [g.x for g in nearby_gdf.geometry]
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]])

    m.save(output_html)
    return output_html


# --- QUICK STANDALONE TEST ---
if __name__ == "__main__":
    user_lon, user_lat = -96.8, 32.8
    radius_meters = 5000

    stores = load_stores()
    nearby = find_nearby_stores(user_lon, user_lat, radius_meters, stores)
    print("Nearby stores:\n", nearby[["name", "address", "distance_km"]])
    print(f"Map saved to {create_grocery_map(user_lon, user_lat, radius_meters, nearby)}")
