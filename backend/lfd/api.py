"""The web API. It reads cases, files what people do, and leaves every other step to the worker."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from . import config, db, store
from .agent import Agent, NotAllowed
from .generator.demo import demo_cases
from .lab import Fault
from .reading import page_png
from .record import recorded_invoice, recording
from .view import case_view

COOKIE = "lfd_visitor"
CASES_PER_DAY = 30
OPEN_CASES_PER_DAY = 2000  # for all visitors together, so that a script cannot fill the disk
STREAM_SECONDS = 600
RESULTS = Path(__file__).parent / "results.json"  # written by lfd.evaluate
DIST = Path(os.environ.get("LFD_DIST") or Path(__file__).parents[2] / "frontend" / "dist")
log = logging.getLogger("lfd.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = config.load()
    await run_in_threadpool(db.init, settings.database_url)
    app.state.settings = settings
    app.state.agent = Agent(settings)
    app.state.pool = ConnectionPool(settings.database_url, min_size=1, max_size=8,
                                    kwargs={"autocommit": True, "row_factory": dict_row}, open=True)
    yield
    app.state.pool.close()


app = FastAPI(title="Last Free Day", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


def get_conn(request: Request):
    with request.app.state.pool.connection() as conn:
        yield conn


Conn = Annotated[db.Conn, Depends(get_conn)]
Visitor = Annotated[str | None, Cookie(alias=COOKIE)]


def own_case(conn: Conn, case_id: str, visitor: Visitor = None) -> str:
    """Each visitor sees only their own cases. Someone else's case looks like one that does not exist."""
    row = conn.execute("select 1 from cases where id = %s and visitor_id = %s", [case_id, visitor or ""]).fetchone()
    if row is None:
        raise HTTPException(404, "There is no such case.")
    return case_id


OwnCase = Annotated[str, Depends(own_case)]


class NewCase(BaseModel):
    scenario: str
    fault: Fault | None = None


class CarrierSays(BaseModel):
    text: str
    attachments: list[str] = []


class Switch(BaseModel):
    on: bool


@app.get("/api/health")
def health(conn: Conn) -> dict[str, Any]:
    conn.execute("select 1")
    return {"ok": True}


@app.get("/api/scenarios")
def scenarios(request: Request, conn: Conn, visitor: Visitor = None) -> dict[str, Any]:
    settings = request.app.state.settings
    main = settings.main_model
    total, own = store.spent_today(conn, visitor)
    return {"limit_reached": total >= settings.total_daily_usd or own >= settings.visitor_daily_usd,
            "recorded": recording() is not None,
            "offline": main.startswith("offline:"), "model": main.partition(":")[2], "scenarios": [
        {"id": s.id, "title": s.title, "carrier": s.printed.carrier, "importer": s.printed.importer,
         "billed": f"{s.printed.total:.2f}"} for s in demo_cases()]}


