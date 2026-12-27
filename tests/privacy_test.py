"""Run with: python -m unittest discover -s tests -p privacy_test.py"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server


class PrivacyAccessTests(unittest.TestCase):
    endpoints = (
        ("/api/reservations/42/plate", "res_id"),
        ("/api/parking/42/plate", "record_id"),
    )

    def request_plate(self, url, key, user, exists=True):
        with patch.object(server, "current_user", return_value=user), patch.object(server, "DB") as db:
            db.return_value.__enter__.return_value.query_one.return_value = (
                {key: 42, "user_id": 2, "plate_no": "鄂A12345"} if exists else None
            )
            return server.app.test_client().get(url)

    def test_access_matrix(self):
        for url, key in self.endpoints:
            for user, status in (
                (None, 401),
                ({"user_id": 2, "role": "owner"}, 200),
                ({"user_id": 3, "role": "owner"}, 403),
                ({"user_id": 1, "role": "admin"}, 200),
            ):
                with self.subTest(url=url, user=user):
                    response = self.request_plate(url, key, user)
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                    if status == 200:
                        self.assertEqual(response.json["data"], {key: 42, "plate_no": "鄂A12345"})
                    else:
                        self.assertNotIn("plate_no", response.json)

    def test_missing_records(self):
        for url, key in self.endpoints:
            with self.subTest(url=url):
                response = self.request_plate(url, key, {"user_id": 2, "role": "owner"}, exists=False)
                self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
