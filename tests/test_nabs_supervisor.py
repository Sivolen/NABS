import os
from unittest.mock import Mock, patch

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
