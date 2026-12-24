"""The evidence tools. Each one asks one outside source about one container."""

from __future__ import annotations

from typing import Any, Protocol

from .db import Conn
from .records import TOOL_FIELDS

TOOLS = {
    "get_container_events": "When the container was discharged, became available and left the terminal.",
    "get_terminal_closures": "Days on which the terminal was closed for pickup, with the reason.",
    "get_contract_clause": "Free time, daily rates and excluded days in the service contract.",
    "get_holiday_calendar": "Holidays at the port.",
    "get_past_messages": "Earlier messages between the importer and the carrier about this container.",
}
assert TOOLS.keys() == TOOL_FIELDS.keys()


class SourceDown(Exception):
    pass


class Sources(Protocol):
    def fetch(self, conn: Conn, case_id: str, tool: str) -> dict[str, Any]: ...


class CaseSources:
    """Answers from the synthetic records filed with the case."""

    def fetch(self, conn: Conn, case_id: str, tool: str) -> dict[str, Any]:
        row = conn.execute("select record from source_records where case_id = %s and tool = %s", [case_id, tool])
        found = row.fetchone()
        if found is None:
            raise SourceDown(f"{tool} has no answer for this container")
        return found["record"]
