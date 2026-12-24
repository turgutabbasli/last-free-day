"""Connections and schema."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

Conn = psycopg.Connection[dict[str, Any]]


def connect(url: str) -> Conn:
    # Autocommit, so that every transaction in the code is an explicit `with conn.transaction()`.
    return psycopg.connect(url, autocommit=True, row_factory=dict_row)


def init(url: str) -> None:
    with connect(url) as conn, conn.transaction():
        conn.execute("select pg_advisory_xact_lock(541)")  # two processes may start together
        conn.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
