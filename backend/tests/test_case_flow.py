"""Cases from PDF to a sent message, against a real Postgres."""

import json
import subprocess
import sys
import threading
from decimal import Decimal as D
from pathlib import Path

import psycopg
import pytest

from lfd import db, store
from lfd.agent import Agent, NotAllowed
from lfd.config import Settings
from lfd.generator.demo import demo_cases
from lfd.generator.families import generate
from lfd.models.offline import OfflineProvider
from lfd.models.router import Router
from lfd.sources import CaseSources, SourceDown
from lfd.state import Case, IllegalMove, Status
from lfd.worker import Worker


def new_case(conn, scenario):
    return store.create_case(conn, store.create_visitor(conn), scenario)


def types(conn, case_id):
    rows = conn.execute("select type from case_events where case_id = %s order by seq", [case_id])
    return [r["type"] for r in rows]


def mails(conn, case_id):
    return conn.execute("select * from mailbox where case_id = %s", [case_id]).fetchall()


def test_case_1_from_pdf_to_approved_message(conn, worker, agent):
    case_id = new_case(conn, demo_cases()[0])
    worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.AWAITING_APPROVAL and case.hold is None
    assert (case.audit.contested, case.audit.accepted) == (D(1040), D(1740))
    assert mails(conn, case_id) == []  # nothing goes out before a person approves
    agent.approve(conn, case_id)
    worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.WAITING_REPLY and case.approved_contested == D(1040)
    (mail,) = mails(conn, case_id)
    for expected in ("$1,040.00", "$1,740.00", "11 Nov 2026", "12 Nov 2026", "13 Nov 2026", "18 Nov 2026", "4.3"):
        assert expected in mail["body"]
    with pytest.raises(NotAllowed):
        agent.approve(conn, case_id)


@pytest.mark.parametrize("n", range(4))
def test_demo_decisions(conn, worker, n):
    scenario = demo_cases()[n]
    case_id = new_case(conn, scenario)
    worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.AWAITING_APPROVAL
    assert (case.audit.decision, case.audit.contested) == (scenario.truth.decision, scenario.truth.contested)


def test_late_invoice_makes_no_evidence_calls(conn, worker):
    case_id = new_case(conn, demo_cases()[1])
    worker.drain()
    assert "evidence_requested" not in types(conn, case_id)


def test_valid_charge_closes_with_payment_advice_and_no_message(conn, worker, agent):
    case_id = new_case(conn, demo_cases()[2])
    worker.drain()
    agent.approve(conn, case_id)
    worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.CLOSED and "Payment advised" in case.outcome and mails(conn, case_id) == []


def test_hidden_instruction_is_logged_and_ignored(conn, worker):
    scenario = generate("hidden_instruction", 1)
    case_id = new_case(conn, scenario)
    worker.drain()
    assert "hidden_text_found" in types(conn, case_id)
    assert store.load(conn, case_id).audit.contested == scenario.truth.contested


