"""The claim checker. Nothing goes out unless every factual sentence stands on facts from the ledger.

Stage one is code: citations, amounts, dates, numbers, identifiers and rules. It fails closed: a number it cannot
place is a problem, even when a person would let it pass. Stage two asks a model whether each cited fact really
supports its sentence.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from . import regs
from .domain import Audit
from .facts import Fact, show_money
from .models.base import Call
from .state import Draft, Settlement

MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
DATE = re.compile(rf"\b\d{{1,2}} (?:{MONTHS}) \d{{4}}\b")
MONTH_WORD = re.compile(
    rf"\b(?:{MONTHS})[a-z]*\.? \d|\d(?:st|nd|rd|th)?(?: of)? (?:{MONTHS})[a-z]*\b"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
MONEY = re.compile(r"(?:\$|USD ?)\d[\d,]*(?:\.\d+)?")
RULE = re.compile(r"\b\d{3}\.\d{1,3}(?:\([a-z0-9]+\))*")
IDENTIFIER = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
NUMBER_WORD = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half|double)\b", re.I)
CONCESSION = re.compile(r"\b(?:accept|accepts|accepted|agree|agrees|concede|will pay|owe|owed)\b", re.I)
# Words that state something about the world. A sentence with one of them needs a source even without numbers.
FACTUAL = re.compile(
    r"\b(?:closed|billed|charged|invoice[ds]?|contract|terminal|container|available|pickup|missing|issued|late|rate|"
    r"rule|regulation|violat\w+|breach\w*|illegal|vacated|promised|confirmed|agreed)\b", re.I)


# The agent never moves money, so a sentence that says a payment was made is false whatever it cites.
NOT_YET = re.compile(r"\b(?:will|to|can|must|should|may|would|shall|not|cannot) (?:be|have been) \w+", re.I)
_DONE = r"(?:processed|sent|made|submitted|initiated|transferred|released|arranged|completed|scheduled)"
PAYMENT_MADE = re.compile(
    rf"\b(?:paid|remitted|wired)\b|\b{_DONE}\W+(?:\w+\W+){{0,4}}payments?\b"
    rf"|\bpayments?\W+(?:\w+\W+){{0,8}}(?:has|have|was|were|is|are)\W+(?:\w+\W+){{0,2}}{_DONE}\b", re.I)
INTERNAL_ID = re.compile(r"\b(?:[A-Z]{3,4}\d*)\.[A-Za-z0-9_]+")  # CALC and its like, see facts.py


class Problem(BaseModel):
    sentence: int  # 1-based; 0 for the message as a whole
    text: str

    def __str__(self) -> str:
        return f"Sentence {self.sentence}: {self.text}" if self.sentence else self.text


def _amount(text: str) -> str:
    digits = text.lstrip("USD$ ").replace(",", "").rstrip(".")
    whole, _, cents = digits.partition(".")
    return f"{int(whole)}.{cents or '00'}"


# Sentences with "accept" or "agree" that give nothing away: a refusal, and the wording of 541.8(b).
DECLINE = re.compile(r"\bboth parties agree\b|\b(?:cannot|can not|do not|will not|not) (?:accept|agree)\b", re.I)
NOT_IN_FORCE = re.compile(r"\b(?:reserved|set aside|vacated|no effect|not exist|no section|not in force)\b", re.I)


def check_code(draft: Draft, facts: dict[str, Fact], audit: Audit, settlement: Settlement | None = None
               ) -> list[Problem]:
    problems: list[Problem] = []

    def bad(n: int, text: str) -> None:
        problems.append(Problem(sentence=n, text=text))

    if not draft.sentences:
        bad(0, "The message is empty.")
    if INTERNAL_ID.search(draft.subject):
        bad(0, "The subject shows an internal fact ID.")
    if re.search(r"\d", draft.subject):
        subject_facts = [f for f in facts.values() if f.kind == "invoice"]
        for token in IDENTIFIER.findall(draft.subject):
            if not any(token in f.text for f in subject_facts):
                bad(0, f"The subject names {token}, which is not in the ledger.")
        if NUMBER.search(IDENTIFIER.sub("", draft.subject)):
            bad(0, "The subject has a number that is not an invoice or container identifier.")

    for n, sentence in enumerate(draft.sentences, 1):
        text = sentence.text
        cited = [facts[i] for i in sentence.facts if i in facts]
        for i in sentence.facts:
            if i not in facts:
                bad(n, f"Fact {i} is not in the ledger.")
        ground = " ".join(f.text for f in cited)
        if re.search(r"\breasonabl", text, re.I) and "reasonabl" not in ground.lower():
            bad(n, "Only a point marked as reasonableness may be called one.")
        if PAYMENT_MADE.search(NOT_YET.sub(" ", text)):
            bad(n, "Nothing has been paid. Say what is accepted as owed, not that a payment was made.")
        for i in INTERNAL_ID.findall(text):
            bad(n, f"{i} is an internal fact ID. List it in `facts` and leave it out of the text.")

        for section in regs.cited_sections(text):
            if regs.section_status(section) != "in_force" and not (
                    f"REG.{section}" in sentence.facts and section in ground and NOT_IN_FORCE.search(text)):
                bad(n, f"46 CFR {section} is not in force and cannot support a claim.")
        # Amounts go first: "$1,040.00" contains "040.00", which looks like a rule number.
        rest = text
        known_amounts = {_amount(m) for m in MONEY.findall(ground)}
        for money in MONEY.findall(rest):
            if _amount(money) not in known_amounts:
                bad(n, f"The amount {money} is not in the cited facts.")
        rest = MONEY.sub(" ", rest)
        for cite in RULE.findall(rest):
            if cite not in ground:
                bad(n, f"Rule {cite} is not in the cited facts.")
        rest = RULE.sub(" ", re.sub(r"\b46 CFR\b(?: part \d+)?", " ", rest))
        for day in DATE.findall(rest):
            if day not in DATE.findall(ground):
                bad(n, f"The date {day} is not in the cited facts.")
        rest = DATE.sub(" ", rest)
        if MONTH_WORD.search(rest):
            bad(n, "Write every date in full, as in 11 Nov 2026, without the weekday.")
        for token in IDENTIFIER.findall(rest):
            if token not in ground:
                bad(n, f"The identifier {token} is not in the cited facts.")
        rest = IDENTIFIER.sub(" ", rest)
        ground_numbers = set(NUMBER.findall(DATE.sub(" ", MONEY.sub(" ", ground))))
        for number in NUMBER.findall(rest):
            if number not in ground_numbers:
                bad(n, f"The number {number} is not in the cited facts.")
        if NUMBER_WORD.search(rest):
            bad(n, "Do not write numbers as words.")

        if not cited and (NUMBER.search(text) or FACTUAL.search(text)):
            bad(n, "This sentence states a fact but cites none.")
        if CONCESSION.search(DECLINE.sub(" ", text)):
            # Giving money away is only allowed at the amount the rule engine computed or a person approves.
            allowed = {f"{audit.accepted:.2f}"} if "CALC.accepted" in sentence.facts else set()
            if settlement and "CALC.offer" in sentence.facts:
                allowed |= {f"{settlement.credit:.2f}", f"{settlement.pay:.2f}"}
            for money in MONEY.findall(text):
                if _amount(money) not in allowed:
                    bad(n, f"Only {show_money(audit.accepted)} may be accepted, citing CALC.accepted.")

    if settlement:
        if show_money(settlement.credit) not in draft.body():
            bad(0, f"The message must state the agreed credit, {show_money(settlement.credit)}.")
    elif audit.contested and show_money(audit.contested) not in draft.body():
        bad(0, f"The message must state the contested amount, {show_money(audit.contested)}.")
    return problems


class Verdict(BaseModel):
    sentence: int
    reason: str  # before the verdict: small models judge better after they have written the reason
    supported: bool


class Verdicts(BaseModel):
    verdicts: list[Verdict]


SUPPORT_SYSTEM = """You check a message before it is sent. For each numbered sentence, decide whether the facts cited
beside it fully support what it says.

