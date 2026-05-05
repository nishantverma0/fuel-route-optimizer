"""
fuel_data.py
------------
Loads and pre-processes the fuel price CSV at import time so every API
request is served from memory without touching disk or an external service.

Strategy
--------
The CSV has ~8 000 rows with state + city but *no lat/lon*.
We geocode each unique (city, state) pair against a hard-coded dictionary of
US state centroids so we can do spatial lookups without any external API call.
For cities not in the dictionary we fall back to the state centroid – good
enough for a 500-mile routing window.

This module exposes a single public function:
    get_stations_near_route(route_points, radius_miles=50)
"""

import csv
import math
import functools
from pathlib import Path
from django.conf import settings

# ---------------------------------------------------------------------------
# State centroids (lat, lon) – every US state + DC + territories we care about
# ---------------------------------------------------------------------------
STATE_CENTROIDS: dict[str, tuple[float, float]] = {
    'AL': (32.806671, -86.791130), 'AK': (61.370716, -152.404419),
    'AZ': (33.729759, -111.431221), 'AR': (34.969704, -92.373123),
    'CA': (36.116203, -119.681564), 'CO': (39.059811, -105.311104),
    'CT': (41.597782, -72.755371), 'DE': (39.318523, -75.507141),
    'FL': (27.766279, -81.686783), 'GA': (33.040619, -83.643074),
    'HI': (21.094318, -157.498337), 'ID': (44.240459, -114.478828),
    'IL': (40.349457, -88.986137), 'IN': (39.849426, -86.258278),
    'IA': (42.011539, -93.210526), 'KS': (38.526600, -96.726486),
    'KY': (37.668140, -84.670067), 'LA': (31.169960, -91.867805),
    'ME': (44.693947, -69.381927), 'MD': (39.063946, -76.802101),
    'MA': (42.230171, -71.530106), 'MI': (43.326618, -84.536095),
    'MN': (45.694454, -93.900192), 'MS': (32.741646, -89.678696),
    'MO': (38.456085, -92.288368), 'MT': (46.921925, -110.454353),
    'NE': (41.125370, -98.268082), 'NV': (38.313515, -117.055374),
    'NH': (43.452492, -71.563896), 'NJ': (40.298904, -74.521011),
    'NM': (34.840515, -106.248482), 'NY': (42.165726, -74.948051),
    'NC': (35.630066, -79.806419), 'ND': (47.528912, -99.784012),
    'OH': (40.388783, -82.764915), 'OK': (35.565342, -96.928917),
    'OR': (44.572021, -122.070938), 'PA': (40.590752, -77.209755),
    'RI': (41.680893, -71.511780), 'SC': (33.856892, -80.945007),
    'SD': (44.299782, -99.438828), 'TN': (35.747845, -86.692345),
    'TX': (31.054487, -97.563461), 'UT': (40.150032, -111.862434),
    'VT': (44.045876, -72.710686), 'VA': (37.769337, -78.169968),
    'WA': (47.400902, -121.490494), 'WV': (38.491226, -80.954453),
    'WI': (44.268543, -89.616508), 'WY': (42.755966, -107.302490),
    'DC': (38.897438, -77.026817),
}

