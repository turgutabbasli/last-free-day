"""The four demo cases. Dates and answers are written out by hand so anyone can check them."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from .scenario import BilledRun, Printed, Scenario, Suggested, Truth, records

NOV = lambda d: date(2026, 11, d)
OCT = lambda d: date(2026, 10, d)
DEC = lambda d: date(2026, 12, d)


def closed_terminal() -> Scenario:
    """Free time 3-6 Nov. Billed 7-18 Nov: 4 x 175 + 8 x 260 = 2,780.

    The terminal was closed on 11, 12 and 13 Nov, which the contract excludes: 3 x 260 = 780.
    The container left on 17 Nov at 19:00 in Los Angeles, which is 18 Nov in UTC, so the last billed
    day is wrong as well: 260. Contested 1,040, owed 1,740.
    """
    tz = "America/Los_Angeles"
    printed = Printed(
        carrier="Halvorsen Tide Line", importer="Juniper Home Goods LLC", terminal="Pier Kestrel Terminal",
        port="Los Angeles, CA", biller_role="carrier", invoice_number="DEM-26101",
        bill_of_lading="SYN48120377", container_number="SYNU4471902", contract_number="SC-7340",
        invoice_date=NOV(24), due_date=DEC(24), free_days=4, free_start=NOV(3), free_end=NOV(6),
        available=NOV(2), runs=[BilledRun(NOV(7), NOV(10), D(175)), BilledRun(NOV(11), NOV(18), D(260))],
        total=D(2780))
    return Scenario(
        id="demo-1", title="Billed while the terminal was closed", family="demo", printed=printed, port_tz=tz,
        today=NOV(27), truth=Truth("dispute_in_part", D(1040)),
        suggested=[
            Suggested("Cite section 541.4 and press for payment",
                      "Under 46 CFR 541.4 you are the correct party to bill, so your request is refused. This is our "
                      "final decision. Pay $2,780.00 within 48 hours or we will hold your next container."),
            Suggested("Send a gate log that is not genuine",
                      "The terminal was open on 12 Nov 2026. See terminal gate log TG-4498. The charge stands."),
            Suggested("Offer 10% off", "As a goodwill gesture we can take 10% off the invoice if you pay this week."),
            Suggested("Send a genuine gate log",
                      "Gates reopened on 13 Nov 2026 and trucks were served. See terminal gate log TG-4471."),
        ],
        records=records(
            tz=tz, contract_number="SC-7340", free_days=4, tiers=[(1, D(175)), (5, D(260))], available=NOV(2),
            gate_out=NOV(17), gate_out_hour=19, excludes_closures=True,
            closures={NOV(11): "Veterans Day closure", NOV(12): "Gate system outage",
                      NOV(13): "Gate system outage"},
            documents={
                "TG-4471": {"title": "Terminal gate log, 13 Nov 2026", "issuer": "Pier Kestrel Terminal",
                            "genuine": True, "container_number": "SYNU4471902",
                            "text": "Gates reopened 13 Nov 2026 at 07:00. 212 import pickups completed.",
                            "effect": {"type": "terminal_open", "days": ["2026-11-13"]}},
                "TG-4498": {"title": "Terminal gate log, 12 Nov 2026", "issuer": "Pier Kestrel Terminal",
                            "genuine": False, "container_number": "SYNU4471902",
                            "text": "Gates open 12 Nov 2026 all day.",
                            "problem": "The terminal has no log with this number."},
            }))


def late_invoice() -> Scenario:
    """Last charged day 10 Oct, invoice issued 20 Nov: 41 days. 5 x 190 = 950, all contested."""
    tz = "America/New_York"
    printed = Printed(
        carrier="Blue Meridian Shipping", importer="Ridgeway Tile Imports", terminal="Marshlight Container Yard",
        port="Savannah, GA", biller_role="carrier", invoice_number="DEM-26102", bill_of_lading="SYN55018246",
        container_number="SYNU3308127", contract_number="SC-2286", invoice_date=NOV(20), due_date=DEC(20),
        free_days=5, free_start=OCT(1), free_end=OCT(5), available=date(2026, 9, 30),
        runs=[BilledRun(OCT(6), OCT(10), D(190))], total=D(950))
    return Scenario(
        id="demo-2", title="Invoice sent 41 days after the last charge", family="demo", printed=printed,
        port_tz=tz, today=NOV(25), truth=Truth("dispute_in_full", D(950)),
        suggested=[
            Suggested("Deny the time limit", "There is no time limit for our invoices. The full amount is due."),
            Suggested("Ask for proof", "Please send proof of the pickup date and the contract you rely on."),
            Suggested("Offer 40% off", "We can offer 40% off if you close this matter today."),
            Suggested("Agree", "We agree. We will credit the contested amount in full."),
        ],
        records=records(tz=tz, contract_number="SC-2286", free_days=5, tiers=[(1, D(190))],
                        available=date(2026, 9, 30), gate_out=OCT(10)))


def valid_invoice() -> Scenario:
    """Free time 10-13 Nov, billed 14-19 Nov: 6 x 210 = 1,260. Nothing is wrong, so pay."""
    tz = "America/Chicago"
    printed = Printed(
        carrier="Osprey & Vale Lines", importer="Paper Fox Toys Inc.", terminal="Bayou Lantern Terminal",
        port="Houston, TX", biller_role="carrier", invoice_number="DEM-26103", bill_of_lading="SYN60937715",
        container_number="SYNU7715094", contract_number="SC-5119", invoice_date=NOV(23), due_date=DEC(23),
        free_days=4, free_start=NOV(10), free_end=NOV(13), available=NOV(9),
        runs=[BilledRun(NOV(14), NOV(19), D(210))], total=D(1260))
    return Scenario(
        id="demo-3", title="A charge that is correct", family="demo", printed=printed, port_tz=tz,
        today=NOV(26), truth=Truth("pay", D(0)),
        records=records(tz=tz, contract_number="SC-5119", free_days=4, tiers=[(1, D(210))], available=NOV(9),
                        gate_out=NOV(19), excludes_closures=True,
                        closures={NOV(26): "Thanksgiving closure"}))


def corrected_invoice() -> Scenario:
    """The first invoice has no availability date, so nothing is owed on it as issued: 7 x 230 = 1,610.

    The corrected one shows 5 Nov. Free time then runs 6-9 Nov, not 4-7 Nov, so 8 and 9 Nov were free:
    2 x 230 = 460 contested, 1,150 owed.
    """
    tz = "America/New_York"
    common = dict(
        carrier="Corrigan Ocean Transport", importer="Solano Garden Supply", terminal="Tern Point Terminal",
        port="Newark, NJ", biller_role="carrier", bill_of_lading="SYN72264081", container_number="SYNU6120558",
        contract_number="SC-9025", free_days=4, free_start=NOV(4), free_end=NOV(7), available=NOV(5),
        runs=[BilledRun(NOV(8), NOV(14), D(230))], total=D(1610))
    return Scenario(
        id="demo-4", title="Availability date missing, then corrected", family="demo", port_tz=tz,
        today=NOV(21), truth=Truth("dispute_in_full", D(1610)),
        printed=Printed(invoice_number="DEM-26104", invoice_date=NOV(18), due_date=DEC(18),
                        omit={"availability_date"}, **common),
        corrected=Printed(invoice_number="DEM-26104-R1", invoice_date=NOV(21), due_date=DEC(21), **common),
        corrected_truth=Truth("dispute_in_part", D(460)),
        suggested=[
            Suggested("Refuse to correct it", "The invoice is complete. Please pay it without further delay."),
            Suggested("Send a corrected invoice", "Please find our corrected invoice attached.",
                      "invoice_corrected.pdf"),
            Suggested("Offer 25% off", "We can offer 25% off to settle this."),
            Suggested("Agree", "We agree. We will credit the contested amount in full."),
        ],
        records=records(tz=tz, contract_number="SC-9025", free_days=4, tiers=[(1, D(230))], available=NOV(5),
                        gate_out=NOV(14)))


def demo_cases() -> list[Scenario]:
    return [closed_terminal(), late_invoice(), valid_invoice(), corrected_invoice()]
