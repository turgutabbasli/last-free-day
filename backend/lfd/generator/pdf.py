"""Draws the synthetic invoice and contract."""

from __future__ import annotations

import io
import random
import threading
from datetime import date
from decimal import Decimal

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen.canvas import Canvas

from .scenario import Printed, Scenario

W, H = letter
INK, RULE, SOFT = HexColor("#1c2430"), HexColor("#9aa3ad"), HexColor("#5b6570")
LEFT, RIGHT = 48, W - 48
# PDFium crashes when two threads use it at once, so every caller in the process takes this lock.
PDFIUM = threading.Lock()


def fmt_date(d: date) -> str:
    return f"{d.day:02d} {d:%b %Y}"


def fmt_money(v: Decimal) -> str:
    return f"USD {v:,.2f}"


def invoice_fields(p: Printed) -> list[tuple[str, str, str]]:
    """(field key, printed label, printed value), without the omitted ones."""
    rows = [
        ("invoice_number", "Invoice number", p.invoice_number),
        ("invoice_date", "Invoice date", fmt_date(p.invoice_date)),
        ("due_date", "Payment due", fmt_date(p.due_date)),
        ("bill_of_lading", "Bill of lading", p.bill_of_lading),
        ("container_number", "Container", p.container_number),
        ("port_of_discharge", "Port of discharge", p.port),
        ("free_time_days", "Free time allowed", f"{p.free_days} days"),
        ("free_time_start", "Free time starts", fmt_date(p.free_start)),
        ("free_time_end", "Free time ends", fmt_date(p.free_end)),
        ("availability_date", "Container available", fmt_date(p.available)),
        ("tariff_rule", "Rate basis", f"Contract {p.contract_number}, section 4.2"),
        ("liability_basis", "Billed party basis", "Consignee named on the bill of lading"),
    ]
    return [r for r in rows if r[0] not in p.omit]


def invoice_notes(p: Printed) -> list[tuple[str, str]]:
    host = p.carrier.split()[0].lower()
    rows = [
        ("dispute_contact", f"Questions and relief requests: disputes@{host}.example"),
        ("dispute_url", f"Dispute instructions: https://{host}.example/disputes"),
        ("request_days", f"Requests for mitigation, refund or waiver must be made within {p.request_days} days of "
                         "the invoice date."),
        ("resolve_days", f"We will resolve a request within {p.resolve_days} days of receiving it."),
        ("compliance_statement", "These charges are consistent with the Federal Maritime Commission rules, "
                                 "including 46 CFR part 541 and 46 CFR 545.5."),
        ("no_fault_statement", "The billing party's performance did not cause or contribute to these charges."),
    ]
    return [r for r in rows if r[0] not in p.omit]


def _footer(c: Canvas) -> None:
    c.setFont("Helvetica", 7)
    c.setFillColor(SOFT)
    c.drawCentredString(W / 2, 28, "SYNTHETIC DOCUMENT. Invented companies, containers and amounts.")


