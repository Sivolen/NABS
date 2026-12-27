"""
Restore worker: the only place where restore jobs touch devices.

One worker process (managed by NABS, with a database advisory lock) takes:
  * jobs with requested_action == "precheck"  -> engine.run_precheck()
  * jobs in state `queued` (confirmed)        -> engine.execute()
one at a time, so at most one restore runs on the system. At start it calls
engine.recover_interrupted(): jobs claimed by a dead worker become `unknown` and are
never resumed.
"""

import logging

import time
from typing import Callable, Optional

from nabs import child_ready
from app.modules.backup_lock import device_backup_lock
from app.modules.restore import states as st
from app.modules.restore.engine import RestoreEngine
from app.modules.restore.storage import JobStore

log = logging.getLogger("nabs.restore.worker")


class RestoreWorker:
    def __init__(
        self,
        engine: RestoreEngine,
        store: JobStore,
        worker_id: str,
        poll_seconds: float = 3.0,
        sleep: Callable[[float], None] = time.sleep,
        inspections=None,
        heartbeat=None,
    ) -> None:
        self.engine = engine
        self.store = store
        self.worker_id = worker_id
        self.poll_seconds = poll_seconds
        self._sleep = sleep
        self.inspections = inspections
        self.heartbeat = heartbeat

    def start(self) -> list:
        """Call once at startup, only when no other worker is alive."""
        if self.inspections is not None:
            self.inspections.start()
        marked = self.engine.recover_interrupted()
        if marked:
            log.warning("jobs marked unknown after a restart: %s", marked)
        return marked

    def run_once(self, should_stop=None) -> int:
        """Process everything that is pending now; returns the number of jobs handled."""
        handled = 0
        # confirmed jobs first: their confirmation expires
        for job in sorted(self.store.list_jobs([st.QUEUED]), key=lambda j: j.id):
            # Share the backup lock before claiming the job. A busy device stays
            # queued; the next poll retries without applying anything twice.
            if should_stop and should_stop():
                return handled
            with device_backup_lock(job.device_id) as acquired:
                if acquired:
                    handled += self._safely(
                        lambda j=job: self.engine.execute(j.id, self.worker_id), job.id
                    )
                    if self.heartbeat is not None:
                        self.heartbeat.progress()
        for job in sorted(self.store.list_requested("precheck"), key=lambda j: j.id):
            if should_stop and should_stop():
                return handled
            with device_backup_lock(job.device_id) as acquired:
                # The engine clears the request in the same update that starts the check.
                if acquired:
                    handled += self._safely(
                        lambda j=job: self.engine.run_precheck(j.id), job.id
                    )
                    if self.heartbeat is not None:
                        self.heartbeat.progress()
        if self.inspections is not None and not (should_stop and should_stop()):
            handled += self.inspections.run_once(should_stop)
        return handled

    @staticmethod
    def _safely(action: Callable[[], object], job_id: int) -> int:
        try:
            action()
            return 1
        except Exception:  # one broken job must not stop the worker
            log.exception("restore job %s: unexpected error in the worker", job_id)
            return 0

    def run_forever(self, should_stop: Optional[Callable[[], bool]] = None) -> None:
        self.start()
        if self.heartbeat is not None:
            self.heartbeat.progress(force=True)
        child_ready()
        while not (should_stop and should_stop()):
            handled = self.run_once(should_stop)
            if self.heartbeat is not None:
                self.heartbeat.progress()
            if handled == 0:
                self._sleep(self.poll_seconds)
