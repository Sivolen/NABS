"""The web page must distinguish a live restore worker from stale signals."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import nabs_test_stubs

nabs_test_stubs.install_if_missing()

from app.modules.restore.worker_health import (
    WorkerHeartbeat,
    worker_health,
)  # noqa: E402


class WorkerHealthTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "worker.json"
        self.now = datetime.now(timezone.utc)

    def write(self, mode, seen_at, phase="ready"):
        self.path.write_text(
            json.dumps({"mode": mode, "seen_at": seen_at, "phase": phase})
        )

    def test_missing_signal_is_offline_and_stale_progress_is_delayed(self):
        self.assertEqual(worker_health(self.path)["state"], "offline")
        old = self.now - timedelta(seconds=21)
        self.write("full", old.isoformat())
        self.assertEqual(worker_health(self.path, self.now)["state"], "delayed")

    def test_full_and_inspection_workers_have_distinct_states(self):
        self.write("full", self.now.isoformat())
        self.assertEqual(worker_health(self.path, self.now)["state"], "ready")
        self.write("inspect_only", self.now.isoformat())
        self.assertEqual(worker_health(self.path, self.now)["state"], "inspection")

    def test_invalid_signal_and_clean_shutdown_are_offline(self):
        self.path.write_text("bad json")
        self.assertEqual(worker_health(self.path)["state"], "offline")
        heartbeat = WorkerHeartbeat("full", self.path)
        heartbeat.start()
        self.assertEqual(worker_health(self.path)["state"], "starting")
        heartbeat.progress(force=True)
        self.assertEqual(worker_health(self.path)["state"], "ready")
        heartbeat.stop()
        self.assertEqual(worker_health(self.path)["state"], "offline")


if __name__ == "__main__":
    unittest.main()
