import unittest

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

    def test_only_map_satellite_and_gemini_endpoints_remain_available(self):
        endpoints = {rule.rule for rule in app.url_map.iter_rules()}
        self.assertIn('/api/chat', endpoints)
        self.assertIn('/api/satellite/seasonal', endpoints)
        self.assertIn('/api/satellite/export.xlsx', endpoints)
        for path in ('/api/markets', '/api/weather', '/dashboard', '/signals', '/arbitrage/scan'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_map_page_keeps_satellite_analysis_and_gemini_but_removes_saving_controls(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('Microsoft Planetary Computer', page)
        self.assertIn('Gemini assistant', page)
        self.assertNotIn('Save land label', page)
        self.assertNotIn('Add mapped field to sample', page)


if __name__ == '__main__':
    unittest.main()
