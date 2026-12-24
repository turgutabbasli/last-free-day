"""The failure lab: each staged fault is met by the ordinary recovery code."""

import subprocess
import sys
import time
from decimal import Decimal as D
from pathlib import Path

import pytest

import lfd.agent
import lfd.record
from lfd import store
from lfd.agent import Agent
from lfd.config import Settings
from lfd.generator.demo import demo_cases
from lfd.models.router import Router
from lfd.serve import WorkerKeeper
from lfd.state import Status
from lfd.view import case_view
from lfd.worker import Worker


@pytest.fixture
def lab(conn, url):
    """Opens case 1 with a fault and runs it on a worker with a main and a fallback model that never really sleeps."""
    settings = Settings(database_url=url, fallback_model="offline:second")
    agent = Agent(settings, router=Router(settings, sleep=lambda s: None))
    worker = Worker(url, agent)

    def open_(fault):
        case_id = store.create_case(conn, store.create_visitor(conn), demo_cases()[0], fault=fault)
        worker.drain()
        return case_id

    open_.agent, open_.worker = agent, worker
    yield open_
    worker.close()


def log(conn, case_id):
    return [e["text"] for e in case_view(conn, case_id)["log"] if e["trouble"]]


def test_rate_limit_pauses_then_the_fallback_model_takes_over(conn, lab):
    case_id = lab("rate_limit")
    case = store.load(conn, case_id)
    assert case.hold.kind == "paused" and case.hold.retry_at and case.status == Status.GATHERING_EVIDENCE
    lab.agent.resume(conn, case_id)
    lab.worker.drain()
    case = store.load(conn, case_id)
    assert case.status == Status.AWAITING_APPROVAL and case.audit.contested == D(1040) and case.fault is None
    lines = log(conn, case_id)
    assert sum("stand-in is rate limited, try" in x for x in lines) == 6  # three tries before the pause, three after
    assert sum("second is rate limited, try" in x for x in lines) == 3
    assert lab.agent.router.resting == {}  # other visitors keep the main model


def test_a_pause_ends_by_itself(conn, lab, monkeypatch):
    monkeypatch.setattr(lfd.agent, "PAUSE_MINUTES", (0,))
    case_id = lab("rate_limit")
    assert store.load(conn, case_id).status == Status.AWAITING_APPROVAL
    assert "Resumed by the worker" in log(conn, case_id)


def test_a_pause_does_not_end_early(conn, lab):
    case_id = lab("rate_limit")
    conn.execute("insert into jobs (case_id) values (%s)", [case_id])
    lab.worker.drain()
    assert store.load(conn, case_id).hold.kind == "paused"


def test_broken_output_gets_one_repair_and_then_a_person(conn, lab):
    case_id = lab("bad_output")
    case = store.load(conn, case_id)
    assert case.hold.kind == "human_review" and case.hold.retry_at is None and case.draft is None
    assert sum(x.startswith("Model answer rejected") for x in log(conn, case_id)) == 2
    lab.agent.resume(conn, case_id)
    lab.worker.drain()
    assert store.load(conn, case_id).status == Status.AWAITING_APPROVAL


def test_source_down_lowers_the_claim(conn, lab):
    case_id = lab("source_down")
    case = store.load(conn, case_id)
    assert case.status == Status.AWAITING_APPROVAL and case.audit.contested == D(260) and case.audit.open == D(2520)
    assert any("get_terminal_closures is down" in x for x in log(conn, case_id))


def test_crash_and_recovery_with_the_real_supervisor(conn, url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.chdir(Path(store.__file__).parents[1])
    case_id = store.create_case(conn, store.create_visitor(conn), demo_cases()[0], fault="crash")
    keeper = WorkerKeeper()
    keeper.start()
    try:
        wait(conn, case_id, Status.AWAITING_APPROVAL)
        Agent(Settings(database_url=url)).approve(conn, case_id)
        wait(conn, case_id, Status.WAITING_REPLY)
    finally:
        keeper.stop()
    events = {r["type"]: r["data"] for r in conn.execute(
        "select type, data from case_events where case_id = %s order by seq", [case_id])}
    assert events["message_sent"]["already_delivered"] is True
    assert events["message_sent"]["worker"] != events["fault_fired"]["worker"]
    assert conn.execute("select count(*) as n from mailbox where case_id = %s", [case_id]).fetchone()["n"] == 1
    assert "It went out once" in log(conn, case_id)[-1]


def wait(conn, case_id, status):
    for _ in range(200):
        if store.load(conn, case_id).status == status:
            return
        time.sleep(0.1)
    raise AssertionError(f"still {store.load(conn, case_id).status}")


def test_a_fault_kills_only_a_process_that_sends(url, conn):
    """The web server also has an agent. Approving a case with the crash fault must not end it."""
    code = ("import sys; from lfd import db, store; from lfd.agent import Agent; from lfd.config import Settings\n"
            "from lfd.generator.demo import demo_cases; from lfd.worker import Worker\n"
            "u = sys.argv[1]; c = db.connect(u); a = Agent(Settings(database_url=u)); w = Worker(u, a)\n"
            "i = store.create_case(c, store.create_visitor(c), demo_cases()[0], fault='crash'); w.drain()\n"
            "a.approve(c, i); print('alive', flush=True); w.drain(); print('never')")
    done = subprocess.run([sys.executable, "-c", code, url], cwd=Path(store.__file__).parents[1], timeout=60,
                          capture_output=True, text=True)
    assert done.returncode == 9 and done.stdout.strip() == "alive"


def test_a_recording_is_made_only_with_a_real_model(url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("LFD_MAIN_MODEL", raising=False)
    with pytest.raises(SystemExit, match="real model"):
        lfd.record.main()


def test_the_recorder_plays_the_whole_case(url):
    run = lfd.record.record(Settings(database_url=url))
    assert run["frames"][0]["view"]["amounts"]["contested"] == "1040.00"
    last = run["frames"][-1]["view"]
    assert last["status"] == "CLOSED" and last["settlement"]["credit"] == "780.00"