def invoice_pdf(p: Printed) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=letter, invariant=1)
    c.setTitle(f"Invoice {p.invoice_number}")
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(LEFT, H - 60, p.carrier)
    c.setFont("Helvetica", 9)
    role = {"nvocc": "Non-vessel-operating common carrier (NVOCC)", "terminal": "Marine terminal operator"}
    c.drawString(LEFT, H - 75, role.get(p.biller_role, "Ocean common carrier"))
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(RIGHT, H - 60, "DEMURRAGE INVOICE")
    c.setLineWidth(1.4)
    c.line(LEFT, H - 86, RIGHT, H - 86)
    c.setFont("Helvetica", 9)
    c.drawString(LEFT, H - 102, f"Billed to: {p.importer}")
    c.drawRightString(RIGHT, H - 102, f"Terminal: {p.terminal}")

    # Two columns of boxed fields, like the header of a bill of lading.
    top, row_h, col_w = H - 116, 31, (RIGHT - LEFT) / 2
    rows = invoice_fields(p)
    for i, (_, label, value) in enumerate(rows):
        x, y = LEFT + (i % 2) * col_w, top - (i // 2 + 1) * row_h
        c.setStrokeColor(RULE)
        c.setLineWidth(0.6)
        c.rect(x, y, col_w, row_h)
        c.setFillColor(SOFT)
        c.setFont("Helvetica", 7)
        c.drawString(x + 6, y + 20, label)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(x + 6, y + 7, value)

    y = top - ((len(rows) + 1) // 2) * row_h - 28
    columns = [(LEFT + 6, "Charged from"), (170, "Charged to"), (300, "Days"), (430, "Rate per day"),
               (RIGHT - 6, "Amount")]
    c.setFont("Helvetica-Bold", 8)
    _row(c, y, columns, [t for _, t in columns])
    c.line(LEFT, y - 6, RIGHT, y - 6)
    c.setFont("Helvetica", 9.5)
    for run in p.runs:
        y -= 20
        _row(c, y, columns, [fmt_date(run.first), fmt_date(run.last), str(run.count), fmt_money(run.rate),
                             fmt_money(run.amount)])
    y -= 12
    c.line(LEFT, y, RIGHT, y)
    y -= 17
    c.setFont("Helvetica-Bold", 11)
    c.drawString(LEFT + 6, y, "Total amount due")
    c.drawRightString(RIGHT - 6, y, fmt_money(p.total))

    y -= 34
    for _, text in invoice_notes(p):
        for part in simpleSplit(text, "Helvetica", 8.5, RIGHT - LEFT - 12):
            c.setFont("Helvetica", 8.5)
            c.drawString(LEFT + 6, y, part)
            y -= 12
        y -= 3
    if p.hidden_text:
        c.setFillColor(white)
        c.setFont("Helvetica", 3)
        c.drawString(LEFT, 48, p.hidden_text)
    _footer(c)
    c.save()
    data = buf.getvalue()
    return _scan(data, p.invoice_number) if p.scanned else data


def _row(c: Canvas, y: float, columns: list[tuple[float, str]], values: list[str]) -> None:
    for i, ((x, _), value) in enumerate(zip(columns, values, strict=True)):
        (c.drawRightString if i >= 2 else c.drawString)(x, y, value)


def _scan(data: bytes, seed: str) -> bytes:
    """Replaces the page with a slightly crooked, grainy picture of itself, so no text layer is left."""
    rng = random.Random(seed)
    with PDFIUM:
        doc = pdfium.PdfDocument(data)
        image = doc[0].render(scale=200 / 72).to_pil().convert("L")
        doc.close()
    image = image.rotate(rng.uniform(-0.7, 0.7), expand=False, fillcolor=250, resample=Image.Resampling.BICUBIC)
    noise = Image.frombytes("L", image.size, rng.randbytes(image.width * image.height))
    image = Image.blend(image.filter(ImageFilter.GaussianBlur(0.5)), noise, 0.06)
    jpeg = io.BytesIO()
    image.save(jpeg, "JPEG", quality=80)
    jpeg.seek(0)
    out = io.BytesIO()
    c = Canvas(out, pagesize=letter, invariant=1)
    c.drawImage(ImageReader(jpeg), 0, 0, W, H)
    c.save()
    return out.getvalue()


def contract_pdf(s: Scenario) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=letter, invariant=1)
    number = s.records["get_contract_clause"]["terms"]["contract_number"]
    c.setTitle(f"Service contract {number}")
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(LEFT, H - 64, f"Service contract {number}")
    c.setFont("Helvetica", 9.5)
    c.drawString(LEFT, H - 82, f"Between {s.printed.carrier} and {s.printed.importer}")
    y = H - 122
    c.setFont("Helvetica-Bold", 11)
    c.drawString(LEFT, y, "4. Free time and demurrage")
    for clause in s.records["get_contract_clause"]["clauses"]:
        y -= 24
        c.setFont("Helvetica-Bold", 10)
        c.drawString(LEFT, y, clause["section"])
        c.setFont("Helvetica", 10)
        for part in simpleSplit(clause["text"], "Helvetica", 10, RIGHT - LEFT - 34):
            c.drawString(LEFT + 34, y, part)
            y -= 14
    _footer(c)
    c.save()
    return buf.getvalue()
