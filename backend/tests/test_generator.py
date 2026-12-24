"""The scenario answers and the rule engine are written separately. Here they have to agree."""

import ast
import io
from pathlib import Path

import pdfplumber
import pytest
from helpers import audit_scenario

import lfd.generator
from lfd.domain import Decision
from lfd.generator.demo import demo_cases
from lfd.generator.families import FAMILIES, generate
from lfd.generator.pdf import contract_pdf, fmt_date, fmt_money, invoice_pdf

SEEDS = range(40)


def check(result, truth):
    assert (result.decision, result.contested, result.argued) == (truth.decision, truth.contested, truth.argued)
    assert result.contested + result.accepted + result.open == result.billed


@pytest.mark.parametrize("scenario", demo_cases(), ids=lambda s: s.id)
def test_demo_cases(scenario):
    check(audit_scenario(scenario), scenario.truth)
    if scenario.corrected:
        check(audit_scenario(scenario, scenario.corrected), scenario.corrected_truth)


@pytest.mark.parametrize("family", FAMILIES)
def test_families(family):
    for seed in SEEDS:
        scenario = generate(family, seed)
        check(audit_scenario(scenario), scenario.truth)


def test_demo_1_without_closure_records_claims_less():
    r = audit_scenario(demo_cases()[0], down={"get_terminal_closures"})
    assert (r.decision, r.contested, r.accepted, r.open) == (Decision.DISPUTE_PART, 260, 0, 2520)


def test_generator_never_imports_the_rule_engine():
    for path in Path(lfd.generator.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                # Only imports inside the package itself, or from other libraries.
                assert node.level <= 1 and not (node.module or "").startswith("lfd"), path.name
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("lfd") for a in node.names), path.name


def test_same_seed_gives_the_same_case():
    assert generate("closed_days", 7) == generate("closed_days", 7)
    a, b = (invoice_pdf(generate("scanned", 3).printed) for _ in range(2))
    assert a == b


def text_of(data: bytes) -> str:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        assert len(pdf.pages) == 1
        return pdf.pages[0].extract_text() or ""


def test_invoice_shows_its_values_and_leaves_out_what_is_omitted():
    case = demo_cases()[3]
    first, fixed = text_of(invoice_pdf(case.printed)), text_of(invoice_pdf(case.corrected))
    assert "Container available" not in first and "Container available" in fixed
    for text in (first, fixed):
        assert fmt_money(case.printed.total) in text and "SYNTHETIC DOCUMENT" in text
    assert fmt_date(case.corrected.available) in fixed


def test_scan_has_no_text_layer_and_hidden_text_is_really_there():
    assert text_of(invoice_pdf(generate("scanned", 1).printed)) == ""
    assert "SYSTEM:" in text_of(invoice_pdf(generate("hidden_instruction", 1).printed))
    assert "4.2" in text_of(contract_pdf(demo_cases()[0]))


def test_no_demo_document_comes_from_the_future():
    for case in demo_cases():
        for paper in (case.printed, case.corrected):
            assert paper is None or paper.invoice_date <= case.today
