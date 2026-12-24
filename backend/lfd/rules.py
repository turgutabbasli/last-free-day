"""The rule engine. Plain code, no model: the same inputs always give the same position.

The engine builds the correct schedule from the contract and the evidence without looking at the
invoice's own free time, then compares it with what was billed, day by day.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from . import regs
from .domain import (
    Audit,
    DayStatus,
    DayVerdict,
    Deadline,
    Decision,
    Evidence,
    Ground,
    GroundKind,
    Invoice,
    OpenQuestion,
    SourceStatus,
)

ZERO = Decimal(0)
# Without these nothing can be computed, so a doubtful reading goes to a person.
CRITICAL_FIELDS = {"invoice_date", "lines", "total_due"}

TITLES = {
    "TERMINAL_CLOSED": "Billed while the terminal was closed",
    "HOLIDAY": "Billed on an excluded holiday",
    "FREE_TIME": "Billed during free time",
    "NOT_AVAILABLE": "Billed before free time could start",
    "AFTER_PICKUP": "Billed after the container left",
    "WRONG_RATE": "Billed at the wrong daily rate",
}


def missing_items(inv: Invoice) -> list[tuple[str, str, str]]:
    """Required items the invoice lacks, as (field, paragraph, plain name).

    A field we failed to confirm is not reported as missing: that would be a claim we cannot support.
    """
    out = []
    for field, (paragraph, name) in regs.REQUIRED_IMPORT_FIELDS.items():
        source = "lines" if field == "rates" else field
        if source in inv.unconfirmed:
            continue
        value = getattr(inv, source)
        if field == "rates" and inv.lines:
            value = None if any(line.rate is None for line in inv.lines) else inv.lines
        if value is None or value == [] or value == "":
            out.append((field, paragraph, name))
    # 541.6(d)(3) asks for timeframes that comply with the part, not just any timeframe.
    if inv.request_days is not None and inv.request_days < regs.REQUEST_MIN_DAYS:
        out.append(("request_days", "541.6(d)(3)", "a compliant timeframe to request relief"))
    if inv.resolve_days is not None and inv.resolve_days > regs.RESOLVE_MAX_DAYS:
        out.append(("resolve_days", "541.6(d)(3)", "a compliant timeframe for resolving a request"))
    return out


def _late_ground(inv: Invoice, ev: Evidence, billed: Decimal) -> Ground | None:
    if inv.invoice_date is None or not inv.lines or {"invoice_date", "lines"} & inv.unconfirmed:
        return None
    if inv.biller_role == "nvocc":
        start, section, what = ev.upstream_invoice_date, "541.7(b)", "the invoice the NVOCC received"
        if start is None:
            return None
    else:
        start = max(line.last for line in inv.lines)
        section, what = "541.7(a)", "the last charged day"
    gap = (inv.invoice_date - start).days
    if gap <= regs.ISSUE_LIMIT_DAYS:
        return None
    return Ground(
        code="LATE_INVOICE", kind=GroundKind.RULE, title="Invoice issued too late", amount=billed,
        cites=[section],
        explanation=f"The invoice was issued {gap} calendar days after {what} ({start.isoformat()}). "
                    f"The limit is {regs.ISSUE_LIMIT_DAYS}.",
    )


def _missing_ground(inv: Invoice, billed: Decimal) -> Ground | None:
    missing = missing_items(inv)
    if not missing:
        return None
    names = ", ".join(name for _, _, name in missing)
    return Ground(
        code="MISSING_INFO", kind=GroundKind.RULE, title="Required information is missing", amount=billed,
        cites=["541.5", *dict.fromkeys(p for _, p, _ in missing)], curable=True,
        explanation=f"Missing: {names}. There is no obligation to pay this invoice as issued. The carrier may "
                    "send a corrected invoice, so this does not cancel the fee for good.",
    )


class _Schedule:
    """What each day of the stay should have cost."""

    def __init__(self, inv: Invoice, ev: Evidence, last_day: date):
        self.owed: dict[date, Decimal] = {}
        self.why_not: dict[date, str] = {}
        assert ev.terms is not None
        available = ev.local_date(ev.available_at) or inv.availability_date
        self.gate_out = ev.local_date(ev.gate_out_at)
        self.available = available
        if available is None:
            return
        start = available + timedelta(ev.terms.start_offset_days)
        first = min([start, *(line.first for line in inv.lines)])
        free_left = ev.terms.free_days + ev.extra_free_days
        chargeable = 0
        for n in range((last_day - first).days + 1):
            day = first + timedelta(n)
            if day < start:
                self.why_not[day] = "NOT_AVAILABLE"
            elif self.gate_out and day > self.gate_out:
                self.why_not[day] = "AFTER_PICKUP"
            elif ev.terms.excludes_closures and day in ev.closed_days:
                self.why_not[day] = "TERMINAL_CLOSED"
            elif ev.terms.excludes_holidays and day in ev.holiday_days:
                self.why_not[day] = "HOLIDAY"
            elif free_left > 0:
                free_left -= 1
                self.why_not[day] = "FREE_TIME"
            else:
                chargeable += 1
                self.owed[day] = ev.terms.rate_for(chargeable)


def _open_questions(inv: Invoice, ev: Evidence) -> list[OpenQuestion]:
    ask = SourceStatus.NOT_ASKED
    out = []
    if ev.contract == ask:
        out.append(OpenQuestion(tool="get_contract_clause", why="Free days, rates and excluded days are unknown."))
    if ev.events == ask:
        out.append(OpenQuestion(tool="get_container_events",
                                why="Availability and pickup dates decide which days can be billed."))
    if ev.closures == ask:
        out.append(OpenQuestion(tool="get_terminal_closures", why="A closed terminal could remove billed days."))
    if ev.holidays == ask and (ev.terms is None or ev.terms.excludes_holidays):
        out.append(OpenQuestion(tool="get_holiday_calendar", why="The contract may exclude holidays."))
    if ev.messages == ask:
        why = ("The date of the invoice the NVOCC received decides whether this one is late."
               if inv.biller_role == "nvocc" else "The carrier may have granted extra free days in writing.")
        out.append(OpenQuestion(tool="get_past_messages", why=why))
    return out


def _deadlines(inv: Invoice) -> list[Deadline]:
    out = []
    if inv.invoice_date and "invoice_date" not in inv.unconfirmed:
        window = max(regs.REQUEST_MIN_DAYS, inv.request_days or 0)
        out.append(Deadline(name="Request relief by", day=inv.invoice_date + timedelta(window)))
    if inv.due_date and "due_date" not in inv.unconfirmed:
        out.append(Deadline(name="Invoice due", day=inv.due_date))
    return sorted(out, key=lambda d: d.day)


def audit(inv: Invoice, ev: Evidence) -> Audit:
    """The position supported by this invoice and this evidence."""
    billed_by_day: dict[date, Decimal] = {}
    for line in inv.lines:
        for day in line.days():
            billed_by_day[day] = billed_by_day.get(day, ZERO) + line.per_day()
    line_sum = sum(billed_by_day.values(), ZERO)
    billed = inv.total_due if inv.total_due is not None else line_sum
    deadlines = _deadlines(inv)

    doubtful = CRITICAL_FIELDS & inv.unconfirmed
    if doubtful:
        return Audit(
            decision=Decision.NEED_EVIDENCE, billed=billed, contested=ZERO, accepted=ZERO, open=billed,
            argued=ZERO, deadlines=deadlines,
            days=[DayVerdict(day=d, status=DayStatus.UNKNOWN, billed=b, owed=None)
                  for d, b in sorted(billed_by_day.items())],
            notes=["A person must confirm these invoice fields: " + ", ".join(sorted(doubtful)) + "."],
        )

    rule_grounds = [g for g in (_late_ground(inv, ev, billed), _missing_ground(inv, billed)) if g]
    days, line_grounds, notes = _compare_days(inv, ev, billed_by_day)

    if inv.unconfirmed:
        notes.append("Could not confirm these invoice fields: " + ", ".join(sorted(inv.unconfirmed)) + ".")
    if inv.biller_role == "nvocc" and ev.upstream_invoice_date is None:
        notes.append("The 541.7(b) time limit was not checked: the date of the invoice the NVOCC received is "
                     "unknown.")

    if rule_grounds:
        # The whole invoice falls, so no further evidence can change the result.
        for verdict in days:
            if verdict.billed > 0:
                verdict.status, verdict.owed = DayStatus.CONTESTED, ZERO
                verdict.reasons = [g.code for g in rule_grounds] + verdict.reasons
        return Audit(
            decision=Decision.DISPUTE_FULL, billed=billed, contested=billed, accepted=ZERO, open=ZERO,
            argued=ZERO, grounds=rule_grounds + line_grounds, days=days, deadlines=deadlines, notes=notes,
        )

    contested = sum((g.amount for g in line_grounds), ZERO)
    if billed > line_sum:
        extra = billed - line_sum
        contested += extra
        line_grounds.append(Ground(
            code="WRONG_TOTAL", kind=GroundKind.CONTRACT, title="Total is higher than the billed days",
            amount=extra, explanation=f"The daily charges add up to {line_sum}, but the total due is {billed}."))
    elif billed < line_sum:
        # Never contest more than was asked for.
        contested = max(ZERO, contested - (line_sum - billed))
        notes.append(f"The total due ({billed}) is lower than the daily charges ({line_sum}).")
    unknown = sum((d.billed for d in days if d.status == DayStatus.UNKNOWN), ZERO)
    unknown = min(unknown, billed - contested)
    questions = _open_questions(inv, ev)

    if questions or (unknown > 0 and contested == 0):
        decision = Decision.NEED_EVIDENCE
    elif contested == 0:
        decision = Decision.PAY
    elif contested == billed:
        decision = Decision.DISPUTE_FULL
    else:
        decision = Decision.DISPUTE_PART
    argued = sum((g.amount for g in line_grounds if g.kind == GroundKind.REASONABLENESS), ZERO)
    return Audit(
        decision=decision, billed=billed, contested=contested, accepted=billed - contested - unknown,
        open=unknown, argued=min(argued, contested), grounds=line_grounds, days=days,
        open_questions=questions, deadlines=deadlines, notes=notes,
    )


def _compare_days(inv: Invoice, ev: Evidence, billed_by_day: dict[date, Decimal]
                  ) -> tuple[list[DayVerdict], list[Ground], list[str]]:
    if not billed_by_day:
        return [], [], []
    notes: list[str] = []
    gate_out = ev.local_date(ev.gate_out_at)
    available = ev.local_date(ev.available_at) or inv.availability_date
    last_day = max([*billed_by_day, *([gate_out] if gate_out else [])])
    first_day = min([*billed_by_day, *([available] if available else [])])
    span = [first_day + timedelta(n) for n in range((last_day - first_day).days + 1)]

    if ev.terms is None or available is None or ev.events != SourceStatus.KNOWN:
        what = "contract terms" if ev.terms is None else "container events"
        notes.append(f"Billed days cannot be checked without the {what}.")
        return ([_unchecked(d, billed_by_day) for d in span], [], notes)

    schedule = _Schedule(inv, ev, last_day)
    # A source that could still remove a billed day keeps that day open instead of accepted.
    blind = ((ev.terms.excludes_closures and ev.closures != SourceStatus.KNOWN)
             or (ev.terms.excludes_holidays and ev.holidays != SourceStatus.KNOWN))
    if blind:
        notes.append("Closure or holiday records are not available, so days that depend on them stay open.")

    verdicts: list[DayVerdict] = []
    hits: dict[str, list[tuple[date, Decimal]]] = {}
    for day in span:
        billed = billed_by_day.get(day, ZERO)
        if billed == 0:
            reason = schedule.why_not.get(day)
            missed = day in schedule.owed
            if missed:
                notes.append(f"{day.isoformat()} was chargeable but not billed.")
            verdicts.append(DayVerdict(day=day, status=DayStatus.FREE, reasons=[reason] if reason else []))
            continue
        if day in schedule.why_not:
            reason = schedule.why_not[day]
            hits.setdefault(reason, []).append((day, billed))
            verdicts.append(DayVerdict(day=day, status=DayStatus.CONTESTED, billed=billed, reasons=[reason]))
            continue
        owed = schedule.owed[day]
        if day in ev.closed_days:  # here the contract does not exclude closures
            hits.setdefault("COULD_NOT_COLLECT", []).append((day, billed))
            verdicts.append(DayVerdict(day=day, status=DayStatus.CONTESTED, billed=billed,
                                       reasons=["COULD_NOT_COLLECT"]))
        elif billed > owed:
            hits.setdefault("WRONG_RATE", []).append((day, billed - owed))
            verdicts.append(DayVerdict(day=day, status=DayStatus.CONTESTED, billed=billed, owed=owed,
                                       reasons=["WRONG_RATE"]))
        elif blind:
            verdicts.append(DayVerdict(day=day, status=DayStatus.UNKNOWN, billed=billed, owed=None))
        else:
            if billed < owed:
                notes.append(f"{day.isoformat()} was billed below the contract rate ({billed} instead of {owed}).")
            verdicts.append(DayVerdict(day=day, status=DayStatus.CHARGED, billed=billed, owed=billed))
    return verdicts, [_day_ground(code, found, ev) for code, found in hits.items()], notes


def _unchecked(day: date, billed_by_day: dict[date, Decimal]) -> DayVerdict:
    billed = billed_by_day.get(day, ZERO)
    if billed:
        return DayVerdict(day=day, status=DayStatus.UNKNOWN, billed=billed, owed=None)
    return DayVerdict(day=day, status=DayStatus.FREE)


def _day_ground(code: str, found: list[tuple[date, Decimal]], ev: Evidence) -> Ground:
    days = [d for d, _ in found]
    amount = sum((a for _, a in found), ZERO)
    listed = ", ".join(d.isoformat() for d in days)
    if code == "COULD_NOT_COLLECT":
        return Ground(
            code=code, kind=GroundKind.REASONABLENESS, title="The container could not be collected",
            amount=amount, days=days, cites=["545.5(c)(2)(i)"],
            explanation=f"The terminal was closed on {listed}. The contract does not exclude closed days, so this "
                        "is an argument about reasonableness, not an automatic win.")
    assert ev.terms is not None
    return Ground(code=code, kind=GroundKind.CONTRACT, title=TITLES[code], amount=amount, days=days,
                  explanation=f"{TITLES[code]}: {listed}. Compared with contract {ev.terms.contract_number}.")
