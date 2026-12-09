import unittest
from unittest.mock import patch

from app import app
from arbitrage_os import config


class DashboardAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_dashboard_and_read_apis_require_login(self):
        with patch.object(config, "ARBITRAGE_DASHBOARD_PASSWORD", "long-private-test-password"):
            page = self.client.get("/dashboard")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b'name="password"', page.data)
            self.assertEqual(self.client.get("/signals").status_code, 401)
            self.assertEqual(self.client.get("/arbitrage/scan").status_code, 401)
            self.assertEqual(self.client.get("/calibration-stats").status_code, 401)

    def test_login_unlocks_dashboard_and_logout_locks_it_again(self):
        password = "long-private-test-password"
        with patch.object(config, "ARBITRAGE_DASHBOARD_PASSWORD", password):
            rejected = self.client.post("/dashboard/login", data={"password": "wrong"})
            self.assertEqual(rejected.status_code, 401)

            accepted = self.client.post("/dashboard/login", data={"password": password})
            self.assertEqual(accepted.status_code, 302)
            self.assertEqual(self.client.get("/dashboard").status_code, 200)
            self.assertEqual(self.client.get("/signals").status_code, 200)

            logged_out = self.client.post("/dashboard/logout")
            self.assertEqual(logged_out.status_code, 302)
            self.assertEqual(self.client.get("/signals").status_code, 401)

    def test_dashboard_login_fails_closed_when_password_is_unconfigured(self):
        with patch.object(config, "ARBITRAGE_DASHBOARD_PASSWORD", ""):
            response = self.client.post("/dashboard/login", data={"password": "anything"})
            self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
