"""Smart recommendation API checks without modifying the database."""
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server

OWNER = {"user_id": 2, "role": "owner", "credit_score": 95}


def zone(zone_id, code, name, floor=0, total=10, free=10, free_rate=None):
    if free_rate is None:
        free_rate = round(free / total * 100, 1) if total else 0.0
    return dict(zone_id=zone_id, zone_code=code, zone_name=name, location_desc=f"{code}区位置",
                floor_level=floor, total_cnt=total, free_cnt=free, free_rate=free_rate)


def space(space_id, no, space_type, rate, zone_id, status="free"):
    return dict(space_id=space_id, space_no=no, space_type=space_type,
                hourly_rate=Decimal(str(rate)), zone_id=zone_id, status=status)


def vehicle(vid, vtype, plate="鄂AD12345", brand="测试车型"):
    return dict(vehicle_id=vid, user_id=OWNER["user_id"], plate_no=plate, vehicle_type=vtype, brand=brand)


class RecommendationFixture:
    def __init__(self):
        self.vehicles = [vehicle(1, "normal", "鄂A12345", "比亚迪汉")]
        self.zones = [
            zone(1, "A", "A区·东门地面停车场", total=10, free=10),
            zone(2, "B", "B区·新能源充电专区", total=10, free=8),
        ]
        self.spaces = [
            space(1, "A01", "normal", 5.0, 1),
            space(2, "A02", "accessible", 5.0, 1),
            space(3, "B01", "new_energy", 4.0, 2),
            space(4, "B02", "new_energy", 4.0, 2),
        ]
        self.history = []
        self.pending = []
        self.active = []


