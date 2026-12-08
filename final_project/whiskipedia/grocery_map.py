import folium
import geopandas as gpd
from pyproj import CRS, Transformer
from shapely.geometry import Point


# --- 1. LOAD GROCERY STORE VECTOR DATA (POINTS) ---
def load_stores(filepath: str = None) -> gpd.GeoDataFrame:
    """Load store points from a GIS file, or use sample US grocery data."""
    if filepath:
        return gpd.read_file(filepath).to_crs("EPSG:4326")

    # Sample US grocery stores (longitude, latitude in EPSG:4326)
    sample_data = [
        {"name": "Kroger", "lon": -96.7970, "lat": 32.8150},
        {"name": "Trader Joe's", "lon": -96.7700, "lat": 32.8130},
        {"name": "Whole Foods", "lon": -96.8080, "lat": 32.7990},
        {"name": "H-E-B", "lon": -96.8200, "lat": 33.0500},
    ]
    geometry = [Point(s["lon"], s["lat"]) for s in sample_data]
    return gpd.GeoDataFrame(sample_data, geometry=geometry, crs="EPSG:4326")


# --- 2. TRANSFORM CRS (PYPROJ) & BUFFER (SHAPELY) ---
def find_nearby_stores(user_lon: float, user_lat: float, radius_m: float,
                       stores_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Transform coordinates to meters (EPSG:3857) and buffer to find nearby stores."""
    source_crs = CRS("EPSG:4326")
    target_crs = CRS("EPSG:3857")

    # Enforce traditional GIS x/y (longitude, latitude) order
    transformer = Transformer.from_crs(source_crs, target_crs, always_xy=True)
    user_x, user_y = transformer.transform(user_lon, user_lat)

    # Create a Shapely buffer in meters (EPSG:3857 units)
    search_buffer = Point(user_x, user_y).buffer(radius_m)

    # Project stores to EPSG:3857, filter by buffer, then return in EPSG:4326
    stores_3857 = stores_gdf.to_crs(target_crs)
    nearby = stores_3857[stores_3857.geometry.within(search_buffer)]
    return nearby.to_crs(source_crs)


# --- 3. GENERATE INTERACTIVE WEB MAP (FOLIUM / LEAFLET) ---
def create_grocery_map(user_lon: float, user_lat: float, radius_m: float,
                       nearby_gdf: gpd.GeoDataFrame,
                       output_html: str = "grocery_map.html") -> str:
    """Build an interactive Folium map and save it as an HTML file."""
    m = folium.Map(location=[user_lat, user_lon], zoom_start=12)

    # Mark user location and search radius
    folium.Marker(
        [user_lat, user_lon],
        popup="Your Location",
        icon=folium.Icon(color="blue", icon="home"),
    ).add_to(m)

    folium.Circle(
        location=[user_lat, user_lon],
        radius=radius_m,
        color="blue",
        fill=True,
        fill_opacity=0.1,
    ).add_to(m)

    # Add markers for each nearby grocery store
    for _, row in nearby_gdf.iterrows():
        folium.Marker(
            [row.geometry.y, row.geometry.x],
            popup=row["name"],
            icon=folium.Icon(color="green", icon="shopping-cart"),
        ).add_to(m)

    m.save(output_html)
    return output_html


# --- QUICK STANDALONE TEST ---
if __name__ == "__main__":
    user_lon, user_lat = -96.8, 32.8  # Example coordinates
    radius_meters = 5000              # 5 km (~3.1 miles)

    stores = load_stores()
    nearby = find_nearby_stores(user_lon, user_lat, radius_meters, stores)
    print("Nearby stores:\n", nearby[["name", "geometry"]])

    map_file = create_grocery_map(user_lon, user_lat, radius_meters, nearby)
    print(f"Map saved to {map_file}")