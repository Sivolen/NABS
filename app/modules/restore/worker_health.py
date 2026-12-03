"""Local heartbeat shared by the restore worker and its web status page."""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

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
        phase = data.get("phase")
    except (OSError, ValueError, TypeError, KeyError):
        mode, phase, age = None, None, float("inf")

    if mode in {"full", "inspect_only"} and age >= -5:
        if phase in {"starting", "ready"} and age > STALE_SECONDS:
            return {"state": "delayed", "label": "No recent worker progress"}
        if phase == "starting":
            return {"state": "starting", "label": "Worker is starting"}
        if phase is None and age <= STALE_SECONDS:
            return {"state": "legacy", "label": "Worker progress unavailable"}
    if phase != "ready" or age < -5 or age > STALE_SECONDS:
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
        self.last_write = float("-inf")

    def _write(self, phase: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(
                json.dumps(
                    {
                        "mode": self.mode,
                        "phase": phase,
                        "seen_at": datetime.now(timezone.utc).isoformat(),
                    }
                ),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _publish(self, phase: str) -> None:
        try:
            self._write(phase)
            self.last_write = monotonic()
        except OSError:
            log.warning("Could not write restore worker heartbeat", exc_info=True)

    def start(self) -> None:
        self._publish("starting")

    def progress(self, *, force: bool = False) -> None:
        if force or monotonic() - self.last_write >= HEARTBEAT_SECONDS:
            self._publish("ready")

    def stop(self) -> None:
        self._publish("stopped")
