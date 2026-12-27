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

    def test_space_floor_is_always_inherited_from_zone(self):
        for submitted in ({}, {'floor_level': 3}, {'floor_level': 'B1'}):
            with self.subTest(submitted=submitted):
                response = self.client.post('/api/admin/spaces', json={**self.payload, **submitted})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.db.call.call_args.args[1][-1], -2)
                response = self.client.put('/api/admin/spaces/9', json={**self.payload, **submitted})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.db.call.call_args.args[1][-1], -2)

    def test_missing_zone_rejects_space_write(self):
        self.db.query_one.return_value = None
        self.assertEqual(self.client.post('/api/admin/spaces', json=self.payload).status_code, 404)
        self.assertEqual(self.client.put('/api/admin/spaces/9', json=self.payload).status_code, 404)
        self.db.call.assert_not_called()

    def test_zone_floor_creation_and_legacy_edit(self):
        self.db.call.return_value = ({'zone_id': 7, 'code': 0, 'msg': 'OK'}, None)
        response = self.client.post('/api/admin/zones', json={'zone_name':'Test','floor_level':-2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.db.call.call_args.args[1][-1], -2)
        response = self.client.put('/api/admin/zones/7', json={'zone_name':'Test'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.db.call.call_args.args[1][-1], -2)
        self.assertEqual(self.client.post('/api/admin/zones', json={'zone_name':'Test','floor_level':101}).status_code, 400)

    def test_floor_query_validates_and_binds(self):
        self.assertEqual(self.client.get('/api/spaces?floor_level=B1').status_code, 400)
        self.db.query.return_value = []
        self.assertEqual(self.client.get('/api/spaces?floor_level=0').status_code, 200)
        sql, args = self.db.query.call_args.args
        self.assertIn('v.floor_level = %s', sql)
        self.assertEqual(args, [0])


if __name__ == '__main__':
    unittest.main()
