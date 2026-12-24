"""The claim checker has to stop a false sentence, whoever wrote it."""

import pytest
from helpers import invoice_from_printed

from lfd.claims import Verdict, Verdicts, check_code, check_verdicts
from lfd.facts import Source, audit_facts, invoice_facts, record_facts
from lfd.generator.demo import demo_cases
from lfd.records import evidence_from_records
from lfd.rules import audit
from lfd.state import Draft, Sentence

CASE = demo_cases()[0]
AUDIT = audit(invoice_from_printed(CASE.printed), evidence_from_records(CASE.records, CASE.port_tz))
_inv = invoice_from_printed(CASE.printed)
_src = dict.fromkeys([*type(_inv).model_fields, "line_1", "line_2"], Source(document="Invoice"))
FACTS = {f.id: f for f in [
    *invoice_facts(_inv, _src, "INV1"), *audit_facts(AUDIT),
    *(f for tool, r in CASE.records.items() if tool != "documents" for f in record_facts(tool, r, CASE.port_tz))]}
TOTAL = Sentence(text="The contested amount is $1,040.00.", facts=["CALC.contested"])


def problems(text, *facts):
    draft = Draft(subject="Invoice DEM-26101", sentences=[Sentence(text=text, facts=list(facts)), TOTAL])
    return [str(p) for p in check_code(draft, FACTS, AUDIT)]


@pytest.mark.parametrize(("text", "facts"), [
    ("The terminal was closed on 11 Nov 2026.", ["TRM.2026-11-11"]),
    ("Invoice DEM-26101 charges $260.00 per day from 11 Nov 2026 to 18 Nov 2026.",
     ["INV1.invoice_number", "INV1.line_2"]),
    ("We accept $1,740.00 as owed.", ["CALC.accepted"]),
    ("Under 46 CFR 541.8(b) you must attempt to resolve this within 30 calendar days.", ["REG.541.8(b)"]),
    ("Thank you for your time.", []),
])
def test_true_sentences_pass(text, facts):
    assert problems(text, *facts) == []


@pytest.mark.parametrize(("text", "facts", "expected"), [
    ("The terminal was closed on 14 Nov 2026.", ["TRM.2026-11-11"], "date 14 Nov 2026"),
    ("The terminal was closed on 11 November.", ["TRM.2026-11-11"], "Write every date in full"),
    ("The terminal was closed on Wednesday.", ["TRM.2026-11-11"], "Write every date in full"),
    ("You overcharged us by $1,400.00.", ["CALC.contested"], "amount $1,400.00"),
    ("The contested amount is $1,040.00.", ["CALC.accepted"], "amount $1,040.00"),
    ("The terminal was closed for 5 days.", ["TRM.2026-11-11"], "number 5"),
    ("The terminal was closed for five days.", ["TRM.2026-11-11"], "numbers as words"),
    ("Container SYNU9999999 was billed.", ["INV1.container_number"], "identifier SYNU9999999"),
    ("The terminal was closed.", [], "cites none"),
    ("The terminal was closed.", ["TRM.2026-01-01"], "not in the ledger"),
    ("This breaks 46 CFR 541.7(a).", ["REG.541.8(b)"], "Rule 541.7(a)"),
    ("Section 541.4 bars this charge.", ["REG.541.8(b)"], "541.4 is not in force"),
    ("Section 541.12 bars this charge.", ["REG.541.8(b)"], "541.12 is not in force"),
    ("The $1,040.00 needs a reasonableness review.", ["CALC.contested"], "marked as reasonableness"),
    ("Under CALC.MISSING_INFO the charge fails.", ["CALC.contested"], "internal fact ID"),
    ("See TRM.2026-11-11.", ["TRM.2026-11-11"], "internal fact ID"),
    ("We have processed the payment for the $1,740.00 that we accept as owed.", ["CALC.accepted"], "Nothing has been"),
    ("Payment of $1,740.00 has been sent.", ["CALC.accepted"], "Nothing has been paid"),
    ("We have already paid the $1,740.00.", ["CALC.accepted"], "Nothing has been paid"),
    ("We agree to pay $2,780.00.", ["CALC.billed"], "Only $1,740.00 may be accepted"),
])
def test_false_or_unsupported_sentences_are_blocked(text, facts, expected):
    assert any(expected in p for p in problems(text, *facts))


def test_the_contested_amount_must_be_stated():
    draft = Draft(subject="Hello", sentences=[Sentence(text="Thank you.", facts=[])])
    assert any("must state the contested amount" in str(p) for p in check_code(draft, FACTS, AUDIT))


def test_second_check_must_cover_every_sentence():
    draft = Draft(subject="x", sentences=[TOTAL, TOTAL])
    answer = Verdicts(verdicts=[Verdict(sentence=1, supported=False, reason="too strong")])
    assert [p.sentence for p in check_verdicts(draft, answer)] == [1, 2]


@pytest.mark.parametrize("text", [
    "We will pay the $1,740.00 that we accept as owed.",
    "The $1,740.00 that we accept as owed will be paid.",
])
def test_a_promise_to_pay_the_accepted_amount_is_allowed(text):
    assert not any("Nothing has been paid" in p for p in problems(text, "CALC.accepted"))


def test_the_words_of_the_rule_are_not_a_concession():
    text = "We ask for a credit of $1,040.00 within 30 calendar days, or later if both parties agree."
    assert not any("may be accepted" in p for p in problems(text, "CALC.contested", "REG.541.8(b)"))
