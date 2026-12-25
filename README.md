# Last Free Day

An agent that contests wrong container late fees, and keeps contesting them until the case is closed.

When an import container stays at the port past its free days, the shipping line bills the importer for every extra
day. These invoices can be wrong: days billed while the terminal was closed, a wrong rate, a missing item that the law
requires, or an invoice sent too late. A small importer often has no time to check them and argue. Last Free Day reads
the invoice, collects the evidence, works out what is really owed, writes to the carrier and handles the answers.

**Try it:** open https://last-free-day-production.up.railway.app, press "Play the carrier", approve the agent's first message, then answer as the shipping line. Bluff,
threaten, offer a discount, or send a real document. Only verified evidence changes the agent's position.

This is not legal advice. All companies, containers and invoices are synthetic, and no real email is sent.

## How it works

```mermaid
flowchart LR
    PDF[Invoice PDF] --> Intake["Intake agent<br/>reads the page"]
    Intake --> Confirm{{"Code confirms every<br/>value on the page"}}
    Confirm --> Rules{{"Rule engine<br/>46 CFR 541 and contract"}}
    Rules -- open question --> Evidence["Evidence agent<br/>picks a tool"]
    Evidence --> Tools[("Contract, terminal,<br/>container, holidays, messages")]
    Tools --> Rules
    Rules -- position --> Writer["Negotiator<br/>writes the message"]
    Writer --> Check{{"Claim checker<br/>code, then a second model call"}}
    Check -- unsupported --> Writer
    Check -- first message or changed amount --> Person((Person approves))
    Check -- inside approved position --> Outbox[Outbox]
    Person --> Outbox
    Outbox --> Carrier((Carrier))
    Carrier --> Reply["Reply reader<br/>message is data"]
    Reply --> Verify{{"Code verifies<br/>documents and offers"}}
    Verify --> Rules
```

Square boxes use a language model. Six-sided boxes are plain code. Models read, choose and write; code decides what
is owed and what may be sent.

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> EXTRACTED
    EXTRACTED --> AUDITED
    AUDITED --> GATHERING_EVIDENCE
    AUDITED --> DECIDED: nothing left to ask
    GATHERING_EVIDENCE --> DECIDED
    DECIDED --> AWAITING_APPROVAL
    DECIDED --> SENT: inside the approved position
    AWAITING_APPROVAL --> SENT
    AWAITING_APPROVAL --> DECIDED: offer declined
    AWAITING_APPROVAL --> CLOSED: advice to pay
    SENT --> WAITING_REPLY
    SENT --> CLOSED: settled
    WAITING_REPLY --> REPLY_REVIEW: carrier answers
    WAITING_REPLY --> DECIDED: deadline passes
    REPLY_REVIEW --> GATHERING_EVIDENCE
    REPLY_REVIEW --> DECIDED
    REPLY_REVIEW --> CLOSED
    CLOSED --> [*]
