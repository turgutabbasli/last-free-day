"""The fact ledger. Every sentence the agent sends has to point at facts from here."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import regs
from .domain import Audit, Invoice

FactKind = Literal["invoice", "contract", "terminal", "event", "holiday", "message", "regulation", "calculation",
                   "document", "process"]


class Source(BaseModel):
    document: str
    page: int | None = None
    quote: str | None = None
    box: tuple[float, float, float, float] | None = None  # left, top, right, bottom as shares of the page


class Fact(BaseModel):
    id: str
    kind: FactKind
    text: str
    source: Source


def show_date(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def show_money(v: Decimal) -> str:
    return f"${v:,.2f}"


INVOICE_TEXT = {
    "invoice_number": "The invoice number is {}.", "bill_of_lading": "The bill of lading is {}.",
    "container_number": "The container is {}.", "port_of_discharge": "The port of discharge is {}.",
    "liability_basis": "The invoice gives this basis for liability: {}.",
    "invoice_date": "The invoice was issued on {}.", "due_date": "The invoice is due on {}.",
    "free_time_days": "The invoice allows {} days of free time.",
    "free_time_start": "The invoice starts free time on {}.", "free_time_end": "The invoice ends free time on {}.",
    "availability_date": "The invoice says the container was available on {}.",
    "total_due": "The invoice asks for {}.", "tariff_rule": "The invoice names this rate basis: {}.",
    "dispute_contact": "The invoice gives this contact: {}.", "dispute_url": "The invoice gives this address: {}.",
    "request_days": "The invoice allows {} days to request relief.",
    "resolve_days": "The invoice promises a resolution within {} days.",
}


def invoice_facts(inv: Invoice, sources: dict[str, Source], prefix: str) -> list[Fact]:
    out = []
    for field, template in INVOICE_TEXT.items():
        value = getattr(inv, field)
        if value is None or field in inv.unconfirmed or field not in sources:
            continue
        shown = (show_date(value) if isinstance(value, date) else
                 show_money(value) if isinstance(value, Decimal) else str(value))
        out.append(Fact(id=f"{prefix}.{field}", kind="invoice", text=template.format(shown), source=sources[field]))
    if "lines" not in inv.unconfirmed:
        for n, line in enumerate(inv.lines, 1):
            rate = f" at {show_money(line.rate)} per day" if line.rate is not None else ""
            text = f"The invoice charges {show_date(line.first)} to {show_date(line.last)}{rate}."
            out.append(Fact(id=f"{prefix}.line_{n}", kind="invoice", text=text, source=sources[f"line_{n}"]))
    return out


def record_facts(tool: str, record: dict[str, Any], port_tz: str) -> list[Fact]:
    """Facts from one tool result, worded by code so that they say exactly what the record says."""
    if tool == "get_contract_clause":
        number = record["terms"]["contract_number"]
        return [Fact(id=f"CON.{c['topic']}", kind="contract",
                     text=f"Contract {number}, section {c['section']}: {c['text']}",
                     source=Source(document=f"Contract {number}", quote=c["text"])) for c in record["clauses"]]
    if tool == "get_container_events":
        words = {"discharged": "was discharged from the ship", "available": "became available for pickup",
                 "gate_out": "left the terminal"}
        out = []
        for e in record["events"]:
            local = datetime.fromisoformat(e["at"]).astimezone(ZoneInfo(port_tz))
            out.append(Fact(
                id=f"EVT.{e['type']}", kind="event",
                text=f"The container {words[e['type']]} on {show_date(local.date())} at {local:%H:%M} port time.",
                source=Source(document="Container event record", quote=f"{e['type']} {e['at']}")))
        return out
    if tool == "get_terminal_closures":
        return [Fact(id=f"TRM.{c['day']}", kind="terminal",
                     text=f"The terminal was closed on {show_date(date.fromisoformat(c['day']))}: {c['reason']}.",
                     source=Source(document="Terminal closure record", quote=f"{c['day']} {c['reason']}"))
                for c in record["closures"]]
    if tool == "get_holiday_calendar":
        return [Fact(id=f"HOL.{h['day']}", kind="holiday",
                     text=f"{show_date(date.fromisoformat(h['day']))} was a holiday: {h['name']}.",
                     source=Source(document="Holiday calendar", quote=f"{h['day']} {h['name']}"))
                for h in record["holidays"]]
    if tool == "get_past_messages":
        return [Fact(id=f"MSG.{n}", kind="message",
                     text=f"{m['from']} wrote on {show_date(date.fromisoformat(m['day']))}: \"{m['text']}\"",
                     source=Source(document="Past messages", quote=m["text"]))
                for n, m in enumerate(record["messages"], 1)]
    raise ValueError(f"unknown tool {tool}")


def rule_fact(citation: str) -> Fact:
    """The fact for a citation such as '541.6(b)(6)' or '541.7(a)'."""
    rule = regs.RULES.get(citation)
    if rule:
        text, url = rule.text, rule.url
    else:
        name = next(n for p, n in regs.REQUIRED_IMPORT_FIELDS.values() if p == citation)
        text, url = f"An invoice must contain the {name}.", regs.RULES["541.6"].url
        if citation == "541.6(d)(3)":
            text = ("An invoice must state timeframes for relief requests and their resolution that comply with "
                    "part 541.")
    return Fact(id=f"REG.{citation}", kind="regulation", text=f"46 CFR {citation}: {text}",
                source=Source(document=f"46 CFR {citation}", quote=url))


def section_fact(section: str) -> Fact:
    """What the ledger says about a section that the carrier named, whether or not it is in force."""
    status = regs.section_status(section)
    if status == "in_force":
        paragraph = regs.MAIN_PARAGRAPH.get(section, section)
        if paragraph in regs.RULES:
            return rule_fact(paragraph)
        text = f"46 CFR {section} is in force."
    elif status == "vacated":
        text = regs.VACATED[section].text.replace("Section", "46 CFR", 1)
    else:
        text = f"46 CFR part {section.split('.')[0]} has no section {section}, so it does not exist as a rule."
    return Fact(id=f"REG.{section}", kind="regulation", text=text,
                source=Source(document=f"46 CFR {section}", quote=regs.BASE_URL + section))


def document_fact(ref: str, record: dict[str, Any] | None, verified: bool) -> Fact:
    if record is None:
        text = f"The terminal has no record of document {ref}."
    elif verified:
        text = f"{record['issuer']} confirmed document {ref} ({record['title']}): {record['text']}"
    else:
        text = f"Document {ref} could not be verified. {record['problem']}"
    return Fact(id=f"DOC.{ref}", kind="document", text=text,
                source=Source(document=f"Document {ref}", quote=record and record["text"]))


APPROVAL_FACT = Fact(id="PRC.approval", kind="process", text="Only the importer can approve a payment.",
                     source=Source(document="How this agent works"))


def sent_fact(number: int, day: date) -> Fact:
    return Fact(id=f"OUT.{number}", kind="process", text=f"We wrote to you about this invoice on {show_date(day)}.",
                source=Source(document="Sent messages"))


def change_fact(before: Decimal, after: Decimal) -> Fact:
    return Fact(id="CALC.change", kind="calculation", source=Source(document="Rule engine"),
                text=f"The contested amount changed from {show_money(before)} to {show_money(after)}.")


def offer_fact(credit: Decimal, billed: Decimal) -> Fact:
    return Fact(id="CALC.offer", kind="calculation", source=Source(document="Carrier message, amounts by code"),
                text=f"The carrier offered a credit of {show_money(credit)}, which leaves "
                     f"{show_money(billed - credit)} to pay.")


def audit_facts(audit: Audit) -> list[Fact]:
    """Results of the rule engine, plus the rules they rest on."""
    engine = Source(document="Rule engine")

    def calc(key: str, text: str) -> Fact:
        return Fact(id=f"CALC.{key}", kind="calculation", text=text, source=engine)

    out = [calc("billed", f"The amount billed is {show_money(audit.billed)}."),
           calc("contested", f"The contested amount is {show_money(audit.contested)}."),
           calc("accepted", f"The amount accepted as owed is {show_money(audit.accepted)}.")]
    if audit.open:
        out.append(calc("open", f"The amount that cannot be checked yet is {show_money(audit.open)}."))
    for g in audit.grounds:
        days = f" Days: {', '.join(show_date(d) for d in g.days)}." if g.days else ""
        out.append(calc(g.code, f"{g.title}: {show_money(g.amount)}.{days} {_dates_in_words(g.explanation)}"))
    cites = list(dict.fromkeys(["541.8(a)", "541.8(b)", *(c for g in audit.grounds for c in g.cites)]))
    return out + [rule_fact(c) for c in cites]


def _dates_in_words(text: str) -> str:
    return re.sub(r"\d{4}-\d{2}-\d{2}", lambda m: show_date(date.fromisoformat(m[0])), text)
