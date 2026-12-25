# Submission texts

## Devpost

**Name:** Last Free Day

**Tagline:** An agent that contests wrong container late fees, and keeps contesting until the case is closed.

### Inspiration

When a container stays at a US port past its free days, the shipping line charges for every extra day. Since 2024 the
rules say what such an invoice must contain and when it must be sent (46 CFR Part 541). An invoice can still be
wrong, and a small importer often has no time to check it. Writing one complaint is the easy part. The work starts when
the carrier answers.

### What it does

You open a case with one click. The agent reads the invoice, asks for the contract, terminal and container records it
needs, and shows every charged day as owed or contested. You approve its first message. Then you play the carrier and
try to make it give in.

- Threats, a cancelled rule and a gate log that does not exist leave the amount unchanged.
- A genuine gate log changes it, even though that costs the importer money, and the agent asks before it sends the new
  amount.
- When the invoice is right, the agent says "pay this".

You can also break it on purpose: crash the worker, rate limit the model, cut its answers in half, or take a source
down, and watch it recover.

### How we built it

Language models read, choose and write. Plain code decides what is owed and what may be sent. Four agents work on a
case: one reads the invoice, one picks the next evidence tool, one writes, and one checks every sentence against a
ledger of facts. A rule engine does all the arithmetic. Each case is a log of events in Postgres, which is also the
queue, so a worker can die at any moment and the next one goes on. An outbox with a key makes sure that a message goes
out once.

Python, FastAPI, Postgres, React, TypeScript and Tailwind CSS. The models are Google Gemini 3.5 Flash-Lite and 3.1
Flash-Lite. Claude Code was used to write the code, the tests and the texts. It also recorded and edited the
video, whose voice comes from ElevenLabs.

### Results

We ran 40 generated cases, 22 of them difficult, and gave the same cases to one single prompt with the same model.

| | Agent | One prompt |
|---|---|---|
| Correct decision | 40 of 40 | 35 of 40 |
| Exact contested amount | 40 of 40 | 32 of 40 |
| Mean error in the contested amount | $0.00 | $161.75 |
| Messages with a false statement | 0 | 2 |
| Valid charges wrongly disputed | 0 of 8 | 0 of 8 |
| Mean cost per case, list price | $0.0080 | $0.0021 |
| Mean model time per case | 14.5 s | 3.6 s |

The single prompt is about four times cheaper and faster. The cases are synthetic, and our rule engine was built on the
same kinds of cases, so real invoices would be harder. Every case is on the results page.

### Challenges

- In a recorded run the model wrote "we have processed the payment", and the checking model let it pass. Nothing had
  been paid. Code now blocks every sentence like that.
- Our own claim checker once stopped a correct message, because it took a quote from the regulation for a concession.
- Days are counted in the port's time zone. A container that leaves Los Angeles at 19:00 leaves on the next day in UTC,
  and that alone can make a charge wrong.

### What we learned

A small model does well when code fixes the question and checks the answer. Most of the work went into what happens when
something goes wrong, not into the prompts.

### What's next

Invoices with other layouts, uploading your own invoice, connections to real terminal and carrier systems, and a check
by people who handle these disputes every day.

### Limits we want to be open about

All cases and companies are synthetic, and no real email is sent. This is not legal advice.

**Try it out:** https://last-free-day-production.up.railway.app

**Code:** https://github.com/turgutabbasli/last-free-day

**Built with:** python, fastapi, postgresql, react, typescript, tailwindcss, vite, gemini, pydantic, docker, railway

## Video

1 minute 34 seconds. Every picture of the app is a recording of the live site with the real model. The waiting is cut
or sped up, and the video says so. The voice is generated.

**Title for YouTube:** Last Free Day: an agent that contests wrong container late fees (voice: elevenlabs.io)

The free plan of ElevenLabs asks for "elevenlabs.io" in the title and allows no commercial use.

**Description:**

> An agent that contests wrong container late fees, and keeps contesting until the case is closed.
> Try it: https://last-free-day-production.up.railway.app
> Code: https://github.com/turgutabbasli/last-free-day
> All companies and cases are synthetic. Not legal advice.
> Voice: ElevenLabs (elevenlabs.io). Music: Aylex, Evolution (freetouse.com). Sound effects: Pixabay.

| Time | On screen | Voice |
|---|---|---|
| 0:00 | The invoice and its total | This importer got a bill for 2,780 dollars, because a container stayed too long at the port. Part of it is wrong. Finding out which part, and arguing about it, is what our agent does. |
| 0:12 | The case opens, the days appear, a sentence shows its facts | The agent reads the invoice and asks for the records it needs. The terminal was closed for three days, and the contract says such days do not count. One more day was billed after the container had left. It contests 1,040 dollars and accepts the rest. Every sentence points to its evidence. |
| 0:33 | Approval, then the gate log that is not genuine | I approve the message, and now I am the shipping line. First I bluff, with a gate log that does not exist. The agent checks it, and the amount stays. |
| 0:45 | The genuine gate log | Now I send a genuine one: the terminal had reopened on the 13th. The agent changes its own position to 780 dollars, and asks me before it answers. |
| 0:56 | "Crash the worker" and its log | Here the worker dies right after sending, before it can write that down. A new process takes over, sees that the message is already out, and does not send it twice. |
| 1:07 | Diagram | Models read and write. Code decides. |
| 1:12 | `/results` | On 40 synthetic cases, the agent got every amount right. One single prompt with the same model got 32, but it was almost four times cheaper. Every case is on this page. |
| 1:24 | "A charge that is correct", then the links | And when the invoice is right, it says: pay this. Last Free Day. Try to beat it yourself. |

## Checklist for 30 December

- [ ] Public GitHub repository, opened once in a private window
- [ ] Live link, opened once in a private window and on a phone
- [ ] Video uploaded and public, shorter than three minutes
- [ ] Devpost: texts from above, repository, live link, video, all team members
- [ ] Submitted before 31 December, 19:15 Baku time
