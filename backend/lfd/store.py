"""Reads and writes cases. The only place that appends events."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb
from pydantic_core import to_jsonable_python

from .db import Conn
from .generator.pdf import contract_pdf, invoice_pdf
from .generator.scenario import Scenario
from .lab import Fault
from .state import Case, Status, apply, fold

Event = tuple[str, dict[str, Any]]


class Conflict(Exception):
    """Someone else added an event first. The step has to run again on the new state."""


def load(conn: Conn, case_id: str) -> Case:
    rows = conn.execute("select seq, type, data from case_events where case_id = %s order by seq", [case_id])
    return fold(case_id, rows.fetchall())


def append(conn: Conn, case: Case, events: Sequence[Event], *, wake: bool = False) -> None:
    """Checks the events against the state, then writes them together. `wake` queues the next step with them."""
    trial = case.model_copy(deep=True)
    rows = []
    for type_, data in events:
        clean = to_jsonable_python(data)
        apply(trial, trial.seq + 1, type_, clean)
        rows.append((case.id, trial.seq, type_, Jsonb(clean)))
    with conn.transaction():
        conn.execute("select 1 from cases where id = %s for update", [case.id])
        last = conn.execute("select coalesce(max(seq), 0) as n from case_events where case_id = %s", [case.id])
        if last.fetchone()["n"] != case.seq:
            raise Conflict(case.id)
        with conn.cursor() as cur:
            cur.executemany("insert into case_events (case_id, seq, type, data) values (%s, %s, %s, %s)", rows)
        if wake:
            conn.execute("insert into jobs (case_id) values (%s)", [case.id])
    for name in type(case).model_fields:
        setattr(case, name, getattr(trial, name))


def create_visitor(conn: Conn) -> str:
    visitor = secrets.token_urlsafe(18)
    conn.execute("insert into visitors (id) values (%s)", [visitor])
    return visitor


def create_case(conn: Conn, visitor: str, scenario: Scenario, *, start: bool = True, fault: Fault | None = None) -> str:
    """Files the documents and the source records. The answer key stays out of the database."""
    case_id = secrets.token_hex(6)
    with conn.transaction():
        conn.execute(
            """insert into cases (id, visitor_id, scenario_id, title, port_tz, opened_on, carrier_script)
               values (%s, %s, %s, %s, %s, %s, %s)""",
            [case_id, visitor, scenario.id, scenario.title, scenario.port_tz, scenario.today,
             Jsonb([asdict(s) for s in scenario.suggested])])
        docs = {"invoice.pdf": invoice_pdf(scenario.printed), "contract.pdf": contract_pdf(scenario)}
        if scenario.corrected:
            docs["invoice_corrected.pdf"] = invoice_pdf(scenario.corrected)
        with conn.cursor() as cur:
            cur.executemany("insert into documents values (%s, %s, 'application/pdf', %s)",
                            [(case_id, name, body) for name, body in docs.items()])
            cur.executemany("insert into source_records values (%s, %s, %s)",
                            [(case_id, tool, Jsonb(record)) for tool, record in scenario.records.items()])
        armed: list[Event] = [("fault_armed", {"kind": fault})] if fault else []
        append(conn, Case(id=case_id), [("case_created", {
            "scenario": scenario.id, "title": scenario.title, "port_tz": scenario.port_tz,
            "today": scenario.today, "carrier": scenario.printed.carrier, "importer": scenario.printed.importer,
        }), *armed], wake=start)
    return case_id


def spent_today(conn: Conn, visitor: str | None) -> tuple[Decimal, Decimal]:
    """Model cost since midnight: of everyone together, and of this visitor."""
    row = conn.execute(
        """select coalesce(sum(cost_usd), 0) as total,
                  coalesce(sum(cost_usd) filter (where visitor_id = %s), 0) as own
           from model_usage where day = current_date""", [visitor or ""]).fetchone()
    return row["total"], row["own"]


def document(conn: Conn, case_id: str, name: str) -> bytes:
    row = conn.execute("select body from documents where case_id = %s and name = %s", [case_id, name]).fetchone()
    if row is None:
        raise KeyError(name)
    return bytes(row["body"])


# The case clock: the day the case opened, plus real days since, plus days skipped by the visitor.
TODAY = "(c.opened_on + c.clock_days + (current_date - c.created_at::date))"


def today(conn: Conn, case_id: str) -> date:
    return conn.execute(f"select {TODAY} as day from cases c where id = %s", [case_id]).fetchone()["day"]


def carrier_script(conn: Conn, case_id: str) -> list[dict[str, Any]]:
    return conn.execute("select carrier_script from cases where id = %s", [case_id]).fetchone()["carrier_script"]


def set_timer(conn: Conn, case: Case, kind: str, days: int, *, once: bool = False) -> None:
    """Sets an alarm on the case clock. Setting the same one again changes nothing."""
    conn.execute(
        """insert into timers (case_id, kind, after_reply, due_on) values (%s, %s, %s, %s)
           on conflict (case_id, kind, after_reply) do nothing""",
        [case.id, kind, 0 if once else case.replies, today(conn, case.id) + timedelta(days)])


def next_timer(conn: Conn, case: Case) -> dict[str, Any] | None:
    return conn.execute(
        """select kind, due_on from timers where case_id = %s and fired_at is null
           and (kind = 'resolve_late' or after_reply = %s) order by due_on limit 1""",
        [case.id, case.replies]).fetchone()


def fire_due_timers(conn: Conn) -> int:
    """Wakes every case whose alarm is due. An alarm waits while the case is busy with something else."""
    due = conn.execute(
        f"""select t.id, t.case_id, t.kind, t.after_reply, t.due_on from timers t join cases c on c.id = t.case_id
            where t.fired_at is null and t.due_on <= {TODAY} order by t.due_on, t.id""").fetchall()
    fired = 0
    for t in due:
        case = load(conn, t["case_id"])
        void = case.status == Status.CLOSED or (t["kind"] == "reply_late" and t["after_reply"] != case.replies)
        if not void and (case.status != Status.WAITING_REPLY or case.hold):
            continue
        try:
            with conn.transaction():
                claimed = conn.execute(
                    "update timers set fired_at = now() where id = %s and fired_at is null returning id", [t["id"]])
                if claimed.fetchone() and not void:
                    append(conn, case, [("timer_fired", {"kind": t["kind"], "due_on": t["due_on"]}),
                                        ("status_changed", {"to": Status.DECIDED})], wake=True)
                    fired += 1
        except Conflict:
            continue  # the case moved on; the alarm is still set and is looked at again
    return fired
