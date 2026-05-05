"""
Tests for the Fuel Route Optimizer API.
"""

import json
from unittest.mock import patch, MagicMock
from django.test import TestCase, RequestFactory
from rest_framework.test import APIClient
from rest_framework import status

from .fuel_data import haversine, _resolve_coords, _load_stations
from .routing import decode_polyline, _sample_polyline, _compute_actual_fuel_cost


# ---------------------------------------------------------------------------
# Unit tests: fuel_data helpers
# ---------------------------------------------------------------------------
class HaversineTests(TestCase):
    def test_same_point_is_zero(self):
        self.assertAlmostEqual(haversine(40.0, -74.0, 40.0, -74.0), 0.0, places=5)

    def test_ny_to_la_approx(self):
        # New York to Los Angeles ~2445 miles
        d = haversine(40.7128, -74.0060, 34.0522, -118.2437)
        self.assertGreater(d, 2300)
        self.assertLess(d, 2600)

    def test_short_distance(self):
        # About 1 mile
        d = haversine(40.0, -74.0, 40.0145, -74.0)
        self.assertGreater(d, 0.9)
        self.assertLess(d, 1.2)


class ResolveCordsTests(TestCase):
    def test_known_city(self):
        lat, lon = _resolve_coords('Chicago', 'IL')
        self.assertAlmostEqual(lat, 41.8781, places=1)

    def test_unknown_city_falls_back_to_state(self):
        lat, lon = _resolve_coords('NowhereVille', 'TX')
        # Should return Texas centroid ~(31.05, -97.56)
        self.assertGreater(lat, 25)
        self.assertLess(lat, 40)

    def test_unknown_state_falls_back_to_us_centroid(self):
        lat, lon = _resolve_coords('Nowhere', 'XX')
        self.assertAlmostEqual(lat, 39.8283, places=1)


# ---------------------------------------------------------------------------
# Unit tests: routing helpers
# ---------------------------------------------------------------------------
class DecodePolylineTests(TestCase):
    def test_single_segment(self):
        # Known encoded string for a simple path
        encoded = '_p~iF~ps|U_ulLnnqC_mqNvxq`@'
        points = decode_polyline(encoded)
        self.assertGreater(len(points), 1)
        # All should be (lat, lon) tuples
        for p in points:
            self.assertEqual(len(p), 2)

    def test_roundtrip_values(self):
        # Encoded: one point at (38.5, -120.2), (40.7, -120.95), (43.252, -126.453)
        encoded = '_p~iF~ps|U_ulLnnqC_mqNvxq`@'
        points = decode_polyline(encoded)
        self.assertAlmostEqual(points[0][0], 38.5, places=1)
        self.assertAlmostEqual(points[0][1], -120.2, places=1)


class SamplePolylineTests(TestCase):
    def test_empty_returns_empty(self):
        self.assertEqual(_sample_polyline([]), [])

    def test_single_point(self):
        result = _sample_polyline([(40.0, -74.0)])
        self.assertEqual(result, [(40.0, -74.0)])

    def test_always_includes_endpoints(self):
        # Dense route from NY to LA sampled at 500 miles
        points = [(40.7128, -74.0060), (39.0, -100.0), (34.0522, -118.2437)]
        result = _sample_polyline(points, every_miles=500)
        self.assertEqual(result[0], points[0])
        self.assertEqual(result[-1], points[-1])


class ComputeFuelCostTests(TestCase):
    def test_no_stops(self):
        cost = _compute_actual_fuel_cost([], 400.0, 40.0, -74.0)
        self.assertEqual(cost, 0.0)

    def test_single_stop(self):
        stops = [{
            'distance_along_route_miles': 300.0,
            'price_per_gallon': 3.0,
        }]
        # Leg 1: 300 miles at $3.0/gal, 10 MPG → 30 gal → $90
        # Leg 2: 100 miles at $3.0/gal (last stop price), 10 MPG → 10 gal → $30
        cost = _compute_actual_fuel_cost(stops, 400.0, 40.0, -74.0)
        self.assertAlmostEqual(cost, 120.0, places=2)


# ---------------------------------------------------------------------------
# API integration tests (mocked external calls)
# ---------------------------------------------------------------------------
class RouteAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_endpoint(self):
        response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data['status'], 'ok')
        self.assertIn('fuel_stations_loaded', data)
        self.assertGreater(data['fuel_stations_loaded'], 0)

    def test_route_missing_fields(self):
        response = self.client.post('/api/route/', {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_route_same_start_finish(self):
        response = self.client.post('/api/route/', {
            'start': 'Chicago, IL',
            'finish': 'Chicago, IL',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_route_empty_start(self):
        response = self.client.post('/api/route/', {
            'start': '',
            'finish': 'Dallas, TX',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch('api.routing.geocode')
    @patch('api.routing.fetch_osrm_route')
    def test_route_success(self, mock_osrm, mock_geocode):
        # Mock geocoding
        mock_geocode.side_effect = [
            (41.8781, -87.6298),   # Chicago
            (32.7767, -96.7970),   # Dallas
        ]
        # Mock OSRM response
        mock_osrm.return_value = {
            'distance_miles': 921.4,
            'duration_seconds': 49860,
            'polyline': [
                (41.8781, -87.6298),
                (39.0, -93.0),
                (35.5, -97.0),
                (32.7767, -96.7970),
            ],
            'sampled': [
                (41.8781, -87.6298),
                (39.0, -93.0),
                (35.5, -97.0),
                (32.7767, -96.7970),
            ],
            'geometry_encoded': '_p~iF~ps|U_ulLnnqC_mqNvxq`@',
        }

        response = self.client.post('/api/route/', {
            'start': 'Chicago, IL',
            'finish': 'Dallas, TX',
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()

        # Check top-level structure
        self.assertIn('start', data)
        self.assertIn('finish', data)
        self.assertIn('route', data)
        self.assertIn('fuel_stops', data)
        self.assertIn('summary', data)
        self.assertIn('map_waypoints', data)

        # Verify route fields
        self.assertEqual(data['route']['distance_miles'], 921.4)
        self.assertIn('geometry_encoded', data['route'])

        # Summary checks
        summary = data['summary']
        self.assertEqual(summary['vehicle_mpg'], 10)
        self.assertEqual(summary['vehicle_range_miles'], 500)
        self.assertGreaterEqual(summary['total_stops'], 1)
        self.assertGreater(summary['total_fuel_cost_usd'], 0)

        # Map waypoints: first is start, last is finish
        self.assertEqual(data['map_waypoints'][0]['type'], 'start')
        self.assertEqual(data['map_waypoints'][-1]['type'], 'finish')

    @patch('api.routing.geocode')
    def test_route_geocode_failure(self, mock_geocode):
        mock_geocode.side_effect = ValueError("Could not geocode address: 'XYZ'")
        response = self.client.post('/api/route/', {
            'start': 'XYZ',
            'finish': 'Dallas, TX',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)
        self.assertIn('error', response.json())


class StationsAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_stations_returns_list(self):
        response = self.client.get('/api/stations/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn('count', data)
        self.assertIn('stations', data)
        self.assertGreater(data['count'], 0)

    def test_stations_have_required_fields(self):
        response = self.client.get('/api/stations/')
        first = response.json()['stations'][0]
        for field in ('id', 'name', 'city', 'state', 'price', 'lat', 'lon'):
            self.assertIn(field, first, f'Missing field: {field}')