class RecommendationApiTests(unittest.TestCase):
    def setUp(self):
        self.auth = patch.object(server, "current_user", return_value=dict(OWNER))
        self.auth.start()
        self.db_patch = patch.object(server, "DB")
        self.db = self.db_patch.start().return_value.__enter__.return_value
        self.fx = RecommendationFixture()
        self.db.query.side_effect = self._query
        self.client = server.app.test_client()

    def tearDown(self):
        self.auth.stop()
        self.db_patch.stop()

    def _query(self, sql, args=None):
        if "FROM vehicle WHERE user_id" in sql:
            return [dict(v) for v in self.fx.vehicles]
        if "FROM parking_zone z LEFT JOIN v_space_summary" in sql:
            return [dict(z) for z in self.fx.zones]
        if "FROM parking_space s JOIN parking_zone z" in sql:
            return [dict(s) for s in self.fx.spaces]
        if "GROUP BY zone_id" in sql and "DATE_SUB" in sql:
            return [dict(r) for r in self.fx.history]
        if "v_active_parking" in sql:
            return [dict(r) for r in self.fx.active]
        if "r.status = 'pending'" in sql and "r.expire_time > NOW()" in sql:
            return [dict(r) for r in self.fx.pending]
        raise AssertionError("unexpected SQL: " + sql[:120])

    def _get(self, qs=""):
        response = self.client.get("/api/recommendations" + qs)
        return response.status_code, response.get_json()

    def test_ev_prefers_charging_zone_and_new_energy_space(self):
        self.fx.vehicles = [vehicle(2, "new_energy", "鄂AD66666", "小鹏 P7")]
        status, body = self._get()
        self.assertEqual(status, 200)
        d = body["data"]
        rec = d["recommendation"]
        self.assertEqual(rec["zone_code"], "B")
        self.assertEqual(rec["space_no"], "B01")
        self.assertEqual(rec["space_type"], "new_energy")
        self.assertEqual(rec["vehicle_type"], "new_energy")
        self.assertEqual(rec["plate_no"], "鄂A****6")  # 脱敏
        # 车型匹配 40 + 历史 0 + 余位 (60%*80 + 40%*100)*0.25 = 22 + 价格 15
        self.assertEqual(rec["breakdown"], {"fit": 40.0, "history": 0.0, "availability": 22.0, "price": 15.0})
        self.assertEqual(rec["score"], 77.0)
        self.assertEqual(rec["hold_minutes"], 30)  # 与固定 30 分钟入场时限一致
        keys = [r["key"] for r in rec["reasons"]]
        self.assertEqual(keys, ["fit", "availability", "price"])
        self.assertIn("充电", rec["reasons"][0]["detail"])
        self.assertEqual(d["alternatives"][0]["space_type"], "normal")  # 备选为 A 区普通空位
        self.assertTrue(d["can_reserve"])

    def test_fuel_vehicle_never_receives_new_energy_space(self):
        self.fx.zones = [zone(2, "B", "B区·新能源充电专区", total=10, free=8)]
        self.fx.spaces = [space(3, "B01", "new_energy", 4.0, 2), space(4, "B02", "new_energy", 4.0, 2)]
        status, body = self._get()
        self.assertEqual(status, 200)
        d = body["data"]
        self.assertIsNone(d["recommendation"])
        self.assertEqual(d["alternatives"], [])
        self.assertFalse(d["can_reserve"])
        self.assertEqual(d["block_reason"], "no_space")
        self.assertIn("新能源", d["no_space_reason"])

    def test_history_preference_shifts_recommendation_and_is_explained(self):
        self.fx.zones = [
            zone(1, "A", "A区·东门地面停车场", total=10, free=10),
            zone(3, "C", "C区·地下车库", floor=-1, total=10, free=10),
        ]
        self.fx.spaces = [space(1, "A01", "normal", 5.0, 1), space(5, "C01", "normal", 5.0, 3)]
        self.fx.history = [{"zone_id": 1, "cnt": 3}, {"zone_id": 3, "cnt": 1}]
        status, body = self._get()
        d = body["data"]
        rec = d["recommendation"]
        self.assertEqual(rec["zone_code"], "A")
        self.assertEqual(rec["breakdown"]["history"], 15.0)  # 20 * 3/4
        hist = next(r for r in rec["reasons"] if r["key"] == "history")
        self.assertIn("4 次", hist["detail"])
        self.assertIn("3 次在 A 区", hist["detail"])
        alt = d["alternatives"][0]
        self.assertEqual(alt["zone_code"], "C")
        self.assertEqual(alt["breakdown"]["history"], 5.0)
        self.assertEqual(d["profile"]["history"]["top_zone_id"], 1)
        self.assertEqual(d["profile"]["history"]["total"], 4)

    def test_price_breaks_tie_when_other_factors_equal(self):
        self.fx.zones = [
            zone(1, "A", "A区·东门地面停车场", total=10, free=10),
            zone(3, "C", "C区·地下车库", floor=-1, total=10, free=10),
        ]
        self.fx.spaces = [space(1, "A01", "normal", 5.0, 1), space(5, "C01", "normal", 4.5, 3)]
        status, body = self._get()
        d = body["data"]
        self.assertEqual(d["recommendation"]["zone_code"], "C")
        self.assertAlmostEqual(d["recommendation"]["breakdown"]["price"], 15.0)
        alt = d["alternatives"][0]
        self.assertEqual(alt["zone_code"], "A")
        self.assertAlmostEqual(alt["breakdown"]["price"], 13.5)  # 15 * 4.5 / 5.0

    def test_accessible_and_vip_are_only_fallbacks(self):
        self.fx.zones = [zone(3, "C", "C区·地下车库", floor=-1, total=10, free=10)]
        self.fx.spaces = [
            space(5, "C01", "accessible", 4.5, 3),
            space(6, "C02", "vip", 8.0, 3),
            space(7, "C03", "normal", 4.5, 3),
        ]
        _, body = self._get()
        self.assertEqual(body["data"]["recommendation"]["space_no"], "C03")
        # 普通车位全被占用时，先兜底 VIP，其次无障碍
        self.fx.spaces[2]["status"] = "occupied"
        _, body = self._get()
        rec = body["data"]["recommendation"]
        self.assertEqual(rec["space_no"], "C02")
        self.assertEqual(rec["breakdown"]["fit"], 6.0)
        self.assertEqual(rec["reasons"][0]["title"], "仅剩 VIP 车位")

    def test_pending_reservation_blocks_new_booking(self):
        self.fx.pending = [{
            "res_id": 12, "space_id": 1, "vehicle_id": 1, "plate_no": "鄂A12345",
            "start_time": "2026-12-27 10:00:00", "expire_time": "2026-12-27 11:00:00",
            "space_no": "A01", "space_type": "normal", "floor_level": 0,
            "zone_id": 1, "zone_code": "A", "zone_name": "A区·东门地面停车场",
            "brand": "比亚迪汉", "vehicle_type": "normal", "remain_seconds": 1200,
        }]
        status, body = self._get()
        d = body["data"]
        self.assertEqual(status, 200)
        self.assertEqual(d["block_reason"], "pending")
        self.assertFalse(d["can_reserve"])
        self.assertEqual(d["pending"]["plate_no"], "鄂A****5")
        self.assertEqual(d["pending"]["remain_seconds"], 1200)
        self.assertIsNotNone(d["recommendation"])  # 仍返回推荐内容，由前端锁定展示

    def test_active_parking_blocks_new_booking(self):
        self.fx.active = [{
            "record_id": 6, "plate_no": "鄂A12345", "entry_time": "2026-12-27 09:00:00",
            "res_id": None, "space_id": 1, "space_no": "A01", "space_type": "normal",
            "hourly_rate": Decimal("5.00"), "zone_name": "A区·东门地面停车场",
            "parked_minutes": 60, "estimated_fee": Decimal("5.00"),
        }]
        _, body = self._get()
        d = body["data"]
        self.assertEqual(d["block_reason"], "parking")
        self.assertFalse(d["can_reserve"])
        self.assertEqual(d["active"][0]["plate_no"], "鄂A****5")
        self.assertEqual(d["active"][0]["space_no"], "A01")

    def test_no_vehicle_returns_preview_without_booking(self):
        self.fx.vehicles = []
        status, body = self._get()
        d = body["data"]
        self.assertEqual(status, 200)
        self.assertTrue(d["profile"]["needs_vehicle"])
        self.assertEqual(d["profile"]["vehicles"], [])
        self.assertEqual(d["block_reason"], "no_vehicle")
        self.assertFalse(d["can_reserve"])
        rec = d["recommendation"]
        self.assertEqual(rec["zone_code"], "A")
        self.assertIsNone(rec["vehicle_id"])
        self.assertIsNone(rec["plate_no"])
        self.assertIn("未绑定车辆", rec["reasons"][0]["detail"])

    def test_vehicle_id_filters_and_rejects_other_users_vehicle(self):
        self.fx.vehicles = [vehicle(1, "normal", "鄂A12345"), vehicle(2, "new_energy", "鄂AD12345")]
        _, body = self._get("?vehicle_id=2")
        d = body["data"]
        self.assertEqual(d["recommendation"]["zone_code"], "B")
        self.assertEqual(d["profile"]["selected_vehicle_id"], 2)
        self.assertEqual(d["recommendation"]["vehicle_type"], "new_energy")

        status, body = self._get("?vehicle_id=999")
        self.assertEqual(status, 403)
        self.assertFalse(body["ok"])
        self.assertIn("本人名下", body["message"])

        for bad in ("abc", "0", "-1", "1.5"):
            with self.subTest(bad=bad):
                status, body = self._get("?vehicle_id=" + bad)
                self.assertEqual(status, 400)
                self.assertFalse(body["ok"])

    def test_masks_vehicle_plate_in_profile_and_requires_login(self):
        status, body = self._get()
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["profile"]["vehicles"][0]["plate_no"], "鄂A****5")
        self.assertEqual(body["data"]["weights"], {"fit": 40, "history": 20, "availability": 25, "price": 15})
        self.auth.stop()
        with patch.object(server, "current_user", return_value=None):
            self.assertEqual(self.client.get("/api/recommendations").status_code, 401)
        self.auth.start()

    def test_portal_routes_registered(self):
        rules = {r.rule for r in server.app.url_map.iter_rules()}
        for path in ("/api/recommendations", "/admin/api/recommendations", "/owner/api/recommendations"):
            self.assertIn(path, rules)


if __name__ == "__main__":
    unittest.main()