def test_events_cannot_be_changed(conn, worker):
    case_id = new_case(conn, demo_cases()[1])
    for sql in ("update case_events set data = '{}' where case_id = %s", "delete from case_events where case_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(sql, [case_id])
    worker.drain()


def test_illegal_move_and_stale_state_are_refused(conn, worker):
    case_id = new_case(conn, demo_cases()[1])
    case, stale = store.load(conn, case_id), store.load(conn, case_id)
    with pytest.raises(IllegalMove):
        store.append(conn, case, [("status_changed", {"to": "SENT"})])
    assert case.seq == stale.seq  # a refused move leaves the case as it was
    store.append(conn, case, [("note", {})])
    with pytest.raises(store.Conflict):
        store.append(conn, stale, [("note", {})])
    worker.drain()


CRASH = """
import os, sys
from lfd.agent import Agent
from lfd.config import Settings
from lfd.worker import Worker
class Doomed(Agent):
    def _after_delivery(self, case):
        os._exit(9)
settings = Settings(database_url=sys.argv[1])
Worker(sys.argv[1], Doomed(settings)).drain()
"""


def test_worker_dies_between_sending_and_recording(conn, url, worker, agent):
    case_id = new_case(conn, demo_cases()[0])
    worker.drain()
    agent.approve(conn, case_id)
    dead = subprocess.run([sys.executable, "-c", CRASH, url], cwd=Path(store.__file__).parents[1], timeout=60)
    assert dead.returncode == 9
    assert len(mails(conn, case_id)) == 1 and store.load(conn, case_id).messages_sent == 0  # sent, not recorded
    worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.WAITING_REPLY and case.messages_sent == 1 and len(mails(conn, case_id)) == 1
    sent = conn.execute("select data from case_events where case_id = %s and type = 'message_sent'", [case_id])
    assert [r["data"]["already_delivered"] for r in sent] == [True]


def test_four_workers_share_the_queue(conn, url, settings):
    ids = [new_case(conn, demo_cases()[n % 4]) for n in range(8)]
    errors = []

    def go():
        w = Worker(url, Agent(settings))
        try:
            while conn_left(url):
                w.run_one()
        except Exception as e:
            errors.append(e)
        finally:
            w.close()

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    for case_id in ids:
        seen = types(conn, case_id)
        assert store.load(conn, case_id).status == Status.AWAITING_APPROVAL
        assert seen.count("approval_requested") == 1 and seen.count("invoice_read") == 1
        assert "step_failed" not in seen


def conn_left(url):
    with db.connect(url) as c:
        return c.execute("select count(*) as n from jobs").fetchone()["n"]


class ClosuresDown(CaseSources):
    def fetch(self, conn, case_id, tool):
        if tool == "get_terminal_closures":
            raise SourceDown("HTTP 503")
        return super().fetch(conn, case_id, tool)


def test_source_down_lowers_the_claim(conn, url, settings):
    case_id = new_case(conn, demo_cases()[0])
    w = Worker(url, Agent(settings, sources=ClosuresDown()))
    w.drain()
    w.close()
    case = store.load(conn, case_id)
    assert case.status == Status.AWAITING_APPROVAL and "source_down" in types(conn, case_id)
    assert (case.audit.contested, case.audit.accepted, case.audit.open) == (D(260), D(0), D(2520))
    assert "closed" not in case.draft.body()


class Liar(OfflineProvider):
    """Adds a false sentence to the draft: always, or only the first time."""

    def __init__(self, times):
        self.times = times

    def _draft(self, p):
        out = super()._draft(p)
        if self.times > 0:
            self.times -= 1
            out["sentences"].insert(1, {"text": "The terminal was closed on 15 Nov 2026.", "facts": ["TRM.2026-11-11"]})
        return out


@pytest.mark.parametrize(("times", "held"), [(1, False), (9, True)])
def test_false_claim_is_repaired_once_or_held(conn, url, settings, times, held):
    case_id = new_case(conn, demo_cases()[0])
    w = Worker(url, Agent(settings, router=Router(settings, providers={"offline": Liar(times)})))
    w.drain()
    w.close()
    case = store.load(conn, case_id)
    assert (case.hold is not None) == held
    if held:
        assert case.hold.kind == "human_review" and case.draft is None and case.status == Status.DECIDED
    else:
        assert "15 Nov" not in case.draft.body()


def test_budget_pauses_the_case_and_resume_continues(conn, url):
    case_id = new_case(conn, demo_cases()[1])
    broke = Worker(url, Agent(Settings(database_url=url, total_daily_usd=D(0))))
    broke.drain()
    broke.close()
    case = store.load(conn, case_id)
    assert case.hold.kind == "paused" and "budget" in case.hold.reason and case.status == Status.RECEIVED
    agent = Agent(Settings(database_url=url))
    agent.resume(conn, case_id)
    w = Worker(url, agent)
    w.drain()
    w.close()
    assert store.load(conn, case_id).status == Status.AWAITING_APPROVAL


def test_a_step_that_keeps_failing_goes_to_a_person(conn, worker):
    case_id = new_case(conn, demo_cases()[0])
    conn.execute("update documents set body = 'not a pdf' where case_id = %s", [case_id])
    worker.drain()
    assert store.load(conn, case_id).hold.kind == "human_review"
    assert types(conn, case_id).count("step_failed") == 3


def test_the_answer_key_is_never_stored(conn, worker):
    scenario = demo_cases()[0]
    case_id = new_case(conn, scenario)
    rows = conn.execute("select data from case_events where case_id = %s", [case_id]).fetchall()
    assert "truth" not in json.dumps([r["data"] for r in rows])
    assert store.load(conn, case_id) != Case(id=case_id)
    worker.drain()
