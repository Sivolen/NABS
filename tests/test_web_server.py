import signal
import sys
from unittest.mock import Mock, patch

import pytest

pytest.importorskip("waitress")


def test_server_stops_accepting_before_draining_threads(monkeypatch):
    server = Mock()
    signals = {}
    server.asyncore.loop.side_effect = lambda **kw: signals[signal.SIGTERM]()
    monkeypatch.setattr(signal, "signal", signals.__setitem__)
    with patch.dict(
        sys.modules,
        {
            "app": Mock(),
            "app.modules.backup_jobs": Mock(),
            "config": Mock(BEHIND_PROXY=True, WEB_THREADS=6),
        },
    ):
        import web_server

        with patch.object(web_server, "drain_device_backups") as drain, patch.object(
            web_server, "create_server", return_value=server
        ) as create:
            web_server.main()
    assert create.call_args.kwargs["threads"] == 6
    assert create.call_args.kwargs["clear_untrusted_proxy_headers"] is False
    drain.assert_called_once()
    server.close.assert_called_once()
    server.task_dispatcher.shutdown.assert_called_once()