# Rough city-level overrides for the most common cities in the CSV
# (city_lower, state) -> (lat, lon)
CITY_COORDS: dict[tuple[str, str], tuple[float, float]] = {
    # A representative subset – covers the most-frequent cities in dataset
    ('new york', 'NY'): (40.7128, -74.0060),
    ('los angeles', 'CA'): (34.0522, -118.2437),
    ('chicago', 'IL'): (41.8781, -87.6298),
    ('houston', 'TX'): (29.7604, -95.3698),
    ('phoenix', 'AZ'): (33.4484, -112.0740),
    ('philadelphia', 'PA'): (39.9526, -75.1652),
    ('san antonio', 'TX'): (29.4241, -98.4936),
    ('dallas', 'TX'): (32.7767, -96.7970),
    ('jacksonville', 'FL'): (30.3322, -81.6557),
    ('austin', 'TX'): (30.2672, -97.7431),
    ('nashville', 'TN'): (36.1627, -86.7816),
    ('denver', 'CO'): (39.7392, -104.9903),
    ('el paso', 'TX'): (31.7619, -106.4850),
    ('las vegas', 'NV'): (36.1699, -115.1398),
    ('memphis', 'TN'): (35.1495, -90.0490),
    ('louisville', 'KY'): (38.2527, -85.7585),
    ('baltimore', 'MD'): (39.2904, -76.6122),
    ('milwaukee', 'WI'): (43.0389, -87.9065),
    ('albuquerque', 'NM'): (35.0844, -106.6504),
    ('tucson', 'AZ'): (32.2226, -110.9747),
    ('fresno', 'CA'): (36.7378, -119.7871),
    ('sacramento', 'CA'): (38.5816, -121.4944),
    ('mesa', 'AZ'): (33.4152, -111.8315),
    ('kansas city', 'MO'): (39.0997, -94.5786),
    ('atlanta', 'GA'): (33.7490, -84.3880),
    ('omaha', 'NE'): (41.2565, -95.9345),
    ('colorado springs', 'CO'): (38.8339, -104.8214),
    ('minneapolis', 'MN'): (44.9778, -93.2650),
    ('tulsa', 'OK'): (36.1540, -95.9928),
    ('arlington', 'TX'): (32.7357, -97.1081),
    ('new orleans', 'LA'): (29.9511, -90.0715),
    ('wichita', 'KS'): (37.6872, -97.3301),
    ('cleveland', 'OH'): (41.4993, -81.6944),
    ('tampa', 'FL'): (27.9506, -82.4572),
    ('bakersfield', 'CA'): (35.3733, -119.0187),
    ('aurora', 'CO'): (39.7294, -104.8319),
    ('anaheim', 'CA'): (33.8353, -117.9145),
    ('santa ana', 'CA'): (33.7455, -117.8677),
    ('corpus christi', 'TX'): (27.8006, -97.3964),
    ('riverside', 'CA'): (33.9806, -117.3755),
    ('st. louis', 'MO'): (38.6270, -90.1994),
    ('lexington', 'KY'): (38.0406, -84.5037),
    ('pittsburgh', 'PA'): (40.4406, -79.9959),
    ('anchorage', 'AK'): (61.2181, -149.9003),
    ('stockton', 'CA'): (37.9577, -121.2908),
    ('cincinnati', 'OH'): (39.1031, -84.5120),
    ('greensboro', 'NC'): (36.0726, -79.7920),
    ('toledo', 'OH'): (41.6528, -83.5379),
    ('newark', 'NJ'): (40.7357, -74.1724),
    ('plano', 'TX'): (33.0198, -96.6989),
    ('henderson', 'NV'): (36.0395, -114.9817),
    ('orlando', 'FL'): (28.5383, -81.3792),
    ('salt lake city', 'UT'): (40.7608, -111.8910),
    ('buffalo', 'NY'): (42.8864, -78.8784),
    ('fort worth', 'TX'): (32.7555, -97.3308),
    ('charlotte', 'NC'): (35.2271, -80.8431),
    ('indianapolis', 'IN'): (39.7684, -86.1581),
    ('columbus', 'OH'): (39.9612, -82.9988),
    ('san diego', 'CA'): (32.7157, -117.1611),
    ('san jose', 'CA'): (37.3382, -121.8863),
    ('san francisco', 'CA'): (37.7749, -122.4194),
    ('seattle', 'WA'): (47.6062, -122.3321),
    ('boston', 'MA'): (42.3601, -71.0589),
    ('portland', 'OR'): (45.5051, -122.6750),
    ('detroit', 'MI'): (42.3314, -83.0458),
    ('oklahoma city', 'OK'): (35.4676, -97.5164),
    ('spokane', 'WA'): (47.6588, -117.4260),
    ('boise', 'ID'): (43.6150, -116.2023),
    ('richmond', 'VA'): (37.5407, -77.4360),
    ('birmingham', 'AL'): (33.5186, -86.8104),
    ('des moines', 'IA'): (41.5868, -93.6250),
    ('rochester', 'NY'): (43.1566, -77.6088),
    ('madison', 'WI'): (43.0731, -89.4012),
    ('lubbock', 'TX'): (33.5779, -101.8552),
    ('jackson', 'MS'): (32.2988, -90.1848),
    ('reno', 'NV'): (39.5296, -119.8138),
    ('grand rapids', 'MI'): (42.9634, -85.6681),
    ('baton rouge', 'LA'): (30.4515, -91.1871),
    ('columbia', 'SC'): (34.0007, -81.0348),
    ('little rock', 'AR'): (34.7465, -92.2896),
    ('fargo', 'ND'): (46.8772, -96.7898),
    ('akron', 'OH'): (41.0814, -81.5190),
    ('glendale', 'AZ'): (33.5387, -112.1860),
    ('scottsdale', 'AZ'): (33.4942, -111.9261),
    ('norfolk', 'VA'): (36.8508, -76.2859),
    ('laredo', 'TX'): (27.5306, -99.4803),
    ('modesto', 'CA'): (37.6391, -120.9969),
    ('durham', 'NC'): (35.9940, -78.8986),
    ('montgomery', 'AL'): (32.3668, -86.3000),
    ('port arthur', 'TX'): (29.8850, -93.9399),
    ('shreveport', 'LA'): (32.5252, -93.7502),
    ('knoxville', 'TN'): (35.9606, -83.9207),
    ('chattanooga', 'TN'): (35.0456, -85.3097),
    ('lincoln', 'NE'): (40.8136, -96.7026),
    ('amarillo', 'TX'): (35.2220, -101.8313),
    ('sioux falls', 'SD'): (43.5446, -96.7311),
    ('great falls', 'MT'): (47.4941, -111.2833),
    ('billings', 'MT'): (45.7833, -108.5007),
    ('missoula', 'MT'): (46.8721, -113.9940),
    ('cheyenne', 'WY'): (41.1400, -104.8202),
    ('casper', 'WY'): (42.8501, -106.3252),
    ('bismarck', 'ND'): (46.8083, -100.7837),
    ('rapid city', 'SD'): (44.0805, -103.2310),
    ('pocatello', 'ID'): (42.8713, -112.4455),
    ('twin falls', 'ID'): (42.5630, -114.4609),
    ('provo', 'UT'): (40.2338, -111.6585),
    ('ogden', 'UT'): (41.2230, -111.9738),
}