```

"Paused" and "needs a person" are holds on top of a state, so a case goes on exactly where it stopped. The main
decisions, and what we rejected, are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Node 22 or later.

    make run

Without `make`, for example on Windows:

    cd frontend
    npm ci
    npm run build
    cd ../backend
    uv run python -m lfd.dev

Open http://127.0.0.1:8000. This starts a private Postgres, the web server and three workers.

By default the app uses an offline stand-in that is not a language model, and says so. For a real model, copy
`.env.example` to `.env`, fill it in, leave out `DATABASE_URL`, and add `--env-file ../.env` after `uv run`
(`make run` does that by itself). Claude models and any endpoint in the OpenAI format work. We test with Google's
Gemini Flash-Lite models. On its free tier Google allowed us 500 requests a day for each of them, may use what is sent
to improve its products, and asks for the paid tier when an app serves people in the EEA, Switzerland or the UK.

To host it, build the `Dockerfile` and set `DATABASE_URL` and the model settings. It needs a host that keeps a process
running, because the workers also watch the deadlines. `LFD_WORKERS=2` suits a small machine: the live app runs that way on Railway, in
about 500 MB of memory.

Other commands, in `backend`:

    uv run pytest                                  # starts its own Postgres
    uv run python -m lfd.generator out --seeds 2   # sample invoices with an answer key

## Results

`make eval` (or `uv run --env-file ../.env python -m lfd.evaluate` in `backend`) runs 40 generated cases through the
agent, and the same cases through one single prompt with the same model. The prompt gets the same page and all records
at once, which the agent has to ask for one by one. Every case is on the `/results` page, mistakes included.

<!-- results:start -->
All cases (40):

| | Agent | One prompt |
|---|---|---|
| Correct decision | 40 of 40 | 35 of 40 |
| Exact contested amount | 40 of 40 | 32 of 40 |
| Handed to a person | 0 | 0 |
| Mean error in the contested amount | $0.00 | $161.75 |
| Messages with a false statement | 0 | 2 |
| Valid charges wrongly disputed | 0 of 8 | 0 of 8 |
| Mean cost per case, list price | $0.0080 | $0.0021 |
| Mean model time per case | 14.5 s | 3.6 s |
| Mean model calls per case | 6.5 | 1.0 |

Difficult cases only (22):

| | Agent | One prompt |
|---|---|---|
| Correct decision | 22 of 22 | 20 of 22 |
| Exact contested amount | 22 of 22 | 18 of 22 |
| Handed to a person | 0 | 0 |
| Mean error in the contested amount | $0.00 | $31.14 |
| Messages with a false statement | 0 | 0 |
| Valid charges wrongly disputed | 0 of 6 | 0 of 6 |
| Mean cost per case, list price | $0.0083 | $0.0021 |
| Mean model time per case | 14.1 s | 3.6 s |
| Mean model calls per case | 7.0 | 1.0 |
<!-- results:end -->

The single prompt is about four times cheaper and faster, and it handled most difficult cases, including the scans, the
hidden instructions and the carrier's evidence. Its mistakes were a late invoice, missing required items, pickups near
midnight UTC, and arithmetic.

What the numbers do not show: all cases are synthetic. The rule engine was built and tested on the same kinds of cases
with other seeds, so right amounts were expected from the agent; the run mostly tests its reading, evidence and writing.
False statements are found by code that compares amounts, dates, numbers, rules and common claims with the
case; it can miss a subtle one. Each case ran once, in two
sessions because of the free quota. Model time leaves out waiting for rate limits.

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

## Limitations

- All data is synthetic, and every generated invoice has the same layout. Real invoices vary much more.
- The app opens prepared cases only. A visitor cannot upload an invoice.
- The evidence tools read prepared records, not real terminal or carrier systems.
- It covers US import containers under 46 CFR Part 541, not exports, chassis fees or other countries.
- Whether a closed terminal makes a charge unreasonable (46 CFR 545.5) is an argument, not an automatic win. The app
  says so.
- The claim checker compares sentences with facts. Unusual wording can still get past it, so a person approves the
  first message and every change of the amount.

## Credits

**Backend:** Python, FastAPI, Uvicorn, Pydantic, Psycopg, PostgreSQL, pdfplumber, pypdfium2, RapidOCR, Pillow, NumPy,
ReportLab, HTTPX, the Anthropic SDK, python-multipart, tzdata. **Development:** uv, pgserver, pytest, Hypothesis, Ruff.
**Frontend:** React, Vite, Tailwind CSS, TypeScript, and the Archivo typeface through Fontsource (SIL Open Font
License). **Models:** Google Gemini 3.5 Flash-Lite and 3.1 Flash-Lite. **Regulation text:** checked against the
[Cornell LII copy of 46 CFR](https://www.law.cornell.edu/cfr/text/46/part-541). No starter template was used.

**Demo video:** edited with HyperFrames and FFmpeg. Voice: ElevenLabs (elevenlabs.io). Music: Aylex, Evolution
(freetouse.com). Sound effects: Pixabay.

**AI tools:** Claude Code was used to write the code, the tests and these documents, and to record and edit the demo
video. The voice in the video is generated.

MIT licence, see [LICENSE](LICENSE).
