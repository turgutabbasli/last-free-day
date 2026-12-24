"""The in-app mailbox. It behaves like an outside mail service and never sends real email."""

from __future__ import annotations

from .db import Conn


def deliver(conn: Conn, key: str, case_id: str, sender: str, subject: str, body: str) -> bool:
    """True when delivered now, False when this key was delivered before."""
    row = conn.execute(
        """insert into mailbox (idempotency_key, case_id, sender, subject, body) values (%s, %s, %s, %s, %s)
           on conflict (idempotency_key) do nothing returning id""",
        [key, case_id, sender, subject, body]).fetchone()
    return row is not None
