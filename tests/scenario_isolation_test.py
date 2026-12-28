"""操作场景隔离策略、事务生命周期和概览接入检查。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server
import db


class ScenarioIsolationTests(unittest.TestCase):
    def test_business_is_rc_for_both_roles(self):
        for role in ("owner", "admin"):
            with self.subTest(role=role), server.app.test_request_context("/api/zones"), \
                    patch.object(db.pymysql, "connect") as connect:
                server.g.user = {"role": role}
                with db.DB():
                    pass
                self.assertEqual(connect.call_args.kwargs["init_command"],
                                 "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
                connect.return_value.commit.assert_not_called()
                connect.return_value.cursor.assert_not_called()
                connect.return_value.close.assert_called_once()

    def test_snapshot_uses_rr_and_commits(self):
        with patch.object(db.pymysql, "connect") as connect:
            with db.DB(scenario="consistent_read"):
                pass
            self.assertEqual(connect.call_args.kwargs["init_command"],
                             "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            connect.return_value.cursor.return_value.__enter__.return_value.execute.assert_called_once_with(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            connect.return_value.commit.assert_called_once()
            connect.return_value.close.assert_called_once()

    def test_snapshot_failure_rolls_back(self):
        with patch.object(db.pymysql, "connect") as connect:
            with self.assertRaises(RuntimeError):
                with db.DB(scenario="consistent_read"):
                    raise RuntimeError("query failed")
            connect.return_value.rollback.assert_called_once()
            connect.return_value.commit.assert_not_called()
            connect.return_value.close.assert_called_once()

    def test_begin_failure_closes_connection(self):
        with patch.object(db.pymysql, "connect") as connect:
            connect.return_value.cursor.return_value.__enter__.return_value.execute.side_effect = RuntimeError()
            with self.assertRaises(RuntimeError):
                with db.DB(scenario="consistent_read"):
                    pass
            connect.return_value.close.assert_called_once()

    def test_unknown_scenario_is_rejected(self):
        with self.assertRaises(ValueError):
            db.get_conn(scenario="invalid")

    def test_overview_uses_one_snapshot_including_revealed_phone(self):
        with patch.object(server, "current_user", return_value={"role": "admin"}), \
                patch.object(server, "DB") as database:
            connection = database.return_value.__enter__.return_value
            connection.query.side_effect = [[], [{"user_id": 1, "phone": "masked"}],
                                            [{"user_id": 1, "phone": "13800000000"}]]
            connection.query_one.side_effect = [{}, {}, {}, {"c": 0}]
            response = server.app.test_client().get("/api/admin/overview?reveal=1")
            self.assertEqual(response.status_code, 200)
            database.assert_called_once_with(scenario="consistent_read")
            self.assertEqual(response.get_json()["data"]["active_parking"][0]["phone"], "13800000000")


if __name__ == "__main__":
    unittest.main()
