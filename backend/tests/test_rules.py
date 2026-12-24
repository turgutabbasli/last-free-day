"""One test, at least, for every rule the engine applies. Expected numbers are worked out by hand."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from helpers import good_evidence, good_invoice

from lfd import regs
from lfd.domain import ChargeLine, DayStatus, Decision, GroundKind, SourceStatus, Tier
from lfd.rules import audit, missing_items

OCT = lambda d: date(2026, 10, d)


def codes(result):
    return [g.code for g in result.grounds]


def status(result, day):
    return next(d.status for d in result.days if d.day == day)


def test_correct_charge_is_paid():
    r = audit(good_invoice(), good_evidence())
    assert (r.decision, r.contested, r.accepted, r.open) == (Decision.PAY, 0, 500, 0)
    assert r.grounds == [] and r.open_questions == []
    assert status(r, OCT(5)) == DayStatus.FREE and status(r, OCT(6)) == DayStatus.CHARGED


# 541.7(a): 30 calendar days from the last charged day
@pytest.mark.parametrize(("gap", "decision"), [(30, Decision.PAY), (31, Decision.DISPUTE_FULL)])
def test_issue_limit(gap, decision):
    r = audit(good_invoice(invoice_date=OCT(10) + timedelta(gap)), good_evidence())
    assert r.decision == decision
    if gap == 31:
        assert r.contested == 500 and r.grounds[0].cites == ["541.7(a)"]
        assert not r.grounds[0].curable


def test_late_invoice_needs_no_more_evidence():
    r = audit(good_invoice(invoice_date=date(2026, 12, 1)), good_evidence(
        contract=SourceStatus.NOT_ASKED, terms=None) .model_copy(update={"terms": None}))
    assert r.decision == Decision.DISPUTE_FULL and r.open_questions == []


# 541.7(b): an NVOCC counts from the invoice it received
def test_nvocc_counts_from_upstream_invoice():
    inv = good_invoice(biller_role="nvocc", invoice_date=date(2026, 12, 1))
    on_time = audit(inv, good_evidence(upstream_invoice_date=date(2026, 11, 1)))
    late = audit(inv, good_evidence(upstream_invoice_date=OCT(31)))
    assert on_time.decision == Decision.PAY
    assert late.decision == Decision.DISPUTE_FULL and late.grounds[0].cites == ["541.7(b)"]


def test_nvocc_without_upstream_date_makes_no_late_claim():
    r = audit(good_invoice(biller_role="nvocc", invoice_date=date(2026, 12, 1)), good_evidence())
    assert codes(r) == [] and any("541.7(b)" in n for n in r.notes)


# 541.5 and 541.6: each required item
@pytest.mark.parametrize("field", [f for f in regs.REQUIRED_IMPORT_FIELDS if f not in {"lines", "rates"}])
def test_each_missing_item_removes_the_obligation(field):
    r = audit(good_invoice(**{field: None}), good_evidence())
    ground = r.grounds[0]
    assert r.decision == Decision.DISPUTE_FULL and r.contested == r.billed
    assert ground.code == "MISSING_INFO" and ground.curable and "corrected invoice" in ground.explanation
    assert ground.cites == ["541.5", regs.REQUIRED_IMPORT_FIELDS[field][0]]


def test_missing_charged_dates_and_missing_rate():
    assert [m[1] for m in missing_items(good_invoice(lines=[]))] == ["541.6(b)(8)", "541.6(c)(3)"]
    no_rate = [ChargeLine(first=OCT(6), last=OCT(10), amount=D(500))]
    r = audit(good_invoice(lines=no_rate), good_evidence())
    assert r.grounds[0].cites == ["541.5", "541.6(c)(3)"] and r.contested == 500


def test_unconfirmed_field_is_not_called_missing():
    inv = good_invoice(port_of_discharge=None, unconfirmed={"port_of_discharge"})
    r = audit(inv, good_evidence())
    assert missing_items(inv) == [] and any("port_of_discharge" in n for n in r.notes)


def test_unconfirmed_critical_field_goes_to_a_person():
    r = audit(good_invoice(unconfirmed={"total_due"}), good_evidence())
    assert r.decision == Decision.NEED_EVIDENCE and r.contested == 0 and r.open == r.billed


# 541.8 timeframes printed on the invoice
@pytest.mark.parametrize(("change", "bad"), [
    ({"request_days": 29}, True), ({"request_days": 30}, False), ({"request_days": 60}, False),
    ({"resolve_days": 31}, True), ({"resolve_days": 30}, False)])
def test_printed_timeframes_must_comply(change, bad):
    assert bool(missing_items(good_invoice(**change))) is bad


def test_request_deadline_is_never_shorter_than_30_days():
    def deadline(**c):
        return next(d.day for d in audit(good_invoice(**c), good_evidence()).deadlines if "relief" in d.name)
    assert deadline() == date(2026, 11, 19)
    assert deadline(request_days=10) == date(2026, 11, 19)
    assert deadline(request_days=45) == date(2026, 12, 4)


# Contract grounds
def test_closed_day_excluded_by_contract():
    r = audit(good_invoice(), good_evidence({"excludes_closures": True}, closed_days={OCT(8): "x"}))
    assert (r.decision, r.contested, r.accepted) == (Decision.DISPUTE_PART, 100, 400)
    assert codes(r) == ["TERMINAL_CLOSED"] and r.grounds[0].kind == GroundKind.CONTRACT
    assert status(r, OCT(8)) == DayStatus.CONTESTED


def test_closed_day_inside_free_time_extends_it():
    r = audit(good_invoice(), good_evidence({"excludes_closures": True}, closed_days={OCT(3): "x"}))
    assert codes(r) == ["FREE_TIME"] and r.contested == 100 and r.grounds[0].days == [OCT(6)]


def test_excluded_holiday():
    r = audit(good_invoice(), good_evidence({"excludes_holidays": True}, holiday_days={OCT(7): "x"}))
    assert codes(r) == ["HOLIDAY"] and r.contested == 100
    assert audit(good_invoice(), good_evidence(holiday_days={OCT(7): "x"})).decision == Decision.PAY


def test_more_free_days_in_contract_and_by_message():
    assert audit(good_invoice(), good_evidence({"free_days": 6})).contested == 200
    assert audit(good_invoice(), good_evidence(extra_free_days=1)).contested == 100


def test_days_after_pickup_use_the_port_time_zone():
    # 03:00 UTC on the 10th is 22:00 on the 9th in Chicago.
    r = audit(good_invoice(), good_evidence(gate_out_at=datetime.fromisoformat("2026-10-10T03:00+00:00")))
    assert codes(r) == ["AFTER_PICKUP"] and r.grounds[0].days == [OCT(10)]


def test_event_time_without_zone_is_refused():
    with pytest.raises(ValueError, match="time zone"):
        audit(good_invoice(), good_evidence(gate_out_at=datetime(2026, 10, 10, 3)))


def test_tiered_rate_and_wrong_rate():
    tiers = {"tiers": [Tier(from_day=1, rate=D(80)), Tier(from_day=4, rate=D(100))]}
    r = audit(good_invoice(), good_evidence(tiers))
    assert codes(r) == ["WRONG_RATE"] and r.contested == 60 and r.accepted == 440


def test_cents_are_exact():
    inv = good_invoice(lines=[ChargeLine(first=OCT(6), last=OCT(8), rate=D("0.10"))], total_due=D("0.30"))
    r = audit(inv, good_evidence({"tiers": [Tier(from_day=1, rate=D("0.10"))]},
                                 gate_out_at=datetime.fromisoformat("2026-10-08T17:00+00:00")))
    assert r.decision == Decision.PAY and r.accepted == D("0.30")


def test_total_higher_than_lines():
    r = audit(good_invoice(total_due=D(650)), good_evidence())
    assert codes(r) == ["WRONG_TOTAL"] and r.contested == 150


def test_total_lower_than_lines_never_contests_more_than_billed():
    late_pickup = datetime.fromisoformat("2026-10-06T17:00+00:00")  # 4 days, 400, after pickup
    r = audit(good_invoice(total_due=D(450)), good_evidence(gate_out_at=late_pickup))
    assert (r.contested, r.accepted) == (350, 100)


def test_underbilling_is_noted_and_never_hidden():
    r = audit(good_invoice(), good_evidence({"tiers": [Tier(from_day=1, rate=D(120))]}))
    assert r.decision == Decision.PAY and any("below the contract rate" in n for n in r.notes)


# 545.5: an argument, labelled as one
def test_closed_day_without_exclusion_is_only_an_argument():
    r = audit(good_invoice(), good_evidence(closed_days={OCT(8): "x"}))
    ground = r.grounds[0]
    assert ground.kind == GroundKind.REASONABLENESS and "not an automatic win" in ground.explanation
    assert r.argued == r.contested == 100 and ground.cites == ["545.5(c)(2)(i)"]


# Evidence that is missing lowers the claim
def test_open_questions_name_the_tools():
    na = SourceStatus.NOT_ASKED
    ev = good_evidence(contract=na, events=na, closures=na, holidays=na, messages=na)
    r = audit(good_invoice(), ev.model_copy(update={"terms": None}))
    assert r.decision == Decision.NEED_EVIDENCE
    assert [q.tool for q in r.open_questions] == [
        "get_contract_clause", "get_container_events", "get_terminal_closures", "get_holiday_calendar",
        "get_past_messages"]


def test_holiday_calendar_is_not_asked_when_the_contract_ignores_holidays():
    r = audit(good_invoice(), good_evidence(holidays=SourceStatus.NOT_ASKED))
    assert r.open_questions == [] and r.decision == Decision.PAY


def test_closure_source_down_keeps_days_open_instead_of_guessing():
    r = audit(good_invoice(), good_evidence({"excludes_closures": True}, closures=SourceStatus.DOWN))
    assert (r.decision, r.contested, r.accepted, r.open) == (Decision.NEED_EVIDENCE, 0, 0, 500)


@pytest.mark.parametrize("source", ["contract", "events"])
def test_no_claim_and_no_payment_without_contract_or_events(source):
    ev = good_evidence(**{source: SourceStatus.DOWN})
    if source == "contract":
        ev = ev.model_copy(update={"terms": None})
    r = audit(good_invoice(), ev)
    assert r.decision == Decision.NEED_EVIDENCE and r.open == 500 and r.grounds == []
