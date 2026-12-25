"""Runs the web server and the workers as separate processes, and starts a worker again whenever it dies."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time

import uvicorn

log = logging.getLogger("lfd.serve")


class WorkerKeeper(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stopping = threading.Event()
        self.process: subprocess.Popen | None = None

    def run(self) -> None:
        while not self.stopping.is_set():
            self.process = subprocess.Popen([sys.executable, "-m", "lfd.worker"])
            started = time.monotonic()
            code = self.process.wait()
            if self.stopping.is_set():
                return
            log.warning("worker ended with code %s, starting a new one", code)
            if time.monotonic() - started < 2:
                self.stopping.wait(2)  # it cannot even start: do not spin

    def stop(self) -> None:
        self.stopping.set()
        if self.process:
            self.process.terminate()


def main() -> None:
    # numpy reserves about half a gigabyte per process for threads that nothing here needs.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    keepers = [WorkerKeeper() for _ in range(int(os.environ.get("LFD_WORKERS") or 3))]
    for keeper in keepers:
        keeper.start()
    try:
        uvicorn.run("lfd.api:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True)
    finally:
        for keeper in keepers:
            keeper.stop()


if __name__ == "__main__":
    main()
