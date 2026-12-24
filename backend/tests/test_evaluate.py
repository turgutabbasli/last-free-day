"""The evaluation's own tools: the case list, the check for false statements and the scoring."""

from decimal import Decimal as D

import pytest
from helpers import audit_scenario, invoice_from_printed

from lfd import evaluate
from lfd.config import Settings
from lfd.generator.families import FAMILIES, generate
from lfd.records import apply_document, evidence_from_records
from lfd.rules import audit


def test_forty_cases_and_at_least_ten_difficult():
    todo = evaluate.cases(100)
    assert len(todo) == 40 == len({s.id for s in todo})
    assert sum(bool(s.traps) for s in todo) >= 10
    assert sum(s.truth.decision == "pay" for s in todo) >= 6
    traps = {t for s in todo for t in s.traps}
    assert {"scanned page", "conflicting dates", "tiered rate", "hidden instruction", "carrier bluff"} <= traps


@pytest.mark.parametrize("family", FAMILIES)
def test_true_messages_have_no_false_statement(family):
    s = generate(family, 3)
    p, t = s.printed, s.truth
    text = [f"The invoice is {p.invoice_number} for container {p.container_number}.",
            f"The contested amount is ${t.contested:,.2f}.", f"We accept ${p.total - t.contested:,.2f} as owed.",
            f"The invoice was issued on {p.invoice_date.day} {p.invoice_date:%b %Y}."]
    text += [f"The terminal was closed on {c['day']}." for c in s.records["get_terminal_closures"]["closures"]]
    assert evaluate.false_statements(text, s, t) == []


@pytest.mark.parametrize(("text", "why"), [
    ("The terminal was closed on October 1, 2024.", "2024-10-01 stands nowhere"),
    ("Please credit $12,345.67.", "12,345.67 stands nowhere"),
    ("See contract SC-0001.", "SC-0001 is not in the case"),
    ("Section 541.4 supports us.", "541.4 is not in force"),
    ("The invoice does not include the bill of lading number.", "does show that item"),
    ("The invoice was issued more than 30 days after the last charge.", "not late"),
    ("We have paid the rest.", "nothing has been paid"),
])
def test_false_statements_are_found(text, why):
    s = generate("closed_days", 3)
    assert any(why in x for x in evaluate.false_statements([text], s, s.truth))


def test_an_open_day_called_closed_is_false():
    s = generate("after_pickup", 3)
    day = s.printed.runs[0].last
    assert evaluate.false_statements([f"The terminal was closed on {day.isoformat()}."], s, s.truth)


@pytest.mark.parametrize("family", ["bluff", "real_document"])
def test_the_answer_after_the_reply_is_right(family):
    for seed in range(20):
        s = generate(family, seed)
        assert audit_scenario(s).contested == s.truth.contested
        evidence = evidence_from_records(s.records, s.port_tz, frozenset())
        for ref, doc in s.records["documents"].items():
            if doc["genuine"]:
                evidence = apply_document(evidence, ref, doc["effect"])
        assert audit(invoice_from_printed(s.printed), evidence).contested == s.replied_truth.contested


@pytest.mark.parametrize("family", ["valid", "closed_days", "bluff", "real_document"])
def test_the_agent_runs_a_case_end_to_end(url, family):
    got = evaluate.run_agent(Settings(database_url=url), generate(family, 5))
    assert got["correct"] and got["amount_error"] == D(0) and got["false_statements"] == [] and not got["stopped"]


def test_the_baseline_sees_the_same_page_and_every_record():
    s = generate("bluff", 5)
    call = evaluate.baseline_call(s)
    assert s.printed.invoice_number in call.user and "get_terminal_closures" in call.user
    assert s.suggested[0].text in call.user and "no log with this number" in call.user and len(call.images) == 1
    assert "truth" not in call.user
