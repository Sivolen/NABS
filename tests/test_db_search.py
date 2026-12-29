import os
import unittest
from unittest.mock import patch, MagicMock
from app.modules.dbutils.db_search import search_in_db
from types import SimpleNamespace

os.environ["FLASK_ENV"] = "testing"


class TestDBSearch(unittest.TestCase):
    @patch("app.modules.dbutils.db_search.db")
    def test_database_failure_is_distinct_from_empty_results(self, mock_db):
        mock_db.session.execute.side_effect = RuntimeError("unavailable")
        self.assertIsNone(search_in_db("test", 1))

    def test_literal_search_respects_groups_and_centers_the_match(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with Session(engine) as session, patch(
            "app.modules.dbutils.db_search.db", SimpleNamespace(session=session)
        ):
            conn = session.connection()
            sql = conn.connection
            sql.create_function("greatest", 2, max)
            sql.create_function("char_length", 1, len)
            sql.create_function("strpos", 2, lambda text, needle: text.find(needle) + 1)
            sql.create_function(
                "substring", 3, lambda text, i, n: text[i - 1 : i - 1 + n]
            )
            conn.exec_driver_sql(
                "create table configs(id, device_ip, device_id, timestamp, device_config)"
            )
            conn.exec_driver_sql("create table devices(id, device_hostname)")
            conn.exec_driver_sql(
                "create table associating_device(device_id, user_group_id)"
            )
            conn.exec_driver_sql(
                "create table group_permission(user_group_id, user_id)"
            )
            conn.exec_driver_sql(
                "insert into associating_device values(1, 10), (2, 20)"
            )
            conn.exec_driver_sql("insert into group_permission values(10, 1)")
            conn.exec_driver_sql(
                "insert into configs values (?, 'ip', ?, 't', ?)",
                [
                    (1, 1, "VlanX100"),
                    (2, 2, "Vlan_100"),
                    (3, 1, "x" * 350 + "Vlan_100%"),
                ],
            )
            for needle in ["vlan_100", "%", "_"]:
                results = search_in_db(needle, 1)
                self.assertEqual([r["config_id"] for r in results], [3])
                self.assertIn(needle, results[0]["config_snippet"][0].lower())

    @patch("app.modules.dbutils.db_search.db")
    def test_search_in_db_success(self, mock_db):
        # Создаём объект с нужными атрибутами вместо кортежа
        mock_row = SimpleNamespace(
            id=1,
            device_ip="10.0.0.1",
            device_hostname="switch-01",
            device_id=100,
            timestamp="2024-01-01 12:00",
            config_snippet="line1\nline2\nline3",
        )
        mock_result = MagicMock()
        mock_result.fetchall.return_value = [mock_row]
        mock_db.session.execute.return_value = mock_result

        result = search_in_db("test", 1)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["device_ip"], "10.0.0.1")
        self.assertEqual(result[0]["device_hostname"], "switch-01")
        self.assertEqual(result[0]["config_snippet"], ["line1", "line2", "line3"])
