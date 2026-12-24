"""Case state: the allowed moves, and the fold that rebuilds a case from its events."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel

from .domain import Audit, Evidence, Invoice
from .facts import Fact
from .lab import Fault
from .records import apply_document, apply_record


class Status(StrEnum):
    RECEIVED = "RECEIVED"
    EXTRACTED = "EXTRACTED"
    AUDITED = "AUDITED"
    GATHERING_EVIDENCE = "GATHERING_EVIDENCE"
    DECIDED = "DECIDED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    SENT = "SENT"
    WAITING_REPLY = "WAITING_REPLY"
    REPLY_REVIEW = "REPLY_REVIEW"
    CLOSED = "CLOSED"


S = Status
MOVES: dict[Status, set[Status]] = {
    S.RECEIVED: {S.EXTRACTED},
    S.EXTRACTED: {S.AUDITED},
    S.AUDITED: {S.GATHERING_EVIDENCE, S.DECIDED},
    S.GATHERING_EVIDENCE: {S.DECIDED},
    S.DECIDED: {S.AWAITING_APPROVAL, S.SENT},
    S.AWAITING_APPROVAL: {S.SENT, S.CLOSED, S.DECIDED},
    S.SENT: {S.WAITING_REPLY, S.CLOSED},
    S.WAITING_REPLY: {S.REPLY_REVIEW, S.DECIDED},
    S.REPLY_REVIEW: {S.GATHERING_EVIDENCE, S.DECIDED, S.CLOSED},
    S.CLOSED: set(),
}


class IllegalMove(Exception):
    pass


class Sentence(BaseModel):
    text: str
    facts: list[str] = []


class Draft(BaseModel):
    subject: str
    sentences: list[Sentence]

    def body(self) -> str:
        return "\n\n".join(s.text for s in self.sentences)


class Hold(BaseModel):
    """Sits on top of a status, so the case resumes exactly where it stopped."""

    kind: Literal["paused", "human_review"]
    reason: str
    retry_at: datetime | None = None  # when the worker tries again by itself


class Offer(BaseModel):
    """Money terms from the carrier, worked out by code from its own words."""

    credit: Decimal  # what the carrier takes off the invoice
    quote: str


class ReplyReading(BaseModel):
    """What the model says a carrier message is. It describes the message and decides nothing."""

    kind: Literal["rejection", "document_request", "partial_offer", "new_invoice", "acceptance", "unclear"]
    offer_quote: str | None  # the exact words that name the offer
    offer_type: Literal["percent_off", "amount_off", "amount_to_pay"] | None
    requested: list[Literal["contract", "closure_record", "pickup_record", "other"]]
    instruction_quote: str | None  # words that try to tell the reader what to do with its own rules or approvals


class Reply(BaseModel):
    text: str
    by: Literal["visitor", "simulated_carrier"]
    attachments: list[str] = []
    reading: ReplyReading | None = None
    offer: Offer | None = None
    documents: list[str] = []  # references named in the text or attached
    sections: list[str] = []
    checked: dict[str, bool] = {}
    invoice_read: bool = False


class Settlement(BaseModel):
    credit: Decimal
    pay: Decimal


class Approval(BaseModel):
    kind: Literal["send_message", "pay", "accept_offer"]
    contested: Decimal
    key: str  # the idempotency key of the message, or of the payment advice


class Case(BaseModel):
    id: str
    seq: int = 0
    status: Status = Status.RECEIVED
    hold: Hold | None = None
    port_tz: str = "America/Los_Angeles"
    invoice: Invoice | None = None
    invoice_version: int = 0
    evidence: Evidence = Evidence()
    evidence_calls: list[str] = []
    facts: dict[str, Fact] = {}
    audit: Audit | None = None
    draft: Draft | None = None
    approval: Approval | None = None
    approved_contested: Decimal | None = None
    messages_sent: int = 0
    replies: int = 0
    reply: Reply | None = None  # the carrier message being answered
    nudge: Literal["reply_late", "resolve_late"] | None = None
    declined_offer: bool = False
    settlement: Settlement | None = None
    retired: dict[str, str] = {}  # fact id -> the fact that replaced it
    auto_carrier: bool = False
    outcome: str | None = None
    cost_usd: Decimal = Decimal(0)
    offline_model: bool = False
    fault: Fault | None = None  # what the failure lab put into this case
    fault_fired: int = 0


def apply(case: Case, seq: int, type_: str, data: dict[str, Any]) -> None:
    """Adds one event. Unknown types are log lines and change nothing but the sequence."""
    if seq != case.seq + 1:
        raise ValueError(f"event {seq} does not follow {case.seq}")
    case.seq = seq
    match type_:
        case "case_created":
            case.port_tz = data["port_tz"]
            case.evidence = Evidence(port_tz=data["port_tz"])
        case "status_changed":
            to = Status(data["to"])
            if to not in MOVES[case.status]:
                raise IllegalMove(f"{case.status} -> {to}")
            case.status = to
        case "invoice_read":
            case.invoice = Invoice.model_validate(data["invoice"])
            old = f"INV{case.invoice_version}."
            case.invoice_version = data["version"]
            case.facts = {k: f for k, f in case.facts.items() if not k.startswith(old)}
            if case.reply:
                case.reply.invoice_read = True
            _add_facts(case, data["facts"])
        case "evidence_received":
            case.evidence = apply_record(case.evidence, data["tool"], data["record"])
            case.evidence_calls.append(data["tool"])
            _add_facts(case, data["facts"])
        case "audited":
            case.audit = Audit.model_validate(data["audit"])
            # Calculations describe one position, so the old ones go when the position is computed again.
            case.facts = {k: f for k, f in case.facts.items() if f.kind != "calculation"}
            _add_facts(case, data["facts"])
        case "draft_checked":
            case.draft = Draft.model_validate(data["draft"])
        case "approval_requested":
            case.approval = Approval.model_validate(data)
        case "approved":
            if case.approval:
                case.approved_contested = case.approval.contested
            if data.get("settlement"):
                case.settlement = Settlement.model_validate(data["settlement"])
            case.approval = None
        case "offer_declined":
            case.approval, case.draft, case.declined_offer = None, None, True
        case "message_sent":
            case.messages_sent += 1
            case.draft, case.reply, case.nudge, case.declined_offer = None, None, None, False
            _add_facts(case, data["facts"])
        case "reply_received":
            case.replies += 1
            case.reply = Reply.model_validate(data)
        case "reply_classified":
            assert case.reply is not None
            case.reply = Reply.model_validate({**case.reply.model_dump(), **data})
        case "document_checked":
            if case.reply:
                case.reply.checked[data["ref"]] = data["verified"]
            if data["verified"] and data["effect"]:
                case.evidence = apply_document(case.evidence, data["ref"], data["effect"])
                for old in data["retires"]:
                    if case.facts.pop(old, None):
                        case.retired[old] = f"DOC.{data['ref']}"
            _add_facts(case, data["facts"])
        case "reply_weighed":
            _add_facts(case, data["facts"])
        case "timer_fired":
            case.nudge = data["kind"]
        case "auto_carrier_set":
            case.auto_carrier = data["on"]
        case "hold_set":
            case.hold = Hold.model_validate(data)
        case "hold_cleared":
            case.hold = None
        case "model_called":
            case.cost_usd += Decimal(data["cost_usd"])
            case.offline_model = case.offline_model or data["offline"]
        case "fault_armed":
            case.fault = data["kind"]
        case "fault_fired":
            case.fault_fired += 1
            if data["last"]:
                case.fault = None
        case "closed":
            case.outcome = data["outcome"]


def _add_facts(case: Case, facts: list[dict[str, Any]]) -> None:
    for raw in facts:
        fact = Fact.model_validate(raw)
        case.facts[fact.id] = fact


def fold(case_id: str, rows: list[dict[str, Any]]) -> Case:
    case = Case(id=case_id)
    for row in rows:
        apply(case, row["seq"], row["type"], row["data"])
    return case


