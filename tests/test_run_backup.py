import os
import unittest
from unittest.mock import patch, MagicMock
from app.modules.bulk_backup import run_backup

os.environ["FLASK_ENV"] = "testing"


class TestRunBackup(unittest.TestCase):
    def setUp(self):
        begin = patch("app.modules.bulk_backup.begin_backup_run", return_value=1)
        finish = patch("app.modules.bulk_backup.finish_backup_run")
        self.begin_run = begin.start()
        self.finish_run = finish.start()
        self.addCleanup(begin.stop)
        self.addCleanup(finish.stop)

    @patch("app.modules.bulk_backup.drivers.nornir_driver_sql")
    @patch("app.modules.bulk_backup.print_result")
    @patch("app.modules.bulk_backup.send_backup_report_email")
    @patch("app.modules.bulk_backup.get_notification_recipients")
    def test_run_backup_with_changes(
        self, mock_recipients, mock_send_email, mock_print, mock_nr_driver
    ):
        # Создаём суб-результат (аналог MultiResult[0])
        mock_sub_result = MagicMock()
        mock_sub_result.host = MagicMock(name="host1", hostname="10.0.0.1")
        mock_sub_result.result = {
            "changed": True,
            "ip": "10.0.0.1",
            "vendor": "Cisco",
            "model": "2960",
            "diff_summary": "diff line",
        }

        # Создаём сам task_result
        mock_task_result = MagicMock()
        mock_task_result.failed = False
        mock_task_result.__getitem__.return_value = mock_sub_result
        mock_task_result.__len__.return_value = 1  # чтобы len() работал

        mock_inventory = {"host1": mock_task_result}
        mock_nr = MagicMock()
        mock_nr.run.return_value = mock_inventory
        mock_nr_driver.return_value.__enter__.return_value = mock_nr

        mock_recipients.return_value = ["admin@example.com"]

        run_backup()

        mock_send_email.assert_called_once()
        kwargs = mock_send_email.call_args.kwargs
        self.assertEqual(len(kwargs["changed"]), 1)
        self.assertEqual(len(kwargs["failed"]), 0)
        self.finish_run.assert_called_once_with(1, "completed", 1, 0)

    @patch("app.modules.bulk_backup.drivers.nornir_driver_sql")
    @patch("app.modules.bulk_backup.print_result")
    @patch("app.modules.bulk_backup.send_backup_report_email")
    @patch("app.modules.bulk_backup.get_notification_recipients")
    def test_run_backup_with_errors(
        self, mock_recipients, mock_send_email, mock_print, mock_nr_driver
    ):
        mock_sub_result = MagicMock()
        mock_sub_result.host = MagicMock(name="host1", hostname="10.0.0.1")
        mock_sub_result.result = "Traceback returned by Nornir instead of a dict"

        mock_task_result = MagicMock()
        mock_task_result.failed = True
        mock_task_result.exception = Exception("Connection error")
        mock_task_result.__getitem__.return_value = mock_sub_result
        mock_task_result.__len__.return_value = 1

        mock_inventory = {"host1": mock_task_result}
        mock_nr = MagicMock()
        mock_nr.run.return_value = mock_inventory
        mock_nr_driver.return_value.__enter__.return_value = mock_nr

        mock_recipients.return_value = ["admin@example.com"]

        run_backup()

        mock_send_email.assert_called_once()
        kwargs = mock_send_email.call_args.kwargs
        self.assertEqual(len(kwargs["changed"]), 0)
        self.assertEqual(len(kwargs["failed"]), 1)
        self.assertIn("Connection error", kwargs["failed"][0]["error"])
        self.assertNotIn("Traceback", kwargs["failed"][0]["error"])
        self.finish_run.assert_called_once_with(1, "errors", 1, 1)


class TestNotificationSelection(unittest.TestCase):
    def setUp(self):
        begin = patch("app.modules.bulk_backup.begin_backup_run", return_value=1)
        finish = patch("app.modules.bulk_backup.finish_backup_run")
        begin.start()
        finish.start()
        self.addCleanup(begin.stop)
        self.addCleanup(finish.stop)

    @staticmethod
    def task(data):
        from types import SimpleNamespace

        class TaskResult(list):
            failed = False
            exception = None

        host = SimpleNamespace(name="fixture", hostname="192.0.2.10", data={})
        return TaskResult([SimpleNamespace(host=host, result=data)])

    def report(self, outcomes):
        with patch(
            "app.modules.bulk_backup.drivers.nornir_driver_sql"
        ) as inventory, patch("app.modules.bulk_backup.print_result"), patch(
            "app.modules.bulk_backup.get_notification_recipients",
            return_value=["test@example.com"],
        ), patch(
            "app.modules.bulk_backup.send_backup_report_email"
        ) as send:
            inventory.return_value.__enter__.return_value.run.return_value = {
                str(index): self.task(data) for index, data in enumerate(outcomes)
            }
            run_backup()
            return send

    def test_busy_devices_never_count_as_a_complete_run(self):
        with patch("app.modules.bulk_backup.finish_backup_run") as finish:
            self.report(
                [{"skipped": True, "connection_status": "Backup already running"}]
            )
            finish.assert_called_once_with(1, "partial", 1, 0)

    def test_busy_batch_is_refused_before_creating_history(self):
        from concurrent.futures import Future
        from app.modules.backup_lock import device_backup_lock

        with device_backup_lock("bulk") as active, patch(
            "app.modules.bulk_backup.begin_backup_run"
        ) as begin:
            self.assertTrue(active)
            ready = Future()
            run_backup(ready)
            self.assertFalse(ready.result(timeout=1))
            begin.assert_not_called()

    def test_disabled_first_and_unchanged_devices_do_not_trigger_email(self):
        send = self.report(
            [
                {"skipped": True, "connection_status": "Device disabled"},
                {"first_backup": True, "changed": False, "connection_status": "Ok"},
                {"changed": False, "connection_status": "Ok"},
            ]
        )
        send.assert_not_called()

    def test_mixed_poll_passes_only_changes_and_errors_to_email(self):
        changed = {"hostname": "changed", "changed": True, "connection_status": "Ok"}
        send = self.report(
            [
                {"skipped": True, "connection_status": "Device disabled"},
                {"first_backup": True, "changed": False, "connection_status": "Ok"},
                {"changed": False, "connection_status": "Ok"},
                changed,
                {"connection_status": "SSH timed out"},
            ]
        )
        send.assert_called_once()
        values = send.call_args.kwargs
        self.assertEqual(values["changed"], [changed])
        self.assertEqual(values["failed"][0]["error"], "SSH timed out")
        for key in ("first_backups", "unchanged", "skipped"):
            self.assertNotIn(key, values)
