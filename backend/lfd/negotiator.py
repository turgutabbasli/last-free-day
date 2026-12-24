"""Writes messages to the carrier. Code fixes the position; the model only finds the words."""

from __future__ import annotations

import json

from .domain import Audit, Decision, Ground
from .facts import Fact
from .models.base import Call
from .state import Draft

SYSTEM = """You write to a shipping line for an importer who questions a container late fee.

You get the position, which is already decided, the points to make, and the facts you may use. Write a short, firm and
polite message: one sentence per item, plain words, no legal threats.

Rules for every sentence:
- List in `facts` the ID of every fact the sentence relies on. A sentence with a date, an amount, a number, an
  identifier or a rule needs at least one.
- Say only what the cited facts say. Do not add causes, motives or consequences of your own.
- Copy amounts as "$1,040.00" and dates as "11 Nov 2026", each date in full. Do not write other numbers.
- Cite a rule as "46 CFR 541.7(a)".
- An argument marked "reasonableness" is a request to reconsider. Never call it a violation or a breach.

Make every point, name the contested amount and the accepted amount once each, and end with what you ask for.
Leave out the names of people, a greeting and a signature: they are added later."""


# The facts behind each contract ground: the clause it rests on and the event that proves it.
SUPPORT = {
    "TERMINAL_CLOSED": ["CON.closures"], "HOLIDAY": ["CON.holidays"], "WRONG_RATE": ["CON.rates"],
    "FREE_TIME": ["EVT.available", "CON.free_time"], "NOT_AVAILABLE": ["EVT.available", "CON.free_time"],
    "AFTER_PICKUP": ["EVT.gate_out", "CON.rates"],
}


def _support(ground: Ground, facts: dict[str, Fact]) -> list[str]:
    days = {d.isoformat() for d in ground.days}
    ids = [i for i in facts if i[:4] in ("TRM.", "HOL.") and i[4:] in days] + SUPPORT.get(ground.code, [])
    if ground.code == "FREE_TIME":
        ids += [i for i, f in facts.items() if f.kind == "message"]
    return [i for i in ids if i in facts] + [f"REG.{c}" for c in ground.cites]


def points(audit: Audit, facts: dict[str, Fact], prefix: str) -> list[dict]:
    """What the message must say, in order, with the facts that carry each point."""
    names = [f"{prefix}.invoice_number", f"{prefix}.container_number"]
    out: list[dict] = [{"point": "identify the invoice and the container", "facts": names}]
    for g in audit.grounds:
        out.append({"point": g.title, "kind": g.kind.value, "curable": g.curable,
                    "facts": [f"CALC.{g.code}", *_support(g, facts)]})
    if audit.open:
        out.append({"point": "ask for the terminal and contract records behind the amount that cannot be checked",
                    "facts": ["CALC.open"]})
    if audit.contested:
        out.append({"point": "state the contested amount", "facts": ["CALC.contested"]})
        if audit.accepted:
            out.append({"point": "state the amount accepted as owed", "facts": ["CALC.accepted"]})
        out.append({"point": "ask for a corrected invoice or a credit, and for an answer in time",
                    "facts": ["CALC.contested", "REG.541.8(b)"]})
    return out


def draft_call(audit: Audit, facts: dict[str, Fact], version: int, problems: list[str] | None = None,
               previous: Draft | None = None) -> Call:
    prefix = f"INV{version}"
    plan = points(audit, facts, prefix)
    used = {f for p in plan for f in p["facts"]}
    allowed = [f for f in facts.values()
               if f.id in used or f.id.startswith(prefix + ".") or f.kind in ("event", "message", "contract")]
    data = {"position": {"decision": audit.decision.value, "is_full_dispute": audit.decision == Decision.DISPUTE_FULL},
            "points": plan, "facts": [{"id": f.id, "text": f.text} for f in allowed]}
    user = f"<case>\n{json.dumps(data, indent=1, ensure_ascii=False)}\n</case>"
    if problems and previous:
        listed = "\n".join(f"- {p}" for p in problems)
        user += (f"\n\nYour last draft was rejected.\n<draft>\n{previous.model_dump_json(indent=1)}\n</draft>\n"
                 f"Problems:\n{listed}\nWrite the whole message again and fix each problem.")
    return Call(task="draft", system=SYSTEM, schema=Draft, user=user, payload={**data, "problems": problems or []})
