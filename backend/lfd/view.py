"""What the interface shows, built from the event log and nothing else."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic_core import to_jsonable_python

from . import store
from .db import Conn
from .facts import show_date, show_money
from .state import Case, fold
from .store import today


def money(v: Any) -> str:
    return show_money(Decimal(str(v)))


def _proof(fact_id: str) -> str:
    return "the corrected invoice" if fact_id.startswith("INV") else fact_id.removeprefix("DOC.")


STAGED = {
    "crash": "Failure lab: worker process {worker} is killed. The mail system has the message, the case log does not",
    "bad_output": "Failure lab: the second half of the model's answers is cut off",
    "source_down": "Failure lab: the record of terminal closures answers HTTP 503",
}
ARMED = {
    "crash": "the worker will be killed right after it sends the first message",
    "rate_limit": "the model provider will answer HTTP 429",
    "bad_output": "the model's draft will arrive broken",
    "source_down": "the record of terminal closures will be down",
}
# Log lines that tell the story of a failure. The interface shows them beside the lab.
TROUBLE = {"fault_armed", "fault_fired", "model_retry", "model_output_invalid", "source_down", "step_failed",
           "hold_set", "hold_cleared"}


def line(type_: str, d: dict[str, Any]) -> str | None:
    """One log line in plain words. None hides events that only repeat what another line says."""
    match type_:
        case "case_created":
            return f"Case opened: {d['title']}"
        case "invoice_read":
            how = " by OCR" if d["ocr_pages"] else ""
            n = len(d["problems"])
            return f"Invoice read{how}, every value checked on the page" + (f", {n} not confirmed" if n else "")
        case "hidden_text_found":
            return "Hidden text found in the PDF and ignored"
        case "audited":
            a = d["audit"]
            return (f"Rules applied: {money(a['contested'])} contested, {money(a['accepted'])} owed"
                    + (f", {money(a['open'])} open" if float(a["open"]) else ""))
        case "evidence_requested":
            return f"Asked {d['tool']}: {d['reason']}"
        case "evidence_received":
            return None if d["record"] is not None else f"{d['tool']} gave no answer"
        case "source_down":
            return f"{d['tool']} is down. The agent claims less."
        case "evidence_done":
            return f"Stopped gathering evidence: {d['reason']}"
        case "model_called":
            who = "Offline stand-in" if d["offline"] else d["model"]
            cost = "" if d["offline"] else f", ${float(d['cost_usd']):.4f}, {d['seconds']} s"
            return f"{who} did '{d['task']}'{cost}"
        case "model_retry":
            wait = d["wait_seconds"]
            then = f"waiting {wait:.0f} s" if wait else "giving up on it for now"
            return f"{d['model']} is {d['problem']}, try {d['attempt']}: {then}"
        case "fault_armed":
            return f"Failure lab: {ARMED[d['kind']]}"
        case "fault_fired":
            if d["kind"] == "rate_limit":
                who = "every model" if d["round"] == 1 else "the main model only"
                return f"Failure lab: HTTP 429 for {who}"
            return STAGED[d["kind"]].format(**d)
        case "model_output_invalid":
            return f"Model answer rejected: {d['problem']}"
        case "claims_checked":
            if d["passed"]:
                return "Claim check passed: every sentence stands on a fact"
            return f"Claim check failed: {'; '.join(d['problems'])}"
        case "approval_requested":
            return "Waiting for a person to approve"
        case "approved":
            return "Approved by a person"
        case "offer_declined":
            return "Offer declined by a person"
        case "inside_approved_position":
            return "Sent without asking: the position is the one already approved"
        case "message_sent":
            if d["already_delivered"]:
                return (f"Worker {d.get('worker', '')} found the message already delivered and recorded it. "
                        "It went out once")
            return "Message sent"
        case "reply_received":
            return "Carrier message received" if d["by"] == "visitor" else "Simulated carrier message received"
        case "reply_classified":
            return f"Carrier message read as: {d['reading']['kind'].replace('_', ' ')}"
        case "document_checked":
            return f"Document {d['ref']} checked with its issuer: {'genuine' if d['verified'] else 'not verified'}"
        case "reply_weighed":
            if d["because"]:
                return (f"Position changed from {money(d['before'])} to {money(d['after'])} "
                        f"because of {', '.join(_proof(f) for f in d['because'])}")
            return "Position unchanged: the message brought no verified evidence"
        case "timer_fired":
            return "Deadline reached: no answer from the carrier" if d["kind"] == "reply_late" else \
                "Deadline reached: 30 days to resolve the request are over"
        case "clock_skipped":
            return f"Case clock moved {d['days']} days ahead"
        case "auto_carrier_set":
            return "Simulated carrier switched " + ("on" if d["on"] else "off")
        case "hold_set":
            return f"{'Paused' if d['kind'] == 'paused' else 'Handed to a person'}: {d['reason']}"
        case "hold_cleared":
            return "Resumed by a person" if d["by"] == "visitor" else "Resumed by the worker"
        case "step_failed":
            return f"Step failed: {d['error']}"
        case "closed":
            return d["outcome"]
    return None


def _messages(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Both sides of the conversation, each carrier message with what the agent made of it."""
    out: list[dict[str, Any]] = []
    for row in rows:
        d = row["data"]
        match row["type"]:
            case "message_sent":
                out.append({"from": "agent", "seq": row["seq"], "on": d["sent_on"], "subject": d["subject"],
                            "sentences": d["sentences"]})
            case "reply_received":
                out.append({"from": "carrier", "seq": row["seq"], "on": d["received_on"], "text": d["text"],
                            "attachments": d["attachments"], "by": d["by"], "read_as": None, "checked": [],
                            "change": None, "trick": None, "offer": None})
            case "reply_classified":
                out[-1] |= {"read_as": d["reading"]["kind"], "trick": d["reading"]["instruction_quote"],
                            "offer": d["offer"] and d["offer"]["credit"]}
            case "document_checked":
                out[-1]["checked"].append({"ref": d["ref"], "verified": d["verified"], "fact": d["facts"][0]["text"]})
            case "reply_weighed":
                out[-1]["change"] = {"before": d["before"], "after": d["after"], "because": d["because"]}
    return out


