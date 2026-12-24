# Last Free Day

An agent that contests wrong container late fees, and keeps contesting them until the case is closed.

**Status, 24 December 2026:** a case runs in the browser from the invoice PDF to its end. You approve the first
message, then play the carrier. So far this is proven only with the offline stand-in, not with a real model, because
no key is connected yet. The failure lab and the evaluation are not built, and nothing is deployed. See
[docs/PLAN.md](docs/PLAN.md).

This is not legal advice. All companies, containers and invoices are synthetic.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Node 22 or later.

    cd frontend && npm ci && npm run build
    cd ../backend && uv run python -m lfd.dev

Open http://127.0.0.1:8000. This starts a private Postgres, the web server and a worker.

## Run the tests

    cd backend
    uv run pytest

The tests start their own Postgres. To run one demo case and print its event log, set `DATABASE_URL` to any
Postgres database:

    uv run python -m lfd.run_case demo-1 --approve

By default this uses an offline stand-in that is not a language model. For a real model, copy `.env.example` to
`.env`, fill it in, and add `--env-file ../.env` after `uv run`.

Write the sample cases to a folder, with the answer key in `answer_key.json`:

    uv run python -m lfd.generator out --seeds 2

## Credits

Python, Pydantic, Postgres, psycopg, ReportLab, pdfplumber, pypdfium2, RapidOCR, Pillow, the Anthropic SDK, HTTPX,
pgserver, pytest, FastAPI, Uvicorn, React, Vite, Tailwind CSS, TypeScript and the Archivo typeface (SIL Open Font
License). The full list will follow with the finished build. AI coding tools (Claude Code) were used to write this project.
