"""Reads and writes cases. The only place that appends events."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from typing import Any

from psycopg.types.json import Jsonb
from pydantic_core import to_jsonable_python

from .db import Conn
from .generator.pdf import contract_pdf, invoice_pdf
from .generator.scenario import Scenario
from .state import Case, apply, fold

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


def create_case(conn: Conn, visitor: str, scenario: Scenario, *, start: bool = True) -> str:
    """Files the documents and the source records. The answer key stays out of the database."""
    case_id = secrets.token_hex(6)
    with conn.transaction():
        conn.execute(
            "insert into cases (id, visitor_id, scenario_id, title, port_tz, opened_on) values (%s,%s,%s,%s,%s,%s)",
            [case_id, visitor, scenario.id, scenario.title, scenario.port_tz, scenario.today])
        docs = {"invoice.pdf": invoice_pdf(scenario.printed), "contract.pdf": contract_pdf(scenario)}
        if scenario.corrected:
            docs["invoice_corrected.pdf"] = invoice_pdf(scenario.corrected)
        with conn.cursor() as cur:
            cur.executemany("insert into documents values (%s, %s, 'application/pdf', %s)",
                            [(case_id, name, body) for name, body in docs.items()])
            cur.executemany("insert into source_records values (%s, %s, %s)",
                            [(case_id, tool, Jsonb(record)) for tool, record in scenario.records.items()])
        append(conn, Case(id=case_id), [("case_created", {
            "scenario": scenario.id, "title": scenario.title, "port_tz": scenario.port_tz,
            "today": scenario.today, "carrier": scenario.printed.carrier, "importer": scenario.printed.importer,
        })], wake=start)
    return case_id


def document(conn: Conn, case_id: str, name: str) -> bytes:
    row = conn.execute("select body from documents where case_id = %s and name = %s", [case_id, name]).fetchone()
    if row is None:
        raise KeyError(name)
    return bytes(row["body"])
