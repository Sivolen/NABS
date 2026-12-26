import os
import unittest
from unittest.mock import patch, MagicMock
from app.modules.dbutils.db_users_permission import (
    check_allowed_device,
    get_users_group,
)

os.environ["FLASK_ENV"] = "testing"


class TestDBUsersPermission(unittest.TestCase):
    @patch("app.modules.dbutils.db_users_permission.db")
    def test_check_allowed_device_true(self, mock_db):
        mock_result = [(1,)]
        mock_db.session.execute.return_value.fetchall.return_value = mock_result
        result = check_allowed_device([1], 100)
        self.assertTrue(result)

    @patch("app.modules.dbutils.db_users_permission.db")
    def test_check_allowed_device_false(self, mock_db):
        mock_result = []
        mock_db.session.execute.return_value.fetchall.return_value = mock_result
        result = check_allowed_device([2], 100)
        self.assertFalse(result)

    @patch("app.modules.dbutils.db_users_permission.GroupPermission")
    def test_get_users_group(self, mock_group_permission):
        mock_query = MagicMock()
        mock_group_permission.query.with_entities.return_value.filter_by.return_value = (
            mock_query
        )
        # Мокаем итерацию по результату запроса
        mock_query.__iter__.return_value = [(1, 10), (2, 20)]
        result = get_users_group(1)
        self.assertEqual(result, [10, 20])


class TestDeviceGroupVisibility(unittest.TestCase):
    def test_only_accessible_links_change_and_rollback_restores_them(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from types import SimpleNamespace
        from app.models import AssociatingDevice, GroupPermission, UserGroup
        from app.modules.dbutils.db_users_permission import set_device_groups

        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        for model in (UserGroup, GroupPermission, AssociatingDevice):
            model.__table__.create(engine)
        with Session(engine) as session, patch(
            "app.modules.dbutils.db_users_permission.db",
            SimpleNamespace(session=session),
        ):
            session.add_all(UserGroup(id=i, user_group_name="Ops") for i in [1, 2, 3])
            session.add_all(GroupPermission(user_id=7, user_group_id=i) for i in [1, 2])
            session.add_all(
                AssociatingDevice(device_id=5, user_group_id=i) for i in [1, 3]
            )
            session.commit()

            def linked():
                return {
                    link.user_group_id
                    for link in session.query(AssociatingDevice).filter_by(device_id=5)
                }

            set_device_groups(5, {2}, 7)
            self.assertEqual(linked(), {2, 3})
            session.rollback()
            self.assertEqual(linked(), {1, 3})
            with self.assertRaises(ValueError):
                set_device_groups(5, {2, 3}, 7)
            self.assertEqual(linked(), {1, 3})
            set_device_groups(5, set(), 7)
            self.assertEqual(linked(), {3})
