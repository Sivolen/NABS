import os
import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone, timedelta
from app.modules.scheduler_manager import is_scheduler_running
from app.modules.dbutils.db_scheduler import (
    update_scheduler_heartbeat,
)

os.environ["FLASK_ENV"] = "testing"


class TestScheduler(unittest.TestCase):
    def test_stop_waits_for_running_jobs(self):
        import scheduler_runner as runner

        stop = MagicMock()
        stop.wait.return_value = True
        scheduler = MagicMock()
        with patch.object(
            runner, "create_scheduler", return_value=scheduler
        ) as create, patch.object(
            runner, "load_job_config", return_value=None
        ), patch.object(
            runner, "cleanup_old_heartbeats"
        ), patch.object(
            runner, "update_heartbeat"
        ), patch.object(
            runner, "cleanup_heartbeat"
        ) as cleanup, patch.object(
            runner, "child_ready"
        ) as ready, patch.object(
            runner, "scheduler", None
        ):
            runner.run_scheduler(stop)
        ready.assert_called_once()
        create.return_value.shutdown.assert_called_once_with(wait=True)
        cleanup.assert_called_once()

    @patch("app.modules.scheduler_manager.SCHEDULER_TIMEZONE", "Asia/Sakhalin")
    def test_dashboard_and_preview_use_the_configured_timezone(self):
        from app.modules.scheduler_manager import scheduler_time

        for stamp in [
            datetime(2026, 1, 5, 2),
            datetime(2026, 1, 5, 5, tzinfo=timezone(timedelta(hours=3))),
        ]:
            self.assertEqual(
                scheduler_time(stamp).strftime("%Y-%m-%d %H:%M"), "2026-01-05 13:00"
            )

    @patch("app.modules.scheduler_manager.get_scheduler_heartbeat")
    def test_is_scheduler_running_recent_heartbeat(self, mock_get_heartbeat):
        mock_get_heartbeat.return_value = {
            "last_seen": datetime.now(timezone.utc) - timedelta(seconds=30),
            "status": "running",
        }
        self.assertTrue(is_scheduler_running())

    @patch("app.modules.scheduler_manager.get_scheduler_heartbeat")
    def test_is_scheduler_running_old_heartbeat(self, mock_get_heartbeat):
        mock_get_heartbeat.return_value = {
            "last_seen": datetime.now(timezone.utc) - timedelta(minutes=5),
            "status": "running",
        }
        self.assertFalse(is_scheduler_running())

    @patch("app.modules.scheduler_manager.get_scheduler_heartbeat")
    def test_is_scheduler_running_no_heartbeat(self, mock_get_heartbeat):
        mock_get_heartbeat.return_value = None
        self.assertFalse(is_scheduler_running())

    @patch("app.modules.dbutils.db_scheduler.SchedulerHeartbeat")
    @patch("app.modules.dbutils.db_scheduler.db")
    def test_update_scheduler_heartbeat_creates(self, mock_db, mock_heartbeat_cls):
        mock_heartbeat_cls.query.first.return_value = None
        mock_heartbeat_instance = MagicMock()
        mock_heartbeat_cls.return_value = mock_heartbeat_instance

        result = update_scheduler_heartbeat()
        self.assertTrue(result)
        mock_db.session.add.assert_called_once()
        mock_db.session.commit.assert_called_once()
        mock_heartbeat_instance.last_seen is not None
        mock_heartbeat_instance.status = "running"

    @patch("app.modules.dbutils.db_scheduler.SchedulerSettings")
    def test_get_scheduler_settings(self, mock_settings):
        mock_settings.query.first.return_value = MagicMock(
            is_enabled=True, trigger_type="interval", interval_seconds=3600
        )
        from app.modules.dbutils.db_scheduler import get_scheduler_settings

        settings = get_scheduler_settings()
        self.assertIsNotNone(settings)
        self.assertTrue(settings.is_enabled)

    @patch("app.modules.dbutils.db_scheduler.SchedulerSettings")
    @patch("app.modules.dbutils.db_scheduler.db")
    def test_update_scheduler_settings_create(self, mock_db, mock_settings_cls):
        from app.modules.dbutils.db_scheduler import update_scheduler_settings

        mock_settings_cls.query.first.return_value = None
        mock_instance = MagicMock()
        mock_settings_cls.return_value = mock_instance
        result = update_scheduler_settings(True, "interval", 3600, "")
        self.assertTrue(result)
        mock_db.session.add.assert_called_once()
        mock_db.session.commit.assert_called_once()
        self.assertEqual(mock_instance.is_enabled, True)
        self.assertEqual(mock_instance.trigger_type, "interval")
        self.assertEqual(mock_instance.interval_seconds, 3600)
