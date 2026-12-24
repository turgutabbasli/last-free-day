"""Moves a case one step at a time. Each step reads the state, does one thing and saves the result.

A step that dies half way leaves no trace except log lines, so it can simply run again.
"""

from __future__ import annotations

import os
from datetime import timedelta
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from . import lab, mail, regs, store
from .claims import Problem, check_code, check_verdicts, support_call
from .config import Settings
from .db import Conn
from .domain import Audit, Decision
from .evidence import evidence_call
from .facts import (
    APPROVAL_FACT,
    Fact,
    audit_facts,
    change_fact,
    document_fact,
    invoice_facts,
    offer_fact,
    record_facts,
    section_fact,
    sent_fact,
    show_money,
)
from .intake import confirm, intake_call
from .models.base import Call, Misconfigured
from .models.router import NeedsHuman, Paused, Router
from .negotiator import draft_call, follow_up_points, points, settlement_points
from .reading import page_png, read, squeeze
from .records import apply_record, retired_facts
from .replies import carrier_call, document_refs, reply_call, work_out_offer
from .rules import audit as run_audit
from .sources import CaseSources, SourceDown, Sources
from .state import Case, Draft, Settlement, Status

SENDER = "Last Free Day, for the importer"
MAX_FAILURES = 3
MAX_REPLY_CHARS = 2000
PAUSE_MINUTES = (1, 5, 30, 60)  # then every hour
MAX_PAUSES = 30
REMIND_AFTER_DAYS = 10
CORRECTED = "invoice_corrected.pdf"


class NotAllowed(Exception):
    """A person asked for something the case is not ready for."""


