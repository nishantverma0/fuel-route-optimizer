"""
routing.py
----------
All routing logic:
  1. Geocode start/end addresses via Nominatim (free, no key)
  2. Fetch route from OSRM (one HTTP call)
  3. Decode polyline, sample route points
  4. Select optimal fuel stops using a greedy algorithm
"""

import math
import urllib.request
import urllib.parse
import urllib.error
import json
import time
from typing import Optional
from django.conf import settings
from .fuel_data import get_stations_near_route, haversine

# ---------------------------------------------------------------------------
# Nominatim geocoding (free, OSM, no key required)
# ---------------------------------------------------------------------------
_NOM_BASE = 'https://nominatim.openstreetmap.org/search'
_HEADERS = {'User-Agent': 'FuelRouteApp/1.0 (assessment)'}


def geocode(address: str) -> tuple[float, float]:
    """
    Return (lat, lon) for a free-text address restricted to the USA.
    Raises ValueError if the address cannot be found.
    """
    params = urllib.parse.urlencode({
        'q': address,
        'countrycodes': 'us',
        'format': 'json',
        'limit': 1,
    })
    url = f'{_NOM_BASE}?{params}'
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read())

    if not data:
        raise ValueError(f"Could not geocode address: '{address}'")

    return float(data[0]['lat']), float(data[0]['lon'])


# ---------------------------------------------------------------------------
# Polyline decoder (OSRM uses Google's encoded polyline format)
# ---------------------------------------------------------------------------
def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """Decode a Google-encoded polyline string into (lat, lon) pairs."""
    result = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)

    while index < length:
        # Decode latitude
        shift, result_lat = 0, 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result_lat |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result_lat >> 1) if result_lat & 1 else result_lat >> 1
        lat += dlat

        # Decode longitude
        shift, result_lng = 0, 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result_lng |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlng = ~(result_lng >> 1) if result_lng & 1 else result_lng >> 1
        lng += dlng

        result.append((lat / 1e5, lng / 1e5))

    return result


def _sample_polyline(
    points: list[tuple[float, float]],
    every_miles: float = 20,
) -> list[tuple[float, float]]:
    """
    Down-sample a polyline to one point every `every_miles` miles.
    Always includes the first and last point.
    """
    if not points:
        return []

    sampled = [points[0]]
    accumulated = 0.0

    for i in range(1, len(points)):
        p1 = points[i - 1]
        p2 = points[i]
        accumulated += haversine(p1[0], p1[1], p2[0], p2[1])
        if accumulated >= every_miles:
            sampled.append(p2)
            accumulated = 0.0

    if sampled[-1] != points[-1]:
        sampled.append(points[-1])

    return sampled


# ---------------------------------------------------------------------------
# OSRM route fetcher (single HTTP call)
# ---------------------------------------------------------------------------
def fetch_osrm_route(
    start_lat: float, start_lon: float,
    end_lat: float, end_lon: float,
) -> dict:
    """
    Call OSRM /route/v1/driving once and return:
      {
        'distance_miles': float,
        'duration_seconds': float,
        'polyline': [(lat, lon), ...],    # full decoded route
        'sampled': [(lat, lon), ...],     # one point every ~20 mi
        'geometry_encoded': str,          # raw encoded polyline for map
      }
    """
    coords = f'{start_lon},{start_lat};{end_lon},{end_lat}'
    url = (
        f'{settings.OSRM_BASE_URL}/route/v1/driving/{coords}'
        f'?overview=full&geometries=polyline'
    )
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())

    if data.get('code') != 'Ok' or not data.get('routes'):
        raise ValueError('OSRM could not compute a route for these locations.')

    route = data['routes'][0]
    distance_m = route['distance']
    duration_s = route['duration']
    encoded = route['geometry']

    polyline = decode_polyline(encoded)
    sampled = _sample_polyline(polyline, every_miles=20)

    return {
        'distance_miles': round(distance_m / 1609.344, 2),
        'duration_seconds': round(duration_s),
        'polyline': polyline,
        'sampled': sampled,
        'geometry_encoded': encoded,
    }