# ---------------------------------------------------------------------------
# Haversine distance helper
# ---------------------------------------------------------------------------
_EARTH_RADIUS_MILES = 3958.8

def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return distance in miles between two (lat, lon) pairs."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * _EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def _resolve_coords(city: str, state: str) -> tuple[float, float]:
    """Best-effort (lat, lon) for a city/state pair."""
    city_clean = city.strip().lower()
    state_clean = state.strip().upper()
    coords = CITY_COORDS.get((city_clean, state_clean))
    if coords:
        return coords
    return STATE_CENTROIDS.get(state_clean, (39.8283, -98.5795))  # US centroid fallback


# ---------------------------------------------------------------------------
# Load CSV into memory once at import time
# ---------------------------------------------------------------------------
def _load_stations(csv_path: Path) -> list[dict]:
    """
    Parse CSV and return a list of station dicts with 'lat' and 'lon' added.
    Duplicate (truckstop_id) rows are de-duplicated by keeping the lowest price.
    """
    seen: dict[int, dict] = {}  # truckstop_id -> best station record

    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                price = float(row['Retail Price'])
                tid = int(row['OPIS Truckstop ID'])
            except (ValueError, KeyError):
                continue

            state = row.get('State', '').strip().upper()
            city = row.get('City', '').strip()
            lat, lon = _resolve_coords(city, state)

            if tid not in seen or price < seen[tid]['price']:
                seen[tid] = {
                    'id': tid,
                    'name': row.get('Truckstop Name', '').strip(),
                    'address': row.get('Address', '').strip(),
                    'city': city,
                    'state': state,
                    'price': round(price, 4),
                    'lat': lat,
                    'lon': lon,
                }

    return list(seen.values())


@functools.lru_cache(maxsize=1)
def all_stations() -> list[dict]:
    """Return all stations, loaded and cached on first call."""
    return _load_stations(settings.FUEL_PRICES_CSV)


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------
def get_stations_near_route(
    route_points: list[tuple[float, float]],
    radius_miles: float = 75,
) -> list[dict]:
    """
    Return stations within `radius_miles` of *any* point on the route.

    route_points: list of (lat, lon) sampled along the OSRM route polyline.
    """
    stations = all_stations()
    nearby: dict[int, dict] = {}

    for station in stations:
        slat, slon = station['lat'], station['lon']
        for rlat, rlon in route_points:
            d = haversine(slat, slon, rlat, rlon)
            if d <= radius_miles:
                sid = station['id']
                if sid not in nearby or d < nearby[sid].get('_dist', 9999):
                    entry = dict(station)
                    entry['_dist'] = d
                    nearby[sid] = entry
                break  # only need one route point match per station

    return list(nearby.values())
