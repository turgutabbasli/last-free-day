"""The whole app on one machine: a private Postgres, the web server and the workers.

python -m lfd.dev
"""

from __future__ import annotations

import os
from pathlib import Path


def main() -> None:
    if os.environ.get("DATABASE_URL"):
        from .serve import main as serve
        serve()
        return
    import pgserver  # a development dependency

    # A short path outside the project: Postgres and Windows both dislike long ones.
    folder = Path(os.environ.get("LFD_DATA") or Path.home() / ".cache" / "last-free-day" / "dev-db")
    folder.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(folder)
    os.environ["DATABASE_URL"] = server.get_uri()
    try:
        from .serve import main as serve
        serve()
    finally:
        server.cleanup()


if __name__ == "__main__":
    main()
