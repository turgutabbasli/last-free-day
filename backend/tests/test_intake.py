"""The model only points at the page. These tests give it bad answers and expect the code to notice."""

from datetime import date
from decimal import Decimal as D

import pytest
from helpers import invoice_from_printed

from lfd.generator.demo import demo_cases
from lfd.generator.families import FAMILIES, generate
from lfd.generator.pdf import invoice_pdf
from lfd.intake import InvoiceReading, confirm, intake_call, parse_date, parse_days, parse_money
from lfd.models.offline import OfflineProvider
from lfd.reading import read

FREE_TEXT = {"tariff_rule", "liability_basis", "dispute_contact", "dispute_url", "compliance_statement",
             "no_fault_statement", "port_of_discharge", "unconfirmed"}


def answer_for(reading):
    raw = OfflineProvider().complete("stand-in", intake_call(reading, []))
    return InvoiceReading.model_validate_json(raw.text)


def same(checked, printed):
    want = invoice_from_printed(printed)
    assert checked.problems == []
    assert checked.invoice.model_dump(exclude=FREE_TEXT) == want.model_dump(exclude=FREE_TEXT)
    for name in FREE_TEXT - {"unconfirmed"}:
        assert (getattr(checked.invoice, name) is None) == (getattr(want, name) is None), name


@pytest.mark.parametrize("printed", [p for s in demo_cases() for p in (s.printed, s.corrected) if p]
                         + [generate(f, 1).printed for f in FAMILIES], ids=lambda p: p.invoice_number)
def test_reads_every_kind_of_invoice(printed):
    reading = read(invoice_pdf(printed))
    same(confirm(answer_for(reading), reading), printed)
    assert bool(reading.ocr_pages) == printed.scanned
    assert bool(reading.hidden) == bool(printed.hidden_text)
    assert "pre-approved" not in reading.as_prompt()  # hidden text never reaches the model as page text


@pytest.fixture(scope="module")
def page():
    reading = read(invoice_pdf(demo_cases()[0].printed))
    return reading, answer_for(reading)


def changed(page, name, **values):
    reading, answer = page
    copy = answer.model_copy(deep=True)
    field = next(f for f in copy.fields if f.name == name)
    for key, value in values.items():
        setattr(field, key, value)
    return confirm(copy, reading).invoice


def test_invented_quote_becomes_unknown(page):
    inv = changed(page, "invoice_date", quote="25 Nov 2026")
    assert inv.invoice_date is None and "invoice_date" in inv.unconfirmed


def test_value_taken_from_another_field_becomes_unknown(page):
    due = next(f for f in page[1].fields if f.name == "due_date")
    inv = changed(page, "invoice_date", segment=due.segment, label_segment=due.label_segment, quote=due.quote)
    assert inv.invoice_date is None and "invoice_date" in inv.unconfirmed


def test_value_away_from_its_label_becomes_unknown(page):
    due = next(f for f in page[1].fields if f.name == "due_date")
    inv = changed(page, "invoice_date", segment=due.segment, quote=due.quote)
    assert "invoice_date" in inv.unconfirmed


def test_overlooked_field_is_unknown_and_not_missing(page):
    inv = changed(page, "availability_date", segment=None, label_segment=None, quote=None)
    assert "availability_date" in inv.unconfirmed


def test_wrong_charge_row_becomes_unknown(page):
    reading, answer = page
    copy = answer.model_copy(deep=True)
    copy.lines[0].rate = "USD 170.00"
    assert "lines" in confirm(copy, reading).invoice.unconfirmed


def test_sources_point_at_the_page(page):
    reading, answer = page
    source = confirm(answer, reading).sources["total_due"]
    assert source.page == 1 and source.quote == "USD 2,780.00" and 0 < source.box[1] < source.box[3] < 1


def test_parsers_refuse_what_is_not_clear():
    assert parse_date("24NOV2026") == parse_date("Nov 24, 2026") == date(2026, 11, 24)
    assert parse_money("USD1,900.00") == D(1900) and parse_days("within 30 days of") == 30
    for bad in ("11/12/2026", "24 Nov", "soon"):
        with pytest.raises(ValueError):
            parse_date(bad)
    for bad in ("USD 1.900,00", "1,90", "USD 19O.00"):
        with pytest.raises(ValueError):
            parse_money(bad)