def _all_facts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Every fact ever in the ledger, so that old messages can still show what they stood on."""
    facts: dict[str, Any] = {}
    for row in rows:
        for fact in row["data"].get("facts", []):
            facts[fact["id"]] = fact
    return facts


def case_view(conn: Conn, case_id: str) -> dict[str, Any]:
    head = conn.execute("select * from cases where id = %s", [case_id]).fetchone()
    rows = conn.execute("select seq, type, data, created_at from case_events where case_id = %s order by seq",
                        [case_id]).fetchall()
    case: Case = fold(case_id, rows)
    created = rows[0]["data"]
    timer = store.next_timer(conn, case) if case.status != "CLOSED" else None
    audit = case.audit
    invoice_doc = next((r["data"]["document"] for r in reversed(rows) if r["type"] == "invoice_read"), "invoice.pdf")
    fault = next((r["data"]["kind"] for r in rows if r["type"] == "fault_armed"), None)
    log = [{"seq": r["seq"], "type": r["type"], "at": r["created_at"], "text": text,
            "trouble": r["type"] in TROUBLE or bool(r["data"].get("already_delivered"))}
           for r in rows if (text := line(r["type"], r["data"]))]
    return to_jsonable_python({
        "id": case_id, "seq": case.seq, "scenario": head["scenario_id"], "title": head["title"],
        "carrier": created["carrier"], "importer": created["importer"], "today": today(conn, case_id),
        "status": case.status, "hold": case.hold, "outcome": case.outcome, "offline": case.offline_model,
        "cost_usd": case.cost_usd, "auto_carrier": case.auto_carrier,
        "amounts": audit and {"billed": audit.billed, "contested": audit.contested, "accepted": audit.accepted,
                              "open": audit.open, "argued": audit.argued},
        "decision": audit and audit.decision, "days": audit.days if audit else [],
        "grounds": audit.grounds if audit else [],
        "settlement": case.settlement, "retired": case.retired,
        "invoice": {"document": invoice_doc, "version": case.invoice_version,
                    "unconfirmed": sorted(case.invoice.unconfirmed) if case.invoice else []},
        "facts": _all_facts(rows), "active_facts": sorted(case.facts),
        "approval": case.approval, "draft": case.draft,
        "offer": case.reply.offer if case.reply else None,
        "deadlines": [{"name": d.name, "day": d.day} for d in audit.deadlines] if audit else [],
        "timer": timer, "timer_text": timer and f"{'Reminder' if timer['kind'] == 'reply_late' else 'Time limit'} "
                                                f"on {show_date(timer['due_on'])}",
        "fault": fault and {"kind": fault, "fired": case.fault_fired, "over": case.fault is None},
        "suggested": head["carrier_script"], "messages": _messages(rows), "log": log,
    })
