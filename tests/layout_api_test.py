"""Floor input and compatibility checks without modifying the database."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server


class LayoutApiTests(unittest.TestCase):
    def setUp(self):
        self.auth = patch.object(server, "current_user", return_value={"user_id": 1, "role": "admin"})
        self.auth.start()
        self.db_patch = patch.object(server, "DB")
        self.db = self.db_patch.start().return_value.__enter__.return_value
        self.db.call.return_value = ({"space_id": 9, "new_version": 2, "code": 0, "msg": "OK"}, None)
        self.db.query_one.return_value = {"floor_level": -2}
        self.client = server.app.test_client()
        self.payload = {"zone_id": 1, "space_no": "T01", "space_type": "normal", "hourly_rate": 5, "version": 1}

    def tearDown(self):
        self.auth.stop()
        self.db_patch.stop()

    def test_explicit_floor_and_default(self):
        for floor in (-20, -2, 0, 3, 100):
            with self.subTest(floor=floor):
                response = self.client.post('/api/admin/spaces', json={**self.payload, "floor_level": floor})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.db.call.call_args.args[1][-1], floor)
        self.client.post('/api/admin/spaces', json=self.payload)
        self.assertEqual(self.db.call.call_args.args[1][-1], 0)

    def test_invalid_floors(self):
        for value in (True, None, 1.5, "B1", -21, 101):
            with self.subTest(value=value):
                self.assertEqual(self.client.post('/api/admin/spaces', json={**self.payload, "floor_level": value}).status_code, 400)
                self.assertEqual(self.client.put('/api/admin/spaces/9', json={**self.payload, "floor_level": value}).status_code, 400)
        self.db.call.assert_not_called()

    def test_legacy_update_retains_floor(self):
        self.assertEqual(self.client.put('/api/admin/spaces/9', json=self.payload).status_code, 200)
        self.assertEqual(self.db.call.call_args.args[1][-1], -2)

    def test_floor_query_validates_and_binds(self):
        self.assertEqual(self.client.get('/api/spaces?floor_level=B1').status_code, 400)
        self.db.query.return_value = []
        self.assertEqual(self.client.get('/api/spaces?floor_level=0').status_code, 200)
        sql, args = self.db.query.call_args.args
        self.assertIn('v.floor_level = %s', sql)
        self.assertEqual(args, [0])


if __name__ == '__main__':
    unittest.main()
