from datetime import date, datetime
from decimal import Decimal as D

from lfd.domain import ChargeLine, Evidence, Invoice, SourceStatus, Terms, Tier
from lfd.generator.scenario import Printed
from lfd.records import evidence_from_records
from lfd.rules import audit


def invoice_from_printed(p: Printed) -> Invoice:
    """A perfect reading of the printed page, so rule tests do not depend on extraction."""
    values = dict(
        biller_role=p.biller_role, invoice_number=p.invoice_number, bill_of_lading=p.bill_of_lading,
        container_number=p.container_number, port_of_discharge=p.port, liability_basis="Consignee",
        invoice_date=p.invoice_date, due_date=p.due_date, free_time_days=p.free_days,
        free_time_start=p.free_start, free_time_end=p.free_end, availability_date=p.available,
        lines=[ChargeLine(first=r.first, last=r.last, rate=r.rate, amount=r.amount) for r in p.runs],
        total_due=p.total, tariff_rule="Contract, section 4.2", dispute_contact="a@b.example",
        dispute_url="https://b.example", request_days=p.request_days, resolve_days=p.resolve_days,
        compliance_statement="yes", no_fault_statement="yes")
    return Invoice(**{k: v for k, v in values.items() if k not in p.omit})


def audit_scenario(s, printed=None, down=frozenset()):
    return audit(invoice_from_printed(printed or s.printed), evidence_from_records(s.records, s.port_tz, down))


def good_invoice(**changes) -> Invoice:
    """Available 1 Oct, free 2-5 Oct, billed 6-10 Oct: 5 x 100."""
    base = dict(
        invoice_number="T-1", bill_of_lading="B", container_number="C", port_of_discharge="Houston, TX",
        liability_basis="Consignee", invoice_date=date(2026, 10, 20), due_date=date(2026, 11, 19),
        free_time_days=4, free_time_start=date(2026, 10, 2), free_time_end=date(2026, 10, 5),
        availability_date=date(2026, 10, 1),
        lines=[ChargeLine(first=date(2026, 10, 6), last=date(2026, 10, 10), rate=D(100))], total_due=D(500),
        tariff_rule="4.2", dispute_contact="a@b.example", dispute_url="https://b.example", request_days=30,
        resolve_days=30, compliance_statement="yes", no_fault_statement="yes")
    return Invoice(**{**base, **changes})


def good_evidence(terms=None, **changes) -> Evidence:
    known = SourceStatus.KNOWN
    base = dict(
        port_tz="America/Chicago", contract=known, events=known, closures=known, holidays=known, messages=known,
        terms=Terms(**{**dict(contract_number="K", free_days=4, tiers=[Tier(from_day=1, rate=D(100))]),
                       **(terms or {})}),
        available_at=datetime.fromisoformat("2026-10-01T14:00+00:00"),
        gate_out_at=datetime.fromisoformat("2026-10-10T17:00+00:00"))
    return Evidence(**{**base, **changes})
