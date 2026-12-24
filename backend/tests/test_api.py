"""The API with a real worker process beside it."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def live(url):
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    worker = subprocess.Popen([sys.executable, "-m", "lfd.worker"], cwd=Path(__file__).parents[1])
    from lfd.api import app

    with TestClient(app) as client:
        yield client
    worker.terminate()
    worker.wait(10)
    if old is None:
        del os.environ["DATABASE_URL"]
    else:
        os.environ["DATABASE_URL"] = old


def wait_for(client, case_id, *status):
    for _ in range(150):
        view = client.get(f"/api/cases/{case_id}").json()
        if view["status"] in status or view["hold"]:
            return view
        time.sleep(0.2)
    raise AssertionError(f"still {view['status']}: {view['log'][-3:]}")


def test_a_whole_dialogue_over_http(live):
    assert live.get("/api/scenarios").json()["offline"] is True
    case_id = live.post("/api/cases", json={"scenario": "demo-1"}).json()["id"]
    view = wait_for(live, case_id, "AWAITING_APPROVAL")
    assert view["amounts"]["contested"] == "1040.00" and view["draft"]["sentences"]
    assert len(view["days"]) >= 12 and view["facts"]["INV1.total_due"]["source"]["box"]
    assert "genuine" not in json.dumps(view["facts"])  # the source's own notes stay out of the view
    live.post(f"/api/cases/{case_id}/approve")
    view = wait_for(live, case_id, "WAITING_REPLY")
    assert view["timer"]["kind"] == "reply_late" and len(view["suggested"]) == 4
    live.post(f"/api/cases/{case_id}/reply", json={"text": "See terminal gate log TG-4471."})
    view = wait_for(live, case_id, "AWAITING_APPROVAL")
    assert view["amounts"]["contested"] == "780.00"
    assert view["messages"][-1]["change"]["because"] == ["DOC.TG-4471"]
    assert live.post(f"/api/cases/{case_id}/reply", json={"text": "hello"}).status_code == 409


def test_stream_sends_the_view(live):
    case_id = live.post("/api/cases", json={"scenario": "demo-3"}).json()["id"]
    view = wait_for(live, case_id, "AWAITING_APPROVAL")
    import lfd.api

    lfd.api.STREAM_SECONDS = 1
    with live.stream("GET", f"/api/cases/{case_id}/stream") as r:
        body = "".join(r.iter_text())
    data = next(row for row in body.splitlines() if row.startswith("data: "))
    assert json.loads(data[6:]) == view and view["decision"] == "pay"


def test_one_visitor_cannot_see_another(live):
    case_id = live.post("/api/cases", json={"scenario": "demo-2"}).json()["id"]
    wait_for(live, case_id, "AWAITING_APPROVAL")
    mine = dict(live.cookies)
    live.cookies.clear()
    for path in ("", "/stream", "/documents/invoice.pdf"):
        assert live.get(f"/api/cases/{case_id}{path}").status_code == 404
    assert live.post(f"/api/cases/{case_id}/approve").status_code == 404
    live.cookies.update(mine)


def test_document_as_image_and_unknown_names(live):
    case_id = live.post("/api/cases", json={"scenario": "demo-2"}).json()["id"]
    got = live.get(f"/api/cases/{case_id}/documents/invoice.pdf?as_image=true")
    assert got.headers["content-type"] == "image/png" and got.content[:4] == b"\x89PNG"
    assert live.get(f"/api/cases/{case_id}/documents/secret").status_code == 404
    assert live.post("/api/cases", json={"scenario": "nope"}).status_code == 404
    assert live.get("/..%2f..%2fREADME.md").status_code in (200, 404, 503)
    assert "Last Free Day" not in live.get("/..%2f..%2fbackend%2fpyproject.toml").text


def test_a_used_up_budget_offers_the_recorded_run(live, conn):
    case_id = live.post("/api/cases", json={"scenario": "demo-2"}).json()["id"]
    assert live.get("/api/scenarios").json()["limit_reached"] is False
    conn.execute("""insert into model_usage (case_id, visitor_id, task, model, input_tokens, output_tokens, cost_usd)
                    select id, visitor_id, 'draft', 'test', 0, 0, 99 from cases where id = %s""", [case_id])
    home = live.get("/api/scenarios").json()
    assert home["limit_reached"] is True and home["recorded"] is True
    run = live.get("/api/recorded").json()
    assert run["frames"][-1]["view"]["status"] == "CLOSED" and not run["frames"][-1]["view"]["offline"]
    assert live.get("/api/recorded/invoice.pdf?as_image=true").content[:4] == b"\x89PNG"
