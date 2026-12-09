from __future__ import annotations

import logging
import signal
import threading

from app.db import init_db
from app.storage.s3 import ensure_buckets
from app.workers.runner import worker_loop

logging.basicConfig(level=logging.INFO)


def main() -> None:
    init_db()
    try:
        ensure_buckets()
    except Exception:
        logging.getLogger(__name__).warning("S3 buckets not ready at worker startup")
    stop = threading.Event()

    def _stop(*_args):
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker_loop(stop)


if __name__ == "__main__":
    main()