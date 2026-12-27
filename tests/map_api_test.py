"""Campus map API checks without modifying the database."""
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server


def zone_row(**kw):
    base = dict(zone_id=1, zone_code="A", zone_name="A区·东门地面停车场", location_desc="东门", floor_level=0,
                lng=None, lat=None, total_cnt=15, free_cnt=9, reserved_cnt=2, occupied_cnt=4, maintenance_cnt=0,
                free_rate=60.0, min_rate=Decimal("5.00"), max_rate=Decimal("5.00"))
    base.update(kw)
    return base


class MapApiTests(unittest.TestCase):
    def setUp(self):
        self.auth = patch.object(server, "current_user", return_value={"user_id": 1, "role": "admin"})
        self.auth.start()
        self.db_patch = patch.object(server, "DB")
        self.db = self.db_patch.start().return_value.__enter__.return_value
        self.db.call.return_value = ({"code": 0, "msg": "OK"}, None)
        self.client = server.app.test_client()

    def tearDown(self):
        self.auth.stop()
        self.db_patch.stop()

    def test_map_zones_projects_coordinates_to_pixels(self):
        self.db.query.return_value = [
            zone_row(lng=Decimal("114.3458750"), lat=Decimal("30.5132910")),
            zone_row(zone_id=2, zone_code="E", zone_name="E区·新增", lng=None, lat=None, total_cnt=0, free_cnt=0, free_rate=0, min_rate=None, max_rate=None),
            zone_row(zone_id=3, zone_code="Z", zone_name="Z区·校外", lng=Decimal("114.5000000"), lat=Decimal("30.5132910")),
        ]
        response = self.client.get("/api/map/zones")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()["data"]
        self.assertEqual(data["map"]["file"], "/assets/jianhu-campus.svg")
        self.assertEqual((data["map"]["width"], data["map"]["height"]), (1200, 900))
        a, e, z = data["zones"]
        self.assertEqual((a["x"], a["y"]), (900.0, 544.9))
        self.assertTrue(a["in_range"])
        self.assertEqual(a["min_rate"], 5.0)  # Decimal 经 to_jsonable 转 float
        self.assertIsNone(e["x"])
        self.assertIsNone(e["y"])
        self.assertFalse(e["in_range"])
        self.assertFalse(z["in_range"])  # 坐标超出底图四至时标记为范围外

    def test_map_zones_requires_login(self):
        self.auth.stop()
        with patch.object(server, "current_user", return_value=None):
            self.assertEqual(self.client.get("/api/map/zones").status_code, 401)
        self.auth.start()

    def test_set_coords_calls_procedure_and_clears(self):
        response = self.client.put("/api/admin/zones/1/coords", json={"lng": 114.345875, "lat": 30.513291})
        self.assertEqual(response.status_code, 200)
        args = self.db.call.call_args.args
        self.assertEqual(args[0], "sp_set_zone_coords")
        self.assertEqual(args[1], (1, 114.345875, 30.513291))
        self.assertEqual(args[2], ["code", "msg"])
        self.assertEqual(response.get_json()["data"]["x"], 900.0)

        response = self.client.put("/api/admin/zones/1/coords", json={"lng": None, "lat": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.db.call.call_args.args[1], (1, None, None))

    def test_set_coords_validates_input(self):
        bad_payloads = [
            {"lng": 181, "lat": 30.5},
            {"lng": 114.3, "lat": -91},
            {"lng": "abc", "lat": 30.5},
            {"lng": True, "lat": 30.5},
            {"lng": 114.3},
            {"lat": 30.5},
            {"lng": "", "lat": 30.5},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.client.put("/api/admin/zones/1/coords", json=payload).status_code, 400)
        self.db.call.assert_not_called()

    def test_set_coords_reports_procedure_failure(self):
        self.db.call.return_value = ({"code": 1, "msg": "区域不存在"}, None)
        response = self.client.put("/api/admin/zones/99/coords", json={"lng": 114.3, "lat": 30.5})
        self.assertEqual(response.status_code, 400)
        self.assertIn("区域不存在", response.get_json()["message"])

    def test_set_coords_is_admin_only(self):
        self.auth.stop()
        with patch.object(server, "current_user", return_value={"user_id": 2, "role": "owner"}):
            response = self.client.put("/api/admin/zones/1/coords", json={"lng": 114.3, "lat": 30.5})
            self.assertEqual(response.status_code, 403)
        self.auth.start()

    def test_portal_routes_registered(self):
        rules = {r.rule for r in server.app.url_map.iter_rules()}
        for path in ("/api/map/zones", "/admin/api/map/zones", "/owner/api/map/zones",
                     "/api/admin/zones/<int:zone_id>/coords", "/admin/api/admin/zones/<int:zone_id>/coords",
                     "/owner/api/admin/zones/<int:zone_id>/coords"):
            self.assertIn(path, rules)


if __name__ == "__main__":
    unittest.main()