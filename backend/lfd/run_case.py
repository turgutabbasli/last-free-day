"""Runs one demo case from PDF to a sent message and prints its log.

python -m lfd.run_case [demo-1 ... demo-4] [--approve]
"""

from __future__ import annotations

import argparse

from . import config, db, store
from .agent import Agent
from .generator.demo import demo_cases
from .state import Status
from .worker import Worker

QUIET = {"facts", "record", "audit", "invoice", "draft", "sentences"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", nargs="?", default="demo-1")
    parser.add_argument("--approve", action="store_true", help="approve the message or the payment advice")
    args = parser.parse_args()
    settings = config.load()
    db.init(settings.database_url)
    agent = Agent(settings)
    worker = Worker(settings.database_url, agent)
    conn = db.connect(settings.database_url)
    scenario = next(s for s in demo_cases() if s.id == args.case)
    case_id = store.create_case(conn, store.create_visitor(conn), scenario)
    worker.drain()
    case = store.load(conn, case_id)
    if args.approve and case.status == Status.AWAITING_APPROVAL:
        agent.approve(conn, case_id)
        worker.drain()
        case = store.load(conn, case_id)
    for row in conn.execute("select seq, type, data from case_events where case_id = %s order by seq", [case_id]):
        shown = {k: v for k, v in row["data"].items() if k not in QUIET}
        print(f"{row['seq']:>3}  {row['type']:<20} {shown}")
    if case.audit is None:
        raise SystemExit(f"\nStopped in {case.status}: {case.hold.reason if case.hold else 'no audit yet'}")
    print(f"\n{case.status}  decision={case.audit.decision}  billed={case.audit.billed} "
          f"contested={case.audit.contested} accepted={case.audit.accepted} cost=${case.cost_usd}")
    if case.offline_model:
        print("Made with the offline stand-in, not with a language model.")
    for mail in conn.execute("select subject, body from mailbox where case_id = %s", [case_id]):
        print(f"\nSubject: {mail['subject']}\n\n{mail['body']}")
    worker.close()
    conn.close()


if __name__ == "__main__":
    main()
