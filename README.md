# Last Free Day

An agent that contests wrong container late fees, and keeps contesting them until the case is closed.

**Status, 25 December 2026:** a case runs in the browser from the invoice PDF to its end. You approve the first
message, then play the carrier. The four demo cases have also run
with real models (Gemini 3.5 Flash-Lite, with 3.1 Flash-Lite as the fallback). The default is the offline stand-in.
The failure lab works on a local installation. The evaluation is built, and its first full run is not finished: the
free quota ended after 22 of the 40 cases. Nothing is deployed. See [docs/PLAN.md](docs/PLAN.md).

This is not legal advice. All companies, containers and invoices are synthetic.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Node 22 or later.

    cd frontend && npm ci && npm run build
    cd ../backend && uv run python -m lfd.dev

Open http://127.0.0.1:8000. This starts a private Postgres, the web server and three workers (`LFD_WORKERS`).

## Run the tests

    cd backend
    uv run pytest

The tests start their own Postgres. To run one demo case and print its event log, set `DATABASE_URL` to any
Postgres database:

    uv run python -m lfd.run_case demo-1 --approve

By default this uses an offline stand-in that is not a language model. For a real model, copy `.env.example` to
`.env`, fill it in, and add `--env-file ../.env` after `uv run`. Leave `DATABASE_URL` out for `lfd.dev`.

Any endpoint in the OpenAI format works, for example Google's. Its free tier allowed us only 20 requests a day for
`gemini-4-hydrogen`, about two cases, so we test with the Flash-Lite models, which get 500 a day. The evaluation
needs more than that on one day, so it saves each finished case and goes on where it stopped. On the free tier Google may use what is
sent to improve its products, and its terms ask for the paid tier when an app serves people in the EEA, Switzerland or
the United Kingdom.

Write the sample cases to a folder, with the answer key in `answer_key.json`:

    uv run python -m lfd.generator out --seeds 2

## Results

`make eval` (or `uv run --env-file ../.env python -m lfd.evaluate` in `backend`) runs 40 generated cases through the
agent, and the same cases through one single prompt with the same model. The prompt gets the same page and all records
at once, which the agent has to ask for one by one. Every case is on the `/results` page, mistakes included.

<!-- results:start -->
No complete run yet. The table appears here when all 40 cases are done.

<!-- results:end -->

What the numbers do not show: all cases are synthetic, and the people who wrote the generator also wrote the rule
engine. False statements are found by code that compares amounts, dates, numbers, rules and common claims with the
case; it can miss a subtle one. Each case ran once. Model time leaves out waiting for rate limits.

## Failure lab

Four buttons on the first page each open a new case with one staged fault. Only the cause is staged. The recovery is
the ordinary code, and the case shows the log lines that prove it.

| Button | What really happens | What the system does |
|---|---|---|
| Crash the worker | The worker process exits after the mailbox has the message and before the log has it | The supervisor starts a new process. The mailbox recognises the idempotency key, so the message goes out once |
| Rate limit the model | A 429 is raised in place of the provider call: first for every model, then for the main one | Backoff, the fallback model, a pause with its reason, then an automatic retry after a minute |
| Break the model's answer | The second half of the real answers is cut off | Validation fails, one repair is tried, then a person decides. Nothing is sent |
| Take an evidence source down | The terminal closures fail with a 503 | The agent goes on, contests less and shows what it could not check |

With only one model set, the rate limit shows the pause but no fallback. The tests are in `backend/tests/test_lab.py`.

## Limits and the recorded run

Model cost is limited per case, per visitor and per day (see `.env.example`). When a limit is reached, the case pauses
and the app offers a run recorded earlier, labelled "Recorded run". `uv run python -m lfd.record` makes that recording:
it plays demo case 1 with the configured model and saves what the case room showed.

## Credits

Python, Pydantic, Postgres, psycopg, ReportLab, pdfplumber, pypdfium2, RapidOCR, Pillow, the Anthropic SDK, HTTPX,
pgserver, pytest, FastAPI, Uvicorn, React, Vite, Tailwind CSS, TypeScript and the Archivo typeface (SIL Open Font
License). The full list will follow with the finished build. AI coding tools (Claude Code) were used to write this project.
