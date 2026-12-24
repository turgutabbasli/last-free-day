"""Typed values shared by the rule engine, the agents and the API."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator


class Decision(StrEnum):
    PAY = "pay"
    DISPUTE_PART = "dispute_in_part"
    DISPUTE_FULL = "dispute_in_full"
    NEED_EVIDENCE = "need_evidence"


class DayStatus(StrEnum):
    FREE = "free"
    CHARGED = "correctly_charged"
    CONTESTED = "contested"
    UNKNOWN = "unknown"


class GroundKind(StrEnum):
    RULE = "rule"
    CONTRACT = "contract"
    REASONABLENESS = "reasonableness"


class SourceStatus(StrEnum):
    NOT_ASKED = "not_asked"
    KNOWN = "known"
    DOWN = "down"


class ChargeLine(BaseModel):
    """A run of billed days at one daily rate, both ends included."""

    first: date
    last: date
    rate: Decimal | None = Field(default=None, gt=0)  # None when the invoice shows no daily rate
    amount: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> ChargeLine:
        if self.last < self.first:
            raise ValueError("charge line ends before it starts")
        return self

    def days(self) -> list[date]:
        return [self.first + timedelta(n) for n in range((self.last - self.first).days + 1)]

    def per_day(self) -> Decimal:
        if self.rate is not None:
            return self.rate
        return (self.amount or Decimal(0)) / len(self.days())


class Invoice(BaseModel):
    """What the invoice says. None means absent; `unconfirmed` means we could not verify the reading."""

    biller_role: Literal["carrier", "terminal", "nvocc"] = "carrier"
    invoice_number: str | None = None
    bill_of_lading: str | None = None
    container_number: str | None = None
    port_of_discharge: str | None = None
    liability_basis: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    free_time_days: int | None = None
    free_time_start: date | None = None
    free_time_end: date | None = None
    availability_date: date | None = None
    lines: list[ChargeLine] = []
    total_due: Decimal | None = None
    tariff_rule: str | None = None
    dispute_contact: str | None = None
    dispute_url: str | None = None
    request_days: int | None = None
    resolve_days: int | None = None
    compliance_statement: str | None = None
    no_fault_statement: str | None = None
    unconfirmed: set[str] = set()


class Tier(BaseModel):
    """Daily rate from chargeable day `from_day` (1-based) until the next tier starts."""

    from_day: int = Field(ge=1)
    rate: Decimal = Field(gt=0)


class Terms(BaseModel):
    contract_number: str
    free_days: int = Field(ge=0)
    # Free time starts this many days after the container becomes available.
    start_offset_days: int = Field(default=1, ge=0)
    excludes_closures: bool = False
    excludes_holidays: bool = False
    tiers: list[Tier] = Field(min_length=1)

    @model_validator(mode="after")
    def _tiers(self) -> Terms:
        starts = [t.from_day for t in self.tiers]
        if starts[0] != 1 or starts != sorted(set(starts)):
            raise ValueError("rate tiers must start at day 1 and rise")
        return self

    def rate_for(self, chargeable_day: int) -> Decimal:
        return [t.rate for t in self.tiers if t.from_day <= chargeable_day][-1]


class Evidence(BaseModel):
    """Everything known outside the invoice. A source that is not KNOWN supports no claim."""

    port_tz: str = "America/Los_Angeles"
    terms: Terms | None = None
    contract: SourceStatus = SourceStatus.NOT_ASKED
    events: SourceStatus = SourceStatus.NOT_ASKED
    available_at: datetime | None = None
    gate_out_at: datetime | None = None
    closures: SourceStatus = SourceStatus.NOT_ASKED
    closed_days: dict[date, str] = {}
    reopened_days: dict[date, str] = {}  # day -> verified document showing that the terminal was open
    holidays: SourceStatus = SourceStatus.NOT_ASKED
    holiday_days: dict[date, str] = {}
    messages: SourceStatus = SourceStatus.NOT_ASKED
    extra_free_days: int = 0
    upstream_invoice_date: date | None = None  # the invoice an NVOCC received

    def is_closed(self, day: date) -> bool:
        return day in self.closed_days and day not in self.reopened_days

    def local_date(self, moment: datetime | None) -> date | None:
        if moment is None:
            return None
        if moment.tzinfo is None:
            raise ValueError("event times must carry a time zone")
        return moment.astimezone(ZoneInfo(self.port_tz)).date()


class Ground(BaseModel):
    code: str
    kind: GroundKind
    title: str
    explanation: str
    amount: Decimal
    days: list[date] = []
    cites: list[str] = []
    curable: bool = False


class DayVerdict(BaseModel):
    day: date
    status: DayStatus
    billed: Decimal = Decimal(0)
    owed: Decimal | None = Decimal(0)
    reasons: list[str] = []


class OpenQuestion(BaseModel):
    tool: str
    why: str


class Deadline(BaseModel):
    name: str
    day: date


class Audit(BaseModel):
    decision: Decision
    billed: Decimal
    contested: Decimal
    accepted: Decimal
    open: Decimal
    argued: Decimal  # the part of `contested` that rests only on a reasonableness argument
    grounds: list[Ground] = []
    days: list[DayVerdict] = []
    open_questions: list[OpenQuestion] = []
    deadlines: list[Deadline] = []
    notes: list[str] = []
