"""Linux service entry point. Keep application imports in the children."""

import logging
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

COMPONENTS = {
    "web": "web_server.py",
    "scheduler": "scheduler_runner.py",
    "restore": "restore_worker.py",
}


def child_ready():
    fd = os.environ.pop("NABS_READY_FD", None)
    if fd:
        with os.fdopen(int(fd), "wb") as channel:
            channel.write(b"ready")


def notify_ready():
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(
                b"READY=1",
                address.replace("@", "\0", 1) if address.startswith("@") else address,
            )


def main():
    stopping = False

    def stop(*args):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    children = {}
    channels = {}
    retry = {}
    notified = False
    try:
        while not stopping:
            for name, script in COMPONENTS.items():
                if stopping:
                    break
                process = children.get(name)
                if process and process.poll() is not None:
                    logging.error("[%s] exited with %s", name, process.returncode)
                    del children[name]
                    if name in channels:
                        channels.pop(name).close()
                    retry[name] = time.monotonic() + 10
                    continue
                if not process and time.monotonic() >= retry.get(name, 0):
                    r, w = os.pipe()
                    os.set_blocking(r, False)
                    reader = os.fdopen(r, "rb", buffering=0)
                    writer = os.fdopen(w, "wb")
                    channels[name] = reader
                    with writer:
                        env = dict(
                            os.environ,
                            NABS_READY_FD=str(writer.fileno()),
                            NABS_COMPONENT=name,
                        )
                        env.pop("NOTIFY_SOCKET", None)
                        children[name] = subprocess.Popen(
                            [
                                sys.executable,
                                "-u",
                                str(Path(__file__).with_name(script)),
                            ],
                            env=env,
                            pass_fds=(writer.fileno(),),
                        )
                    logging.info("[%s] started pid=%d", name, children[name].pid)
            for name, reader in list(channels.items()):
                try:
                    if reader.read(5) == b"ready":
                        channels.pop(name).close()
                        logging.info("[%s] ready", name)
                except BlockingIOError:
                    continue
            if (
                not notified
                and len(children) == len(COMPONENTS)
                and not channels
                and not stopping
            ):
                notify_ready()
                notified = True
            time.sleep(0.5)
    finally:
        for reader in channels.values():
            reader.close()
        for process in children.values():
            if process.poll() is None:
                process.terminate()
        for process in children.values():
            process.wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[MAIN] %(levelname)s %(message)s")
    main()