@app.post("/api/cases", status_code=201)
def open_case(body: NewCase, request: Request, response: Response, conn: Conn, visitor: Visitor = None):
    scenario = next((s for s in demo_cases() if s.id == body.scenario), None)
    if scenario is None:
        raise HTTPException(404, "There is no such demo case.")
    known = visitor and conn.execute("select 1 from visitors where id = %s", [visitor]).fetchone()
    if not known:
        visitor = store.create_visitor(conn)
        response.set_cookie(COOKIE, visitor, max_age=30 * 86400, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https")
    row = conn.execute(
        """select count(*) as everyone, count(*) filter (where visitor_id = %s) as own
           from cases where created_at > now() - interval '1 day'""", [visitor]).fetchone()
    if row["own"] >= CASES_PER_DAY or row["everyone"] >= OPEN_CASES_PER_DAY:
        raise HTTPException(429, "The limit for new cases today is reached. Try again tomorrow.")
    return {"id": store.create_case(conn, visitor, scenario, fault=body.fault)}


@app.get("/api/cases/{case_id}")
def read_case(case_id: OwnCase, conn: Conn) -> dict[str, Any]:
    return case_view(conn, case_id)


@app.get("/api/cases/{case_id}/stream")
async def stream(case_id: str, request: Request, visitor: Visitor = None) -> StreamingResponse:
    """Server-sent events: the whole case view each time the event log grows."""
    pool: ConnectionPool = request.app.state.pool

    def look(last: int) -> tuple[int, str | None]:
        with pool.connection() as conn:
            row = conn.execute("select coalesce(max(seq), 0) as n from case_events where case_id = %s", [case_id])
            seq = row.fetchone()["n"]
            return seq, json.dumps(case_view(conn, case_id)) if seq != last else None

    def allowed() -> None:
        with pool.connection() as conn:
            own_case(conn, case_id, visitor)

    await run_in_threadpool(allowed)

    async def send() -> AsyncIterator[str]:
        last, quiet = -1, 0
        for _ in range(int(STREAM_SECONDS / 0.4)):  # the browser reconnects by itself after that
            if await request.is_disconnected():
                return
            last, data = await run_in_threadpool(look, last)
            if data:
                yield f"id: {last}\ndata: {data}\n\n"
                quiet = 0
            elif (quiet := quiet + 1) % 40 == 0:
                yield ": still here\n\n"
            await asyncio.sleep(0.4)

    return StreamingResponse(send(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@lru_cache(maxsize=64)
def _page(pdf: bytes) -> bytes:
    return page_png(pdf, scale=2.0)


@app.get("/api/cases/{case_id}/documents/{name}")
def document(case_id: OwnCase, name: str, conn: Conn, as_image: bool = False) -> Response:
    try:
        pdf = store.document(conn, case_id, name)
    except KeyError:
        raise HTTPException(404, "There is no such document.") from None
    if as_image:
        return Response(_page(pdf), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
    return Response(pdf, media_type="application/pdf")


@app.get("/api/results")
def results() -> FileResponse:
    if not RESULTS.is_file():
        raise HTTPException(404, "The evaluation has not been run yet.")
    return FileResponse(RESULTS, media_type="application/json")


@app.get("/api/recorded")
def recorded() -> dict[str, Any]:
    if (found := recording()) is None:
        raise HTTPException(404, "There is no recorded run yet.")
    return found


@app.get("/api/recorded/invoice.pdf")
def recorded_document(as_image: bool = False) -> Response:
    pdf = recorded_invoice()
    return Response(_page(pdf), media_type="image/png") if as_image else Response(pdf, media_type="application/pdf")


def _do(conn: db.Conn, case_id: str, action: Callable[[], None]) -> dict[str, Any]:
    try:
        action()
    except NotAllowed as e:
        raise HTTPException(409, str(e)) from None
    except store.Conflict:
        raise HTTPException(409, "The case just changed. Look at it again and retry.") from None
    return case_view(conn, case_id)


@app.post("/api/cases/{case_id}/approve")
def approve(case_id: OwnCase, conn: Conn, request: Request):
    return _do(conn, case_id, lambda: request.app.state.agent.approve(conn, case_id))


@app.post("/api/cases/{case_id}/decline")
def decline(case_id: OwnCase, conn: Conn, request: Request):
    return _do(conn, case_id, lambda: request.app.state.agent.decline_offer(conn, case_id))


@app.post("/api/cases/{case_id}/reply")
def reply(case_id: OwnCase, body: CarrierSays, conn: Conn, request: Request):
    return _do(conn, case_id,
               lambda: request.app.state.agent.receive_reply(conn, case_id, body.text, body.attachments))


@app.post("/api/cases/{case_id}/auto")
def auto(case_id: OwnCase, body: Switch, conn: Conn, request: Request):
    return _do(conn, case_id, lambda: request.app.state.agent.set_auto_carrier(conn, case_id, body.on))


@app.post("/api/cases/{case_id}/skip")
def skip(case_id: OwnCase, conn: Conn, request: Request):
    return _do(conn, case_id, lambda: request.app.state.agent.skip_ahead(conn, case_id))


@app.post("/api/cases/{case_id}/resume")
def resume(case_id: OwnCase, conn: Conn, request: Request):
    return _do(conn, case_id, lambda: request.app.state.agent.resume(conn, case_id))


@app.get("/{path:path}", include_in_schema=False)
def site(path: str) -> FileResponse:
    """The built interface. Unknown paths get the page itself, which does its own routing."""
    if path.startswith("api/"):
        raise HTTPException(404, "There is no such address.")
    file = (DIST / path).resolve()
    if path and file.is_file() and file.is_relative_to(DIST.resolve()):
        return FileResponse(file)
    if not (DIST / "index.html").is_file():
        raise HTTPException(503, "The interface is not built yet.")
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
