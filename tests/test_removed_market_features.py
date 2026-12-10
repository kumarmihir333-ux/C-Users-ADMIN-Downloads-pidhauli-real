import os
import unittest
from unittest.mock import patch

from app import app


class RemovedMarketFeatureTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_market_and_personal_market_endpoints_are_removed(self):
        for path, method in (
            ('/api/crops', 'get'),
            ('/api/demand', 'get'),
            ('/api/inquiries', 'post'),
            ('/api/watchlist', 'get'),
            ('/api/insights', 'get'),
            ('/api/me', 'get'),
            ('/api/login', 'post'),
            ('/api/logout', 'post'),
            ('/api/register', 'post'),
            ('/api/fields', 'get'),
            ('/api/fields/1/analyses', 'get'),
            ('/api/admin/login', 'post'),
            ('/api/admin/dashboard', 'get'),
        ):
            with self.subTest(path=path):
                response = getattr(self.client, method)(path)
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get('/admin').status_code, 404)
        self.assertEqual(self.client.get('/admin/reset-password').status_code, 404)

    def test_requested_endpoints_remain_available(self):
        endpoints = {rule.rule for rule in app.url_map.iter_rules()}
        self.assertIn('/api/chat', endpoints)
        self.assertIn('/api/markets', endpoints)
        self.assertIn('/api/satellite/seasonal', endpoints)
        self.assertIn('/api/satellite/export.xlsx', endpoints)

    def test_weather_without_a_configured_provider_is_not_fabricated(self):
        with patch.dict(os.environ, {'OPENWEATHER_API_KEY': ''}):
            response = self.client.get('/api/weather')

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json(),
            {'error': 'Weather data is not configured or is temporarily unavailable.'},
        )


if __name__ == '__main__':
    unittest.main()
