"""Plays demo case 1 with the configured model and saves what a visitor would have seen, step by step.

    python -m lfd.record          writes lfd/recorded.json

The app shows the file, labelled "Recorded run", when the model budget is used up. It holds nothing that this
script did not get from the running agent.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import config, db, store
from .agent import Agent
from .generator.demo import demo_cases
from .generator.pdf import invoice_pdf
from .state import Status
from .view import case_view
from .worker import Worker

FILE = Path(__file__).parent / "recorded.json"


@lru_cache(maxsize=1)
def recording() -> dict[str, Any] | None:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else None


@lru_cache(maxsize=1)
def recorded_invoice() -> bytes:
    return invoice_pdf(demo_cases()[0].printed)


def record(settings: config.Settings) -> dict[str, Any]:
    scenario = demo_cases()[0]
    agent = Agent(settings)
    worker = Worker(settings.database_url, agent)
    frames: list[dict[str, Any]] = []
    with db.connect(settings.database_url) as conn:
        case_id = store.create_case(conn, store.create_visitor(conn), scenario)

        def run(caption: str) -> Status:
            worker.drain()
            case = store.load(conn, case_id)
            if case.hold:
                raise SystemExit(f"The run stopped, nothing is saved: {case.hold.reason}")
            frames.append({"caption": caption, "view": case_view(conn, case_id)})
            print(f"{caption}: {case.status}", flush=True)
            return case.status

        def approve_all(status: Status) -> Status:
            while status == Status.AWAITING_APPROVAL:
                agent.approve(conn, case_id)
                status = run("A person approved")
            return status

        approve_all(run("The agent read the invoice and wrote its first message"))
        for says in scenario.suggested:
            agent.receive_reply(conn, case_id, says.text, [])
            approve_all(run(f"The carrier played: {says.label}"))
        agent.receive_reply(conn, case_id, "We agree. We will credit the contested amount in full.", [])
        if approve_all(run("The carrier agreed")) != Status.CLOSED:
            raise SystemExit("The case did not close, nothing is saved.")
    worker.close()
    models = sorted({e["data"]["model"] for e in _calls(settings, case_id)})
    return {"recorded_on": date.today().isoformat(), "models": models, "frames": frames}


def _calls(settings: config.Settings, case_id: str) -> list[dict[str, Any]]:
    with db.connect(settings.database_url) as conn:
        return conn.execute("select data from case_events where case_id = %s and type = 'model_called'",
                            [case_id]).fetchall()


def main() -> None:
    settings = config.load()
    if settings.main_model.startswith("offline:"):
        sys.exit("A recording is made with a real model. Set LFD_MAIN_MODEL first.")
    db.init(settings.database_url)
    FILE.write_text(json.dumps(record(settings), separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"saved {FILE}")


if __name__ == "__main__":
    main()
