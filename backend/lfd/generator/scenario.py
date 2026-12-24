"""Scenario building blocks: what is printed, what the sources know, and the right answer."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

D = Decimal

# Real port cities, invented terminals and companies.
PORTS = [
    ("Los Angeles, CA", "America/Los_Angeles", "Pier Kestrel Terminal"),
    ("Savannah, GA", "America/New_York", "Marshlight Container Yard"),
    ("Houston, TX", "America/Chicago", "Bayou Lantern Terminal"),
    ("Newark, NJ", "America/New_York", "Tern Point Terminal"),
]
CARRIERS = ["Halvorsen Tide Line", "Blue Meridian Shipping", "Osprey & Vale Lines", "Corrigan Ocean Transport"]
IMPORTERS = ["Juniper Home Goods LLC", "Ridgeway Tile Imports", "Paper Fox Toys Inc.", "Solano Garden Supply"]


@dataclass
class BilledRun:
    first: date
    last: date
    rate: Decimal

    @property
    def count(self) -> int:
        return (self.last - self.first).days + 1

    @property
    def amount(self) -> Decimal:
        return self.rate * self.count


@dataclass
class Printed:
    """The invoice as printed. A key in `omit` leaves out both the label and the value."""

    carrier: str
    importer: str
    terminal: str
    port: str
    biller_role: str
    invoice_number: str
    bill_of_lading: str
    container_number: str
    contract_number: str
    invoice_date: date
    due_date: date
    free_days: int
    free_start: date
    free_end: date
    available: date
    runs: list[BilledRun]
    total: Decimal
    request_days: int = 30
    resolve_days: int = 30
    omit: set[str] = field(default_factory=set)
    hidden_text: str | None = None
    scanned: bool = False


@dataclass
class Truth:
    """The right answer, fixed by whoever wrote the scenario."""

    decision: str
    contested: Decimal
    argued: Decimal = D(0)


@dataclass
class Suggested:
    """A prepared carrier message. The visitor can send it with one click."""

    label: str
    text: str
    attach: str | None = None


@dataclass
class Scenario:
    id: str
    title: str
    family: str
    printed: Printed
    records: dict[str, Any]
    truth: Truth
    port_tz: str
    today: date
    traps: list[str] = field(default_factory=list)
    corrected: Printed | None = None
    corrected_truth: Truth | None = None
    replied_truth: Truth | None = None  # the right answer after the first suggested reply
    suggested: list[Suggested] = field(default_factory=list)


def utc_stamp(day: date, hour: int, tz: str) -> str:
    """Local wall time at the port, written the way the event feed sends it: in UTC."""
    return datetime.combine(day, time(hour), ZoneInfo(tz)).astimezone(UTC).isoformat()


def records(*, tz: str, contract_number: str, free_days: int, tiers: list[tuple[int, Decimal]],
            available: date, gate_out: date, gate_out_hour: int = 11, excludes_closures: bool = False,
            excludes_holidays: bool = False, closures: dict[date, str] | None = None,
            holidays: dict[date, str] | None = None, messages: list[dict[str, Any]] | None = None,
            documents: dict[str, Any] | None = None) -> dict[str, Any]:
    steps = "; ".join(f"from chargeable day {n}, USD {rate:.2f} per day" for n, rate in tiers)

    def clause(section: str, topic: str, text: str) -> dict[str, str]:
        return {"section": section, "topic": topic, "text": text}

    clauses = [
        clause("4.1", "free_time", f"Free time is {free_days} calendar days. It starts on the day after the "
                                   "container becomes available for pickup."),
        clause("4.2", "rates", "After free time, daily charges apply through and including the day of gate-out: "
                               f"{steps}."),
    ]
    if excludes_closures:
        clauses.append(clause("4.3", "closures", "Days on which the terminal is closed for container pickup count "
                                                 "neither as free time nor as chargeable days."))
    if excludes_holidays:
        clauses.append(clause("4.4", "holidays", "Federal holidays count neither as free time nor as chargeable "
                                                 "days."))
    return {
        "get_contract_clause": {
            "clauses": clauses,
            "terms": {"contract_number": contract_number, "free_days": free_days,
                      "excludes_closures": excludes_closures, "excludes_holidays": excludes_holidays,
                      "tiers": [{"from_day": n, "rate": str(rate)} for n, rate in tiers]},
        },
        "get_container_events": {"events": [
            {"type": "discharged", "at": utc_stamp(available - timedelta(1), 9, tz)},
            {"type": "available", "at": utc_stamp(available, 8, tz)},
            {"type": "gate_out", "at": utc_stamp(gate_out, gate_out_hour, tz)},
        ]},
        "get_terminal_closures": {"closures": [
            {"day": d.isoformat(), "reason": why} for d, why in sorted((closures or {}).items())]},
        "get_holiday_calendar": {"holidays": [
            {"day": d.isoformat(), "name": name} for d, name in sorted((holidays or {}).items())]},
        "get_past_messages": {"messages": messages or []},
        "documents": documents or {},
    }


def identity(rng: random.Random, n: int) -> dict[str, str]:
    port, tz, terminal = rng.choice(PORTS)
    return {
        "carrier": rng.choice(CARRIERS), "importer": rng.choice(IMPORTERS), "terminal": terminal, "port": port,
        "tz": tz, "invoice_number": f"DEM-{26000 + n}", "bill_of_lading": f"SYN{rng.randrange(10**7, 10**8)}",
        "container_number": f"SYNU{rng.randrange(10**6, 10**7)}",
        "contract_number": f"SC-{rng.randrange(1000, 9999)}",
    }
