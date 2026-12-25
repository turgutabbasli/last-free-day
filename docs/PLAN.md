# Plan

## Regulation check (24 December 2026)

eCFR redirects automated readers, so the text was read from the
[Cornell LII copy](https://www.law.cornell.edu/cfr/text/46/part-541). Every point in the brief matches.

| Section | Confirmed |
|---|---|
| 541.4 | Reserved. Set aside by the D.C. Circuit on 23 September 2025, removed at 90 FR 60580 (29 December 2025) |
| 541.5 | Missing required information removes the obligation to pay |
| 541.6 | Items (a) to (e) as listed in the brief. Availability date and port of discharge are import only |
| 541.7(a) | 30 calendar days from the date the charge was last incurred |
| 541.7(b) | An NVOCC counts 30 days from the issuance date of the invoice it received |
| 541.8 | At least 30 days to request relief; the biller must attempt to resolve within 30 days of the request |
| 545.5(c)(2)(i) | Cargo availability is a factor the Commission may consider, not an automatic result |

Our reading, not stated in the text: a corrected invoice is a new issuance, so the 541.7 limit is checked again.

## State machine

`RECEIVED > EXTRACTED > AUDITED > GATHERING_EVIDENCE > DECIDED > AWAITING_APPROVAL > SENT > WAITING_REPLY >
REPLY_REVIEW > CLOSED`

- AUDITED goes straight to DECIDED when no evidence could change the result, for example a late invoice.
- REPLY_REVIEW returns to GATHERING_EVIDENCE when a new question opens, otherwise to DECIDED.
- DECIDED goes to AWAITING_APPROVAL for the first message, any change in the contested amount, and any money
  terms. It goes to SENT directly only when the position is the one already approved.
- "Paused" and "human review" are holds on top of a state, so a case resumes exactly where it stopped.

## Storage

| Table | Purpose |
|---|---|
| `visitors` | One private sandbox per visitor |
| `cases` | Identity and the case clock. No status column: status comes from the events |
| `case_events` | Append-only, unique on (`case_id`, `seq`). A trigger refuses updates. The source of truth |
| `outbox` | Every side effect, with a unique idempotency key |
| `mailbox` | The in-app mail system. It ignores a key it has already delivered |
| `jobs` | Work queue, claimed with `FOR UPDATE SKIP LOCKED`. The lock dies with the worker |
| `timers` | Reply and deadline alarms on the case clock |
| `documents`, `source_records` | PDFs and what the evidence sources know |
| `model_usage` | Tokens and cost per visitor and day, for the limits |

## How the main claims are kept true

- **Facts.** Every fact has an ID, a source and a status. The position is a function of the active facts only.
- **Carrier messages are data.** The model classifies a message. It cannot change the position; only a verified
  document or a corrected invoice can.
- **Evidence versus pressure.** A carrier document counts after its reference number is checked with the
  terminal. A claim without one gets a request for the document.
- **Sending once.** The message is delivered with its idempotency key, then recorded. After a crash between the
  two, the retry is recognised by the mailbox.

## Choices different from the brief

- A sixth reply class, "acceptance", because a case needs a way to end well.
- A sixth tool, `verify_document`, for documents the carrier sends.
- A drop in the contested amount needs approval, even when evidence forces it.
- Without a model key the app can run on an offline stand-in. It is labelled as such and its results are never
  published as model results.

## What phase 2 settled

- **The model points, code reads.** The intake model returns segment numbers and quotes. Code parses the value from
  the page, checks that it stands beside the right label, and marks it unknown when anything disagrees.
- **Hidden text** (white or tiny) is logged and never shown to the model.
- **An unknown kind of biller stops the case**, because it decides which 30-day limit applies.
- **The checker fails closed.** A date, amount, number or identifier it cannot place blocks the message.
- **PDFium is not thread safe.** The four-worker test found this. All callers share one lock.

Not proven yet: both real model adapters are tested only against a local HTTP server.

## What phase 3 settled

- **A carrier message is data.** The model only sorts it. Code works out the offer in dollars from words that are
  really in the message, finds document numbers and rule numbers, and looks each one up.
- **Only verified evidence moves the position.** A document counts when its issuer confirms it and it is about this
  container. The rule engine then runs again, and the log names the document that caused the change.
- **What goes out without asking:** answers that keep the approved contested amount. Any change of that amount, and
  any offer worth accepting, waits for a person. An offer below the contested amount is declined automatically.
- **Two clocks run after a message:** a reminder after 10 days without an answer, and the 30 days of 541.8(b) counted
  from our first message. The reminder is void once the carrier answers. "Stay silent" moves the case clock ahead.
- **The simulated carrier** follows the prepared messages of the case and then agrees. It is labelled in the
  interface and never sees the agent's facts.

## What the first runs with a real model changed (25 December 2026)

- Small models sometimes copied the schema instead of filling it in, so the endpoint now gets it as a strict format.
- A model that is out of quota is put at the back of the line. Before, every call waited 40 seconds for it again. A
  limit per minute is waited out once; after that the case pauses.
- One message showed an internal fact ID, and one called a contract point a matter of reasonableness. The code stage
  of the claim checker now blocks both.
- The second claim check rejected plain requests and correct sentences. Its instructions now say what is not a claim,
  and it writes its reason before its verdict.
- Offers in words ("three hundred bucks off") are now read by code.

## What phase 4 settled (25 December 2026)

- **A fault belongs to one case** and is an event in its log. It is staged at the edge: the process, the provider call,
  the text of an answer, or a source. No recovery code knows about the lab, and a staged 429 does not make the worker
  avoid that model for other visitors.
- **A pause ends by itself.** The worker tries again after 1, 5, 30 and then every 60 minutes, 30 times at most. Before,
  a paused case waited for a click.
- **Three workers.** With one, a case that waited for a model held up every other visitor.
- **The recorded run found a false claim.** The model wrote "we have processed the payment", and the second check let
  it pass. The code stage now blocks every sentence that says money was paid, because the agent never pays.

## What phase 5 settled (25 December 2026)

- **40 cases from 22 families.** New ones: a carrier that bluffs with a gate log nobody issued, and one that sends a
  genuine log. In both, the evaluation approves the first message, sends the reply and scores the position after it.
- **The baseline gets a fair chance:** the same model, the same page, all the rules, and every record at once.
- **False statements are judged by separate code** that compares both systems' messages with the scenario. It does
  not use the fact ledger or the claim checker.
- **A pilot on other seeds found a false alarm.** The claim checker took "or later if both parties agree", the wording
  of 541.8(b), for a concession and stopped a correct message. Fixed before the 40 cases ran.
- **One model at a time.** The fallback is off during the evaluation. When the quota ends, the run stops and later
  goes on. Nothing is published before all 40 cases are done.
- **Interface:** the Tab key follows the page on a phone, a link jumps to the next step, the explained day stays in
  sight, and the messages stay in place on a wide screen.
- **Result:** the agent decided 40 of 40 cases correctly, the single prompt 35. The prompt is about four times cheaper
  and faster. See the README.

Our own score, as a strict judge (out of 10): architecture 8.5, innovation 7.5, utility 6.5, demo 5; weighted 7.2.
What would raise it most: a public link that stays up on a paid key; more than one invoice layout, because every
generated invoice looks alike; and livelier messages, which are correct but repeat the same sentences.

Not done from phase 4: the brief asks for the lab on the deployed app, and there is no deployment yet.

## Risks

| Risk | Answer |
|---|---|
| Free model quota | 500 calls a day for Flash-Lite: about 60 cases. A paid key is needed before judging |
| No host or database yet | The empty deployment planned for phase 1 is waiting for an account |
| A host that sleeps breaks the worker and the public link | Use one that keeps a process running |
| Model cost during judging | Limits per visitor and per day, then a recorded run (built) |
| The answer key repeats the engine's mistakes | Written separately; a test forbids the import |
| A wrong claim about a missing field | An unconfirmed field is never called missing |