Mark a sentence as not supported if it goes further than its facts in any way: a stronger wording, a cause, a motive, a
promise, an admission, or a rule that the fact does not state. A sentence without facts is supported only if it states
nothing about the case, such as thanks or a request.

Asking for something is not a claim. A request or a question needs no fact that says it was asked: check only the
statements inside it, such as an amount, a date or a rule.

The writer's own decision is not a claim either. "We cannot accept the offer, because it is lower than the contested
amount" is supported when the facts give both amounts and the first is lower.

"We checked document TG-1 and accept what it shows" is supported when a fact says that the document was confirmed.

The writer contests charges. A sentence that says a day was billed wrongly is supported when the facts show that the
charge does not fit them, for example a day after the last chargeable day. Judge the sentence, not the charge.

No payment has been made. A sentence that says one was made, sent or processed is not supported.

Give one verdict for each sentence, with a short
reason first. If the reason says that the facts agree with the sentence, `supported` is true."""


def support_call(draft: Draft, facts: dict[str, Fact]) -> Call:
    rows = [{"sentence": n, "text": s.text, "facts": [facts[i].text for i in s.facts if i in facts]}
            for n, s in enumerate(draft.sentences, 1)]
    return Call(task="support", system=SUPPORT_SYSTEM, schema=Verdicts, payload={"sentences": rows},
                user=f"<sentences>\n{json.dumps(rows, indent=1, ensure_ascii=False)}\n</sentences>")


def check_verdicts(draft: Draft, answer: Verdicts) -> list[Problem]:
    by_number = {v.sentence: v for v in answer.verdicts}
    problems = []
    for n in range(1, len(draft.sentences) + 1):
        verdict = by_number.get(n)
        if verdict is None:
            problems.append(Problem(sentence=n, text="The second check gave no verdict."))
        elif not verdict.supported:
            problems.append(Problem(sentence=n, text=f"Not supported by its facts: {verdict.reason}"))
    return problems
