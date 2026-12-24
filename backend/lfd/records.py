"""Turns raw source records (what the evidence tools return) into typed evidence."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .domain import Evidence, SourceStatus, Terms

TOOL_FIELDS = {
    "get_contract_clause": "contract",
    "get_container_events": "events",
    "get_terminal_closures": "closures",
    "get_holiday_calendar": "holidays",
    "get_past_messages": "messages",
}


def apply_record(ev: Evidence, tool: str, record: dict[str, Any] | None) -> Evidence:
    """A copy of `ev` with one tool result added. `record=None` means the source could not answer."""
    field = TOOL_FIELDS[tool]
    if record is None:
        return ev.model_copy(update={field: SourceStatus.DOWN})
    update: dict[str, Any] = {field: SourceStatus.KNOWN}
    if tool == "get_contract_clause":
        update["terms"] = Terms.model_validate(record["terms"])
    elif tool == "get_container_events":
        for event in record["events"]:
            key = {"available": "available_at", "gate_out": "gate_out_at"}.get(event["type"])
            if key:
                update[key] = datetime.fromisoformat(event["at"])
    elif tool == "get_terminal_closures":
        update["closed_days"] = {date.fromisoformat(c["day"]): c["reason"] for c in record["closures"]}
    elif tool == "get_holiday_calendar":
        update["holiday_days"] = {date.fromisoformat(h["day"]): h["name"] for h in record["holidays"]}
    elif tool == "get_past_messages":
        update["extra_free_days"] = sum(m.get("extra_free_days", 0) for m in record["messages"])
        for m in record["messages"]:
            if m.get("upstream_invoice_date"):
                update["upstream_invoice_date"] = date.fromisoformat(m["upstream_invoice_date"])
    return ev.model_copy(update=update)


def evidence_from_records(records: dict[str, Any], port_tz: str, down: set[str] = frozenset()) -> Evidence:
    ev = Evidence(port_tz=port_tz)
    for tool in TOOL_FIELDS:
        ev = apply_record(ev, tool, None if tool in down else records[tool])
    return ev


def apply_document(ev: Evidence, ref: str, effect: dict[str, Any]) -> Evidence:
    """Evidence after a verified document from the carrier."""
    if effect["type"] == "terminal_open":
        opened = {date.fromisoformat(d): ref for d in effect["days"]}
        return ev.model_copy(update={"reopened_days": {**ev.reopened_days, **opened}})
    if effect["type"] == "gate_out":
        return ev.model_copy(update={"gate_out_at": datetime.fromisoformat(effect["at"])})
    raise ValueError(f"unknown document effect {effect['type']}")


def retired_facts(effect: dict[str, Any]) -> list[str]:
    """Facts that a verified document replaces."""
    return [f"TRM.{d}" for d in effect["days"]] if effect["type"] == "terminal_open" else ["EVT.gate_out"]
