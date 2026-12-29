import os
import shutil
import socket
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

import nabs


def test_ready_channel(monkeypatch):
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as stream:
        monkeypatch.setenv("NABS_READY_FD", str(writer))
        nabs.child_ready()
        assert stream.read(5) == b"ready"


def test_only_failed_process_restarts(monkeypatch):
    launched = []
    signals = {}

    def start(args, env, pass_fds):
        assert env["NABS_COMPONENT"] in nabs.COMPONENTS
        process = Mock()
        process.poll.return_value = None
        launched.append(process)
        os.write(pass_fds[0], b"ready")
        return process

    def tick(_):
        if len(launched) == 4:
            signals[nabs.signal.SIGTERM]()
        else:
            launched[1].poll.return_value = 1

    if sys.platform == "win32":
        monkeypatch.setattr(os, "set_blocking", lambda *_: None)
    monkeypatch.setattr(nabs.signal, "signal", signals.__setitem__)
    monkeypatch.setattr(nabs.subprocess, "Popen", start)
    monkeypatch.setattr(nabs.time, "sleep", tick)
    elapsed = iter([0, 0, 0, 1, 2, 12])
    monkeypatch.setattr(nabs.time, "monotonic", lambda: next(elapsed))
    with patch.object(nabs, "notify_ready") as ready:
        nabs.main()
    ready.assert_called_once()
    for i in (0, 2, 3):
        launched[i].terminate.assert_called_once()
        launched[i].wait.assert_called_once()
    launched[1].terminate.assert_not_called()


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="systemd notify socket and POSIX signals",
)
def test_linux_service_readiness_and_graceful_stop(tmp_path):
    shutil.copy(nabs.__file__, tmp_path / "nabs.py")
    for script in nabs.COMPONENTS.values():
        (tmp_path / script).write_text(
            """import signal
from pathlib import Path
from threading import Event
from nabs import child_ready

stop = Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
child_ready()
stop.wait(20)
Path(__file__).with_suffix(".stopped").touch()
"""
        )
    address = str(tmp_path / "notify")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as journal:
        journal.bind(address)
        journal.settimeout(10)
        with subprocess.Popen(
            [sys.executable, "nabs.py"],
            cwd=tmp_path,
            env=dict(os.environ, NOTIFY_SOCKET=address),
        ) as parent:
            try:
                assert journal.recv(64) == b"READY=1"
            finally:
                parent.terminate()
                assert parent.wait(timeout=10) == 0
    assert len(list(tmp_path.glob("*.stopped"))) == 3
