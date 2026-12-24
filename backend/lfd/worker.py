"""The worker process: takes a job under a row lock and moves that case one step.

The lock is held by an open transaction for as long as the step runs. If the process dies, Postgres drops
the connection, the lock goes with it, and the next worker finds the job still there.
"""

from __future__ import annotations

import logging
import time

import psycopg

from . import config, db, store
from .agent import Agent
from .store import Conflict

log = logging.getLogger("lfd.worker")


class Worker:
    def __init__(self, url: str, agent: Agent):
        self.locks = db.connect(url)  # holds the job lock
        self.work = db.connect(url)  # writes the results
        self.agent = agent

    def close(self) -> None:
        self.locks.close()
        self.work.close()

    def run_one(self) -> bool:
        """Runs one ready job. False when there is none that this worker can take."""
        ready = self.locks.execute(
            "select id, case_id from jobs where run_after <= now() order by run_after, id limit 20").fetchall()
        for job in ready:
            with self.locks.transaction():
                # The first lock keeps two jobs of one case apart, the second claims this job.
                one = self.locks.execute(
                    "select pg_try_advisory_xact_lock(hashtextextended(%s, 0)) as ok", [job["case_id"]]).fetchone()
                if not one["ok"] or not self.locks.execute(
                        "select 1 from jobs where id = %s for update skip locked", [job["id"]]).fetchone():
                    continue
                self._step(job["case_id"])
                self.locks.execute("delete from jobs where id = %s", [job["id"]])
                return True
        return False

    def _step(self, case_id: str) -> None:
        try:
            self.agent.advance(self.work, case_id)
        except Conflict:
            log.info("case %s changed during the step, running it again", case_id)
            self.work.execute("insert into jobs (case_id) values (%s)", [case_id])
        except psycopg.OperationalError:
            raise  # the database is gone: die, and let the job lock go with the connection
        except Exception as error:
            log.exception("step failed for case %s", case_id)
            self.agent.record_failure(self.work, case_id, error)

    def fire_timers(self) -> int:
        """The deadline check. Any worker may run it: a timer is claimed by one update."""
        return store.fire_due_timers(self.work)

    def drain(self, limit: int = 200) -> int:
        """Runs until nothing is ready. For tests and scripts."""
        for n in range(limit):
            if not self.run_one() and not self.fire_timers():
                return n
        raise RuntimeError("the queue does not empty")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = config.load()
    db.init(settings.database_url)
    worker = Worker(settings.database_url, Agent(settings))
    log.info("worker ready")
    last_check = 0.0
    while True:
        if time.monotonic() - last_check > 2:
            worker.fire_timers()
            last_check = time.monotonic()
        if not worker.run_one():
            time.sleep(0.3)


if __name__ == "__main__":
    main()