class Agent:
    def __init__(self, settings: Settings, *, router: Router | None = None, sources: Sources | None = None):
        self.settings = settings
        self.router = router or Router(settings)
        self.sources = sources or CaseSources()
        self.die = os._exit  # the failure lab ends the worker process with it

    # Steps taken by the worker

    def advance(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.hold:
            due = conn.execute("select %s::timestamptz <= now() as due", [case.hold.retry_at]).fetchone()["due"]
            if not due:
                return
            self._log(conn, case, "hold_cleared", {"by": "worker"})
        step = {
            Status.RECEIVED: self._read_invoice,
            Status.EXTRACTED: self._audit,
            Status.AUDITED: self._plan,
            Status.GATHERING_EVIDENCE: self._gather,
            Status.DECIDED: self._prepare,
            Status.AWAITING_APPROVAL: self._deliver,
            Status.SENT: self._after_sending,
            Status.WAITING_REPLY: self._simulated_carrier,
            Status.REPLY_REVIEW: self._review_reply,
        }.get(case.status)
        if step is None:
            return
        try:
            step(conn, case)
        except (Paused, NeedsHuman, Misconfigured) as stop:
            if isinstance(stop, Paused):
                self._pause(conn, case, str(stop))
            else:
                kind = "human_review" if isinstance(stop, NeedsHuman) else "paused"
                store.append(conn, case, [("hold_set", {"kind": kind, "reason": str(stop)})])

    def _pause(self, conn: Conn, case: Case, reason: str) -> None:
        """No model can answer now. The worker tries again by itself, less and less often."""
        before = conn.execute(
            """select count(*) as n from case_events where case_id = %s and type = 'hold_set' and seq >
               (select coalesce(max(seq), 0) from case_events where case_id = %s and type = 'status_changed')""",
            [case.id, case.id]).fetchone()["n"]
        retry_at = None
        if before < MAX_PAUSES:
            wait = timedelta(minutes=PAUSE_MINUTES[min(before, len(PAUSE_MINUTES) - 1)])
            retry_at = conn.execute("select now() + %s as at", [wait]).fetchone()["at"]
        with conn.transaction():
            store.append(conn, case, [("hold_set", {"kind": "paused", "reason": reason, "retry_at": retry_at})])
            if retry_at:
                conn.execute("insert into jobs (case_id, run_after) values (%s, %s)", [case.id, retry_at])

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
        events = self._invoice_events(conn, case, "invoice.pdf")
        store.append(conn, case, [*events, ("status_changed", {"to": Status.EXTRACTED})], wake=True)

    def _invoice_events(self, conn: Conn, case: Case, name: str) -> list[store.Event]:
        pdf = store.document(conn, case.id, name)
        reading = read(pdf)
        answer = self._model(conn, case, intake_call(reading, [page_png(pdf)]))
        checked = confirm(answer, reading)
        version = case.invoice_version + 1
        events: list[store.Event] = []
        if reading.hidden:
            events.append(("hidden_text_found", {"text": reading.hidden}))
        if case.invoice and checked.invoice.container_number != case.invoice.container_number:
            raise NeedsHuman("The new invoice is not clearly about the same container.")
        events.append(("invoice_read", {
            "document": name, "version": version, "invoice": checked.invoice,
            "problems": checked.problems, "ocr_pages": reading.ocr_pages,
            "facts": invoice_facts(checked.invoice, checked.sources, f"INV{version}")}))
        return events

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
            if case.fault == "source_down" and tool == lab.SOURCE:
                self._fire(conn, case)
                raise SourceDown("HTTP 503, staged by the failure lab")
            record = self.sources.fetch(conn, case.id, tool)
            facts = record_facts(tool, record, case.port_tz)
        except SourceDown as e:
            self._log(conn, case, "source_down", {"tool": tool, "detail": str(e)})
            record, facts = None, []
        after = apply_record(case.evidence, tool, record)
        store.append(conn, case, [("evidence_received", {"tool": tool, "record": record, "facts": facts}),
                                  self._audited(case, after)], wake=True)

    def _prepare(self, conn: Conn, case: Case) -> None:
        """Writes and checks the message. It goes out by itself only inside the position a person approved."""
        if self._deliver(conn, case):
            return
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

        first = case.reply is None and case.nudge is None
        if case.reply:
            self._log(conn, case, "reply_weighed", self._weigh(case, audit))
        offer = case.reply.offer if case.reply else None
        if offer and offer.credit >= audit.contested and not case.declined_offer:
            terms = Settlement(credit=offer.credit, pay=audit.billed - offer.credit)
            draft = self._checked_draft(conn, case, audit, settlement_points(case), terms)
            kind = "accept_offer"
        else:
            plan = points(audit, case.facts, f"INV{case.invoice_version}") if first else follow_up_points(case)
            draft = self._checked_draft(conn, case, audit, plan)
            kind = "send_message"
        if kind == "send_message" and case.approved_contested == audit.contested:
            payload = self._payload(draft)
            with conn.transaction():
                store.append(conn, case, [
                    ("draft_checked", {"draft": draft}),
                    ("inside_approved_position", {"contested": audit.contested, "key": key})], wake=True)
                self._to_outbox(conn, case, key, payload)
            return
        store.append(conn, case, [
            ("draft_checked", {"draft": draft}),
            ("approval_requested", {"kind": kind, "contested": audit.contested, "key": key}),
            to_person])

    def _weigh(self, case: Case, audit: Audit) -> dict[str, Any]:
        """What the carrier's message changed, in facts, for the answer and for the log."""
        assert case.reply is not None and case.reply.reading is not None
        before, reply = case.approved_contested, case.reply
        facts: list[Fact] = [section_fact(s) for s in reply.sections]
        if reply.reading.instruction_quote:
            facts.append(APPROVAL_FACT)
        moved = before is not None and before != audit.contested
        if moved:
            facts.append(change_fact(before, audit.contested))
        if reply.offer:
            facts.append(offer_fact(reply.offer.credit, audit.billed))
        proof = [f"DOC.{ref}" for ref, ok in reply.checked.items() if ok]
        if reply.invoice_read:
            proof.append(f"INV{case.invoice_version}.invoice_number")
        return {"facts": facts, "before": before, "after": audit.contested, "because": proof if moved else []}

    def _checked_draft(self, conn: Conn, case: Case, audit: Audit, plan: list[dict],
                       settlement: Settlement | None = None) -> Draft:
        problems: list[Problem] = []
        draft: Draft | None = None
        for attempt in (1, 2):
            draft = self._model(conn, case, draft_call(case, plan, [str(p) for p in problems], draft))
            stage = "code"
            problems = check_code(draft, case.facts, audit, settlement)
            if not problems:
                stage = "model"
                problems = check_verdicts(draft, self._model(conn, case, support_call(draft, case.facts)))
            self._log(conn, case, "claims_checked", {
                "attempt": attempt, "passed": not problems, "failed_stage": stage if problems else None,
                "problems": [str(p) for p in problems], "draft": draft if problems else None})
            if not problems:
                return draft
        raise NeedsHuman("The message still made unsupported claims after one repair.")

    def _deliver(self, conn: Conn, case: Case) -> bool:
        """Sends what waits in the outbox. The mailbox is another system, so sending and recording are two steps."""
        row = conn.execute("select * from outbox where case_id = %s and recorded_at is null", [case.id]).fetchone()
        if row is None:
            return False
        message = row["payload"]
        fresh = mail.deliver(conn, row["idempotency_key"], case.id, SENDER, message["subject"], message["body"])
        if case.fault == "crash":
            self._fire(conn, case)
            self.die(9)
        self._after_delivery(case)
        day = store.today(conn, case.id)
        with conn.transaction():
            conn.execute("update outbox set recorded_at = now() where idempotency_key = %s", [row["idempotency_key"]])
            store.append(conn, case, [
                ("message_sent", {"key": row["idempotency_key"], "already_delivered": not fresh,
                                  "worker": os.getpid(), **message, "sent_on": day,
                                  "facts": [sent_fact(case.messages_sent + 1, day)]}),
                ("status_changed", {"to": Status.SENT})], wake=True)
        return True

    def _payload(self, draft: Draft) -> dict[str, Any]:
        return {"subject": draft.subject, "body": draft.body(), "sentences": draft.model_dump()["sentences"]}

    def _to_outbox(self, conn: Conn, case: Case, key: str, payload: dict[str, Any]) -> None:
        conn.execute("insert into outbox (idempotency_key, case_id, payload) values (%s, %s, %s)",
                     [key, case.id, Jsonb(payload)])

    def _after_delivery(self, case: Case) -> None:
        """The moment between sending and recording. The tests crash the worker here, as the failure lab does above."""

    def _after_sending(self, conn: Conn, case: Case) -> None:
        if case.settlement:
            terms = case.settlement
            outcome = f"Settled: the carrier credits {show_money(terms.credit)} and {show_money(terms.pay)} is paid."
            store.append(conn, case, [("closed", {"outcome": outcome}), ("status_changed", {"to": Status.CLOSED})])
            return
        with conn.transaction():
            store.set_timer(conn, case, "reply_late", REMIND_AFTER_DAYS)
            store.set_timer(conn, case, "resolve_late", regs.RESOLVE_MAX_DAYS + 1, once=True)
            store.append(conn, case, [("status_changed", {"to": Status.WAITING_REPLY})], wake=case.auto_carrier)

    def _simulated_carrier(self, conn: Conn, case: Case) -> None:
        """Plays the other side when the visitor turned it on. It sees the messages, never the agent's facts."""
        if not case.auto_carrier or case.replies >= self.settings.max_replies:
            return
        script = store.carrier_script(conn, case.id)
        last = conn.execute("select body from mailbox where case_id = %s order by id desc limit 1", [case.id])
        answer = self._model(conn, case, carrier_call(script, case.replies, last.fetchone()["body"]))
        attached = [answer.attach] if answer.attach in {s["attach"] for s in script if s["attach"]} else []
        self._file_reply(conn, case, answer.text[:MAX_REPLY_CHARS], attached, "simulated_carrier")

    def _review_reply(self, conn: Conn, case: Case) -> None:
        """One check per step: sort the message, verify each document, read a new invoice, then audit again."""
        reply = case.reply
        assert reply is not None and case.audit is not None and case.invoice is not None
        if reply.reading is None:
            reading = self._model(conn, case, reply_call(case))
            trick = reading.instruction_quote
            if trick and squeeze(trick) not in squeeze(reply.text):
                reading = reading.model_copy(update={"instruction_quote": None})
            own = {case.invoice.invoice_number or ""}
            if case.evidence.terms:
                own.add(case.evidence.terms.contract_number)
            store.append(conn, case, [("reply_classified", {
                "reading": reading, "documents": document_refs(reply.text, own)[:3],
                "sections": regs.cited_sections(reply.text)[:3],
                "offer": work_out_offer(reading, reply.text, case.audit.billed, case.audit.contested),
            })], wake=True)
            return
        waiting = [ref for ref in reply.documents if ref not in reply.checked]
        if waiting:
            store.append(conn, case, [self._check_document(conn, case, waiting[0])], wake=True)
            return
        if CORRECTED in reply.attachments and not reply.invoice_read:
            store.append(conn, case, self._invoice_events(conn, case, CORRECTED), wake=True)
            return
        audited = self._audited(case)
        to = Status.GATHERING_EVIDENCE if audited[1]["audit"].open_questions else Status.DECIDED
        store.append(conn, case, [audited, ("status_changed", {"to": to})], wake=True)

    def _check_document(self, conn: Conn, case: Case, ref: str) -> store.Event:
        """A document counts only when its issuer confirms it and it is about this container."""
        try:
            record = self.sources.fetch(conn, case.id, "documents").get(ref)
        except SourceDown:
            record = {"text": "", "problem": "The terminal did not answer our check."}
        verified = bool(record and record.get("genuine") and case.invoice
                        and record["container_number"] == case.invoice.container_number)
        if record and not verified and "problem" not in record:
            record = {**record, "problem": "It is about another container."}
        effect = record["effect"] if record and verified else None
        return "document_checked", {
            "ref": ref, "verified": verified, "effect": effect, "retires": retired_facts(effect) if effect else [],
            "facts": [document_fact(ref, record, verified)]}

    # Steps taken by a person

    def approve(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.status != Status.AWAITING_APPROVAL or case.approval is None:
            raise NotAllowed("There is nothing to approve in this case.")
        wanted = case.approval
        settlement = None
        if wanted.kind == "accept_offer":
            assert case.reply is not None and case.reply.offer is not None and case.audit is not None
            credit = case.reply.offer.credit
            settlement = Settlement(credit=credit, pay=case.audit.billed - credit)
        events: list[store.Event] = [("approved", {
            "kind": wanted.kind, "contested": wanted.contested, "key": wanted.key, "by": "visitor",
            "settlement": settlement})]
        if wanted.kind == "pay":
            events += [("closed", {"outcome": "Payment advised: the charge is correct."}),
                       ("status_changed", {"to": Status.CLOSED})]
            store.append(conn, case, events)
            return
        assert case.draft is not None
        payload = self._payload(case.draft)
        with conn.transaction():
            store.append(conn, case, events, wake=True)
            self._to_outbox(conn, case, wanted.key, payload)

    def decline_offer(self, conn: Conn, case_id: str) -> None:
        case = store.load(conn, case_id)
        if case.approval is None or case.approval.kind != "accept_offer":
            raise NotAllowed("There is no offer to decline.")
        store.append(conn, case, [("offer_declined", {"by": "visitor"}),
                                  ("status_changed", {"to": Status.DECIDED})], wake=True)

    def receive_reply(self, conn: Conn, case_id: str, text: str, attachments: list[str] | None = None) -> None:
        """A carrier message typed by the visitor. It enters the case as data."""
        case = store.load(conn, case_id)
        if case.status != Status.WAITING_REPLY or case.hold:
            raise NotAllowed("The agent is not waiting for a carrier message right now.")
        if case.replies >= self.settings.max_replies:
            raise NotAllowed("This demo case has reached its message limit. Start a new one.")
        text = text.strip()
        if not text or len(text) > MAX_REPLY_CHARS:
            raise NotAllowed(f"A message needs 1 to {MAX_REPLY_CHARS} characters.")
        known = {s["attach"] for s in store.carrier_script(conn, case_id) if s["attach"]}
        if set(attachments or []) - known:
            raise NotAllowed("This case has no such attachment.")
        self._file_reply(conn, case, text, attachments or [], "visitor")

    def _file_reply(self, conn: Conn, case: Case, text: str, attachments: list[str], by: str) -> None:
        store.append(conn, case, [
            ("reply_received", {"text": text, "attachments": attachments, "by": by,
                                "received_on": store.today(conn, case.id)}),
            ("status_changed", {"to": Status.REPLY_REVIEW})], wake=True)

    def set_auto_carrier(self, conn: Conn, case_id: str, on: bool) -> None:
        store.append(conn, store.load(conn, case_id), [("auto_carrier_set", {"on": on})], wake=on)

    def skip_ahead(self, conn: Conn, case_id: str) -> None:
        """Moves the case clock to the next deadline, where the worker finds it."""
        case = store.load(conn, case_id)
        timer = store.next_timer(conn, case)
        if case.status != Status.WAITING_REPLY or timer is None:
            raise NotAllowed("No deadline is running.")
        days = max((timer["due_on"] - store.today(conn, case_id)).days, 0)
        with conn.transaction():
            conn.execute("update cases set clock_days = clock_days + %s where id = %s", [days, case_id])
            store.append(conn, case, [("clock_skipped", {"days": days, "to": timer["due_on"]})])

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

        trouble: lab.Trouble | None = None
        if case.fault and lab.TASK.get(case.fault) == call.task:
            if case.fault == "bad_output":
                self._fire(conn, case)
                trouble = lab.Cut()
            else:
                # First every model is limited, so the case pauses. After that only the main one, so the fallback works.
                first, backup = case.fault_fired == 0, len(self.router.targets) > 1
                self._fire(conn, case, last=not (first and backup))
                trouble = lab.Limited(everyone=first)
        return self.router.run(call, log, trouble)

    def _fire(self, conn: Conn, case: Case, last: bool = True) -> None:
        self._log(conn, case, "fault_fired", {"kind": case.fault, "last": last, "worker": os.getpid(),
                                              "round": case.fault_fired + 1})

    def _check_budget(self, conn: Conn, case: Case) -> None:
        visitor = conn.execute("select visitor_id from cases where id = %s", [case.id]).fetchone()["visitor_id"]
        total, own = store.spent_today(conn, visitor)
        if total >= self.settings.total_daily_usd:
            raise Paused("The daily model budget of this demo is used up. It resets tomorrow.")
        if own >= self.settings.visitor_daily_usd:
            raise Paused("Your model budget for today is used up. It resets tomorrow.")
