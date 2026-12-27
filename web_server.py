"""Production HTTP server for the unified service."""

import logging
import signal

from waitress import create_server

import config
from app import app
from app.modules.backup_jobs import drain_device_backups
from nabs import child_ready


def main():
    stopping = False

    def stop(*args):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    server = create_server(
        app,
        host="127.0.0.1",
        port=8000,
        threads=getattr(config, "WEB_THREADS", 8),
        clear_untrusted_proxy_headers=not config.BEHIND_PROXY,
    )
    logging.info("[WEB] listening on 127.0.0.1:8000")
    child_ready()
    try:
        while not stopping:
            server.asyncore.loop(timeout=1, map=server._map, count=1)
    finally:
        server.close()
        server.task_dispatcher.shutdown(timeout=300)
        drain_device_backups()


if __name__ == "__main__":
    main()