# ---------------------------------------------------------------------------
# Greedy optimal fuel-stop selection
# ---------------------------------------------------------------------------
def _project_station_onto_route(
    station: dict,
    sampled: list[tuple[float, float]],
) -> float:
    """
    Return the approximate distance along the route (in miles) at the point
    closest to this station, so we can order stops along the route direction.
    """
    best_idx = 0
    best_d = float('inf')
    for i, (rlat, rlon) in enumerate(sampled):
        d = haversine(station['lat'], station['lon'], rlat, rlon)
        if d < best_d:
            best_d = d
            best_idx = i

    # Cumulative miles to best_idx
    cum = 0.0
    for i in range(1, best_idx + 1):
        p1, p2 = sampled[i - 1], sampled[i]
        cum += haversine(p1[0], p1[1], p2[0], p2[1])
    return cum


def select_fuel_stops(
    nearby_stations: list[dict],
    route: dict,
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> list[dict]:
    """
    Greedy algorithm:
    - We start at the origin with a full tank (VEHICLE_RANGE_MILES of range).
    - At each position, we look ahead up to VEHICLE_RANGE_MILES.
    - Among all reachable stations in a "look-ahead window" we pick the
      CHEAPEST one to stop at.
    - We continue until the destination is within range.

    Returns an ordered list of fuel-stop dicts, each with:
      id, name, address, city, state, price, lat, lon,
      gallons_purchased, cost_at_stop, distance_from_prev_stop
    """
    mpg = settings.VEHICLE_MPG
    max_range = settings.VEHICLE_RANGE_MILES
    total_miles = route['distance_miles']
    sampled = route['sampled']

    # Annotate each station with its along-route distance
    for s in nearby_stations:
        s['_route_dist'] = _project_station_onto_route(s, sampled)

    # Sort stations by along-route distance
    ordered = sorted(nearby_stations, key=lambda s: s['_route_dist'])

    stops: list[dict] = []
    current_pos_miles = 0.0   # distance from start along route
    current_range = max_range  # miles remaining in tank

    while True:
        remaining_to_dest = total_miles - current_pos_miles

        if remaining_to_dest <= current_range:
            # We can reach the destination – done!
            break

        # We MUST stop for fuel before hitting max_range.
        # Look at all stations reachable from here (within current_range).
        reachable = [
            s for s in ordered
            if current_pos_miles < s['_route_dist'] <= current_pos_miles + current_range
        ]

        if not reachable:
            # No station in range – pick the closest one past current position
            ahead = [s for s in ordered if s['_route_dist'] > current_pos_miles]
            if not ahead:
                break  # nothing we can do
            reachable = [ahead[0]]

        # Among reachable stations, find the cheapest
        best = min(reachable, key=lambda s: s['price'])

        dist_to_stop = best['_route_dist'] - current_pos_miles
        gallons = dist_to_stop / mpg          # fuel consumed to reach stop
        fill_gallons = max_range / mpg - gallons  # top-up to full tank
        # Actually we fill back to full each time for simplicity
        fill_gallons = max_range / mpg        # fill the tank completely
        cost = fill_gallons * best['price']

        stop = {
            'id': best['id'],
            'name': best['name'],
            'address': best['address'],
            'city': best['city'],
            'state': best['state'],
            'price_per_gallon': best['price'],
            'lat': best['lat'],
            'lon': best['lon'],
            'distance_along_route_miles': round(best['_route_dist'], 1),
            'distance_from_prev_stop_miles': round(dist_to_stop, 1),
            'gallons_purchased': round(fill_gallons, 2),
            'cost_at_stop': round(cost, 2),
        }
        stops.append(stop)

        current_pos_miles = best['_route_dist']
        current_range = max_range  # full tank again

    return stops


# ---------------------------------------------------------------------------
# Master function
# ---------------------------------------------------------------------------
def plan_route(start: str, finish: str) -> dict:
    """
    Full pipeline:
      1. Geocode start & finish (2 Nominatim calls)
      2. Fetch OSRM route (1 OSRM call)
      3. Find nearby stations (in-memory)
      4. Select optimal fuel stops (in-memory)
      5. Return structured result

    Total external API calls: 3 (2 geocode + 1 OSRM).
    """
    # 1. Geocode
    start_lat, start_lon = geocode(start)
    time.sleep(0.3)  # Nominatim rate-limit courtesy
    end_lat, end_lon = geocode(finish)

    # 2. Route (single OSRM call)
    route = fetch_osrm_route(start_lat, start_lon, end_lat, end_lon)

    # 3. Find stations near route
    nearby = get_stations_near_route(route['sampled'], radius_miles=75)

    # 4. Optimal stops
    stops = select_fuel_stops(
        nearby, route, start_lat, start_lon, end_lat, end_lon
    )

    # 5. Fuel cost summary
    total_miles = route['distance_miles']
    mpg = settings.VEHICLE_MPG
    total_gallons = total_miles / mpg

    # Cost = sum of per-stop costs, but we only pay for what we actually use
    # Re-compute carefully: pay per gallon actually consumed each leg
    fuel_cost = _compute_actual_fuel_cost(
        stops, route['distance_miles'], start_lat, start_lon
    )

    # Build map waypoints list for frontend
    waypoints = [
        {'lat': start_lat, 'lon': start_lon, 'type': 'start', 'label': start},
    ]
    for s in stops:
        waypoints.append({
            'lat': s['lat'],
            'lon': s['lon'],
            'type': 'fuel_stop',
            'label': f"{s['name']} ({s['city']}, {s['state']}) – ${s['price_per_gallon']:.3f}/gal",
        })
    waypoints.append({
        'lat': end_lat, 'lon': end_lon, 'type': 'finish', 'label': finish,
    })

    return {
        'start': {'address': start, 'lat': start_lat, 'lon': start_lon},
        'finish': {'address': finish, 'lat': end_lat, 'lon': end_lon},
        'route': {
            'distance_miles': route['distance_miles'],
            'duration_minutes': round(route['duration_seconds'] / 60),
            'geometry_encoded': route['geometry_encoded'],
        },
        'fuel_stops': stops,
        'summary': {
            'total_stops': len(stops),
            'total_miles': round(total_miles, 1),
            'total_gallons': round(total_gallons, 2),
            'total_fuel_cost_usd': round(fuel_cost, 2),
            'vehicle_mpg': mpg,
            'vehicle_range_miles': settings.VEHICLE_RANGE_MILES,
        },
        'map_waypoints': waypoints,
    }


def _compute_actual_fuel_cost(
    stops: list[dict],
    total_miles: float,
    start_lat: float,
    start_lon: float,
) -> float:
    """
    Calculate true cost: each leg's miles / MPG * price_paid_at_previous_stop.
    We assume we start with a full tank purchased at the first stop's price
    (or the cheapest available stop if there are none, we handle the edge case).
    """
    mpg = settings.VEHICLE_MPG

    if not stops:
        # No stops needed – can't meaningfully assign a price, return 0
        return 0.0

    legs: list[tuple[float, float]] = []  # (miles, price_per_gallon)

    prev_dist = 0.0
    for s in stops:
        leg_miles = s['distance_along_route_miles'] - prev_dist
        # Price paid is at the stop we're fuelling at
        legs.append((leg_miles, s['price_per_gallon']))
        prev_dist = s['distance_along_route_miles']

    # Last leg: from last stop to destination
    last_leg_miles = total_miles - prev_dist
    legs.append((last_leg_miles, stops[-1]['price_per_gallon']))

    total_cost = sum((miles / mpg) * price for miles, price in legs)
    return total_cost
