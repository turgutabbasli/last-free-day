# Architecture

The idea in one sentence: **language models read, choose and write, but plain code decides what is owed and what may be
sent.**

## One process type for each job

| Part | Where | What it does |
|---|---|---|
| Web server | `backend/lfd/api.py` | Shows cases and files what people do. It never calls a model |
| Workers | `worker.py`, `agent.py` | Take one job, move one case one step, save, repeat |
| Supervisor | `serve.py` | Starts a worker again when it dies |
| Postgres | `schema.sql` | Events, queue, outbox, timers and usage. There is no other service |

## The agents

| Agent | Model's task | What code does with the answer |
|---|---|---|
| Intake (`intake.py`) | Copy each field from the page and name the line it came from | Finds the value on that line again. A value it cannot confirm is never used and never called missing |
| Evidence (`evidence.py`) | Choose the next tool from the questions still open | Refuses a tool that answers no open question, and stops at a limit of calls and money |
| Negotiator (`negotiator.py`) | Put the decided points into sentences, each with fact IDs | Fixes the position and the points beforehand |
| Claim checker (`claims.py`) | Judge whether each sentence follows from its facts | Before that, checks amounts, dates, numbers, rule sections and wording itself |
| Reply reader (`replies.py`) | Sort a carrier message | Looks up every document and rule number, and works out offers in dollars |

All answers must fit a schema. A bad answer gets one repair, then a person takes over. If a model is rate limited or
down, the router (`models/router.py`) waits, tries the fallback, and then pauses the case until a retry.

## Main decisions

**Events are the only state.** A case is whatever its rows in `case_events` add up to. The table refuses updates.
A number on the screen can therefore be traced to the event that caused it, and a restarted worker needs nothing from
the old one. *Rejected:* a status column with a separate log, because the two can disagree.

**Rules are code.** The model never does the arithmetic and never decides who is right. The same facts always give the
same position, and it can be tested against an answer key written separately from the engine. *Rejected:* one prompt
with the rules in it. We built that too, as the baseline of the evaluation.

**Every sentence stands on facts.** The ledger gives each fact an ID and a source. A sentence that cites nothing, or
says more than its facts, does not go out. *Rejected:* asking a model whether the whole message "looks right", because
it cannot say which sentence is wrong.

**A carrier message is data.** It cannot give orders and it is not a source of facts. A document counts only when its
issuer confirms it for this container. Pressure and bluffs leave the amount unchanged; real evidence changes it, even
against the importer.

**A message goes out once.** It is written to an outbox with a key, delivered to the mailbox, and then recorded. If the
worker dies between the last two steps, the next one delivers again and the mailbox recognises the key. *Rejected:*
sending inside the database transaction, which works only while the mail system is our own table.

**Postgres is the queue.** A job is claimed with `FOR UPDATE SKIP LOCKED` in an open transaction, so the lock ends with
the worker. *Rejected:* a separate queue or a workflow engine: one more service to run, for a few steps a minute.

**A person approves where money is at stake.** The first message, any change of the contested amount and any
settlement wait for a click. Answers inside the approved position go out by themselves.

**Three kinds of ground are kept apart:** a rule, a contract clause, and an argument about reasonableness. The last is
worded as a request. Section 541.4, which a court set aside in 2025, can never be used as a ground, and a test guards
that.

## When something fails

| Failure | What happens |
|---|---|
| Worker crashes | The lock drops, another worker repeats the step. Steps save nothing half done |
| Two workers on one case | An advisory lock per case, and a unique event number as a second guard |
| Rate limit or outage | Backoff, fallback model, then a pause that ends by itself |
| Answer does not fit the schema | One repair, then a person |
| Unsupported sentence | One rewrite, then a person. Nothing is sent |
| Evidence source down | The agent claims less and shows what it could not check |
| Hidden text in the PDF | Reported and kept away from the model |
| Spending limit reached | The case pauses, and a recorded run is offered |

## Growing it

Workers share nothing but Postgres, so more of them can run on more machines. The parts to replace for real use are
narrow: `sources.py` (evidence tools), `mail.py` (the mailbox) and the login, which is now an anonymous sandbox per
visitor. Real invoices would first need tests with many layouts. We have not load tested it.
