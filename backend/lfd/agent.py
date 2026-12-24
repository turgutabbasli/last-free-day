"""Moves a case one step at a time. Each step reads the state, does one thing and saves the result.

A step that dies half way leaves no trace except log lines, so it can simply run again.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from . import mail, store
from .claims import Problem, check_code, check_verdicts, support_call
from .config import Settings
from .db import Conn
from .domain import Audit, Decision
from .evidence import evidence_call
from .facts import audit_facts, invoice_facts, record_facts
from .intake import confirm, intake_call
from .models.base import Call, Misconfigured
from .models.router import NeedsHuman, Paused, Router
from .negotiator import draft_call
from .reading import page_png, read
from .records import apply_record
from .rules import audit as run_audit
from .sources import CaseSources, SourceDown, Sources
from .state import Case, Draft, Status

SENDER = "Last Free Day, for the importer"
MAX_FAILURES = 3


class NotAllowed(Exception):
    """A person asked for something the case is not ready for."""


class Agent:
    def __init__(self, settings: Settings, *, router: Router | None = None, sources: Sources | None = None):
        self.settings = settings
        self.router = router or Router(settings)
        self.sources = sources or CaseSources()

    # Steps taken by the worker

    def advance(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.hold:
            return
        step = {
            Status.RECEIVED: self._read_invoice,
            Status.EXTRACTED: self._audit,
            Status.AUDITED: self._plan,
            Status.GATHERING_EVIDENCE: self._gather,
            Status.DECIDED: self._prepare,
            Status.AWAITING_APPROVAL: self._deliver,
            Status.SENT: self._wait,
        }.get(case.status)
        if step is None:
            return
        try:
            step(conn, case)
        except (Paused, NeedsHuman, Misconfigured) as stop:
            kind = "human_review" if isinstance(stop, NeedsHuman) else "paused"
            store.append(conn, case, [("hold_set", {"kind": kind, "reason": str(stop)})])

    def record_failure(self, conn: Conn, case_id: str, error: Exception) -> None:
        """Three failures in one status stop the case, so a bad input cannot spin the queue."""
        case = store.load(conn, case_id)
        row = conn.execute(
            """select count(*) as n from case_events where case_id = %s and type = 'step_failed' and seq >
               (select coalesce(max(seq), 0) from case_events
                where case_id = %s and type in ('status_changed', 'hold_cleared'))""", [case_id, case_id]).fetchone()
        detail = f"{type(error).__name__}: {error}"
        events: list[store.Event] = [("step_failed", {"status": case.status, "error": detail})]
        stop = row["n"] + 1 >= MAX_FAILURES
        if stop:
            events.append(("hold_set", {"kind": "human_review",
                                        "reason": f"The step failed {MAX_FAILURES} times: {type(error).__name__}."}))
        store.append(conn, case, events, wake=not stop)

    def _read_invoice(self, conn: Conn, case: Case) -> None:
        pdf = store.document(conn, case.id, "invoice.pdf")
        reading = read(pdf)
        answer = self._model(conn, case, intake_call(reading, [page_png(pdf)]))
        checked = confirm(answer, reading)
        version = case.invoice_version + 1
        events: list[store.Event] = []
        if reading.hidden:
            events.append(("hidden_text_found", {"text": reading.hidden}))
        events += [
            ("invoice_read", {
                "document": "invoice.pdf", "version": version, "invoice": checked.invoice,
                "problems": checked.problems, "ocr_pages": reading.ocr_pages,
                "facts": invoice_facts(checked.invoice, checked.sources, f"INV{version}")}),
            ("status_changed", {"to": Status.EXTRACTED})]
        store.append(conn, case, events, wake=True)

    def _audit(self, conn: Conn, case: Case) -> None:
        store.append(conn, case, [self._audited(case), ("status_changed", {"to": Status.AUDITED})], wake=True)

    def _audited(self, case: Case, evidence=None) -> store.Event:
        assert case.invoice is not None
        result = run_audit(case.invoice, evidence or case.evidence)
        return "audited", {"audit": result, "facts": audit_facts(result)}

    def _plan(self, conn: Conn, case: Case) -> None:
        assert case.audit is not None
        to = Status.GATHERING_EVIDENCE if case.audit.open_questions else Status.DECIDED
        store.append(conn, case, [("status_changed", {"to": to})], wake=True)

    def _gather(self, conn: Conn, case: Case) -> None:
        assert case.audit is not None
        questions = {q.tool for q in case.audit.open_questions}
        stop = None
        if not questions:
            stop = "No remaining call could change the result."
        elif len(case.evidence_calls) >= self.settings.max_evidence_steps:
            stop = f"The limit of {self.settings.max_evidence_steps} evidence calls is reached."
        elif case.cost_usd >= self.settings.case_usd:
            stop = f"The cost limit of ${self.settings.case_usd} for this case is reached."
        if stop:
            store.append(conn, case, [("evidence_done", {"reason": stop, "calls": len(case.evidence_calls)}),
                                      ("status_changed", {"to": Status.DECIDED})], wake=True)
            return
        choice = self._model(conn, case, evidence_call(case.audit, case.facts))
        tool, reason = choice.tool, choice.reason
        if tool not in questions:
            reason = f"The model chose '{tool}', which answers no open question. Taking the first open one."
            tool = case.audit.open_questions[0].tool
        self._log(conn, case, "evidence_requested", {"tool": tool, "reason": reason})
        try:
            record = self.sources.fetch(conn, case.id, tool)
            facts = record_facts(tool, record, case.port_tz)
        except SourceDown as e:
            self._log(conn, case, "source_down", {"tool": tool, "detail": str(e)})
            record, facts = None, []
        after = apply_record(case.evidence, tool, record)
        store.append(conn, case, [("evidence_received", {"tool": tool, "record": record, "facts": facts}),
                                  self._audited(case, after)], wake=True)

    def _prepare(self, conn: Conn, case: Case) -> None:
        """Writes and checks the message, then asks a person. A valid charge needs no message."""
        assert case.audit is not None
        audit = case.audit
        key = f"{case.id}:{case.messages_sent + 1}"
        to_person: store.Event = ("status_changed", {"to": Status.AWAITING_APPROVAL})
        if audit.decision == Decision.PAY:
            store.append(conn, case, [("approval_requested", {"kind": "pay", "contested": Decimal(0), "key": key}),
                                      to_person])
            return
        if case.invoice and case.invoice.unconfirmed & {"biller_role", "invoice_date", "lines", "total_due"}:
            raise NeedsHuman(audit.notes[0])
        draft = self._checked_draft(conn, case, audit)
        store.append(conn, case, [
            ("draft_checked", {"draft": draft}),
            ("approval_requested", {"kind": "send_message", "contested": audit.contested, "key": key}),
            to_person])

    def _checked_draft(self, conn: Conn, case: Case, audit: Audit) -> Draft:
        problems: list[Problem] = []
        draft: Draft | None = None
        for attempt in (1, 2):
            draft = self._model(conn, case, draft_call(
                audit, case.facts, case.invoice_version, [str(p) for p in problems], draft))
            stage = "code"
            problems = check_code(draft, case.facts, audit)
            if not problems:
                stage = "model"
                problems = check_verdicts(draft, self._model(conn, case, support_call(draft, case.facts)))
            self._log(conn, case, "claims_checked", {
                "attempt": attempt, "passed": not problems, "failed_stage": stage if problems else None,
                "problems": [str(p) for p in problems], "draft": draft if problems else None})
            if not problems:
                return draft
        raise NeedsHuman("The message still made unsupported claims after one repair.")

    def _deliver(self, conn: Conn, case: Case) -> None:
        """Sends what a person approved. The mailbox is another system, so sending and recording are two steps."""
        row = conn.execute("select * from outbox where case_id = %s and recorded_at is null", [case.id]).fetchone()
        if row is None:
            return  # still waiting for a person
        message = row["payload"]
        fresh = mail.deliver(conn, row["idempotency_key"], case.id, SENDER, message["subject"], message["body"])
        self._after_delivery(case)
        with conn.transaction():
            conn.execute("update outbox set recorded_at = now() where idempotency_key = %s", [row["idempotency_key"]])
            store.append(conn, case, [
                ("message_sent", {"key": row["idempotency_key"], "already_delivered": not fresh, **message}),
                ("status_changed", {"to": Status.SENT})], wake=True)

    def _after_delivery(self, case: Case) -> None:
        """The moment between sending and recording. The failure lab and the tests crash the worker here."""

    def _wait(self, conn: Conn, case: Case) -> None:
        store.append(conn, case, [("status_changed", {"to": Status.WAITING_REPLY})])

    # Steps taken by a person

    def approve(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.status != Status.AWAITING_APPROVAL or case.approval is None:
            raise NotAllowed("There is nothing to approve in this case.")
        wanted = case.approval
        events: list[store.Event] = [("approved", {"kind": wanted.kind, "contested": wanted.contested,
                                                   "key": wanted.key, "by": "visitor"})]
        if wanted.kind == "pay":
            events += [("closed", {"outcome": "Payment advised: the charge is correct."}),
                       ("status_changed", {"to": Status.CLOSED})]
            store.append(conn, case, events)
            return
        assert case.draft is not None
        payload = {"subject": case.draft.subject, "body": case.draft.body(),
                   "sentences": case.draft.model_dump()["sentences"]}
        with conn.transaction():
            store.append(conn, case, events, wake=True)
            conn.execute("insert into outbox (idempotency_key, case_id, payload) values (%s, %s, %s)",
                         [wanted.key, case.id, Jsonb(payload)])

    def resume(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.hold is None:
            raise NotAllowed("This case is not on hold.")
        store.append(conn, case, [("hold_cleared", {"by": "visitor"})], wake=True)

    # Helpers

    def _log(self, conn: Conn, case: Case, type_: str, data: dict[str, Any]) -> None:
        store.append(conn, case, [(type_, data)])

    def _model(self, conn: Conn, case: Case, call: Call):
        self._check_budget(conn, case)

        def log(type_: str, data: dict[str, Any]) -> None:
            self._log(conn, case, type_, data)
            if type_ == "model_called":
                conn.execute(
                    """insert into model_usage (case_id, visitor_id, task, model, input_tokens, output_tokens, cost_usd)
                       select id, visitor_id, %s, %s, %s, %s, %s from cases where id = %s""",
                    [data["task"], data["model"], data["input_tokens"], data["output_tokens"], data["cost_usd"],
                     case.id])

        return self.router.run(call, log)

    def _check_budget(self, conn: Conn, case: Case) -> None:
        row = conn.execute(
            """select coalesce(sum(cost_usd), 0) as total, coalesce(sum(cost_usd) filter (
                   where visitor_id = (select visitor_id from cases where id = %s)), 0) as visitor
               from model_usage where day = current_date""", [case.id]).fetchone()
        if row["total"] >= self.settings.total_daily_usd:
            raise Paused("The daily model budget of this demo is used up. It resets tomorrow.")
        if row["visitor"] >= self.settings.visitor_daily_usd:
            raise Paused("Your model budget for today is used up. It resets tomorrow.")
