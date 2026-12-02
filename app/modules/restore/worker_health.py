"""Local heartbeat shared by the restore worker and its web status page."""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

HEALTH_FILE = (
    Path(__file__).resolve().parents[3] / "logs" / "restore-worker-health.json"
)
HEARTBEAT_SECONDS = 5
STALE_SECONDS = 20
log = logging.getLogger("nabs.restore.worker")


def worker_health(path: Path = HEALTH_FILE, now: datetime | None = None) -> dict:
    """Return only known states; never display file contents supplied by a process."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        seen = datetime.fromisoformat(data["seen_at"])
        age = ((now or datetime.now(timezone.utc)) - seen).total_seconds()
        mode = data["mode"]
    except (OSError, ValueError, TypeError, KeyError):
        mode, age = None, float("inf")

    if age < -5 or age > STALE_SECONDS or mode == "stopped":
        return {"state": "offline", "label": "No recent worker signal"}
    if mode == "inspect_only":
        return {"state": "inspection", "label": "Inspection worker only"}
    if mode == "full":
        return {"state": "ready", "label": "Restore worker running"}
    return {"state": "offline", "label": "No recent worker signal"}


class WorkerHeartbeat:
    def __init__(self, mode: str, path: Path = HEALTH_FILE):
        if mode not in {"full", "inspect_only"}:
            raise ValueError("Invalid worker mode")
        self.mode = mode
        self.path = path
        self.stop_event = Event()
        self.thread = Thread(target=self._run, daemon=True, name="restore-heartbeat")

    def _write(self, mode: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(
                json.dumps(
                    {"mode": mode, "seen_at": datetime.now(timezone.utc).isoformat()}
                ),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _run(self) -> None:
        while not self.stop_event.wait(HEARTBEAT_SECONDS):
            try:
                self._write(self.mode)
            except OSError:
                log.warning("Could not update restore worker heartbeat", exc_info=True)

    def start(self) -> None:
        try:
            self._write(self.mode)
        except OSError:
            log.warning("Could not write restore worker heartbeat", exc_info=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=HEARTBEAT_SECONDS + 1)
        try:
            self._write("stopped")
        except OSError:
            log.warning("Could not stop restore worker heartbeat", exc_info=True)
