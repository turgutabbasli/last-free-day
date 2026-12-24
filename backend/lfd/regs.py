"""46 CFR rules the agent may rely on, as paraphrased facts.

Checked on 24 December 2026 against the Cornell LII copy of the CFR
(https://www.law.cornell.edu/cfr/text/46/part-541), because eCFR redirects automated readers.
Section 541.4 was set aside by the D.C. Circuit on 23 September 2025 (World Shipping Council v. FMC,
152 F.4th 215) and removed and reserved at 90 FR 60580 (29 December 2025).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BASE_URL = "https://www.law.cornell.edu/cfr/text/46/"

ISSUE_LIMIT_DAYS = 30  # 541.7(a), (b)
REQUEST_MIN_DAYS = 30  # 541.8(a)
RESOLVE_MAX_DAYS = 30  # 541.8(b)


@dataclass(frozen=True)
class Rule:
    section: str
    text: str

    @property
    def fact_id(self) -> str:
        return f"REG.{self.section}"

    @property
    def url(self) -> str:
        return BASE_URL + self.section.split("(")[0]


RULES: dict[str, Rule] = {
    r.section: r
    for r in [
        Rule("541.5", "If an invoice omits any required minimum information, the billed party has no "
                      "obligation to pay the applicable charge."),
        Rule("541.6", "A demurrage or detention invoice must contain the listed identifying, timing, rate and "
                      "dispute information and the billing party's certifications."),
        Rule("541.7(a)", "The billing party must issue the invoice within 30 calendar days from the date the "
                         "charge was last incurred; otherwise the billed party is not required to pay."),
        Rule("541.7(b)", "An NVOCC must issue its invoice within 30 calendar days from the issuance date of "
                         "the invoice it received; otherwise the billed party is not required to pay."),
        Rule("541.8(a)", "The billing party must allow at least 30 calendar days from the invoice issuance "
                         "date to request mitigation, refund or waiver."),
        Rule("541.8(b)", "The billing party must attempt to resolve a request within 30 calendar days of "
                         "receiving it, or later if both parties agree."),
        Rule("545.5(c)(2)(i)", "In judging reasonableness the Commission may consider how demurrage relates "
                               "to when cargo is available for retrieval. This is a factor, not an automatic win."),
    ]
}

# Never a ground. Usable only to answer a carrier that cites the section itself.
VACATED = {
    "541.4": Rule("541.4", "Section 541.4 was set aside by the D.C. Circuit on 23 Sep 2025 and is now "
                           "reserved, so it has no effect."),
}

# Which paragraph to quote when a carrier names only the section.
MAIN_PARAGRAPH = {"541.7": "541.7(a)", "541.8": "541.8(b)", "545.5": "545.5(c)(2)(i)"}

PART_541_SECTIONS = {"541.1", "541.2", "541.3", "541.5", "541.6", "541.7", "541.8", "541.99"}

# Invoice field -> (paragraph, plain name). Imports only: 541.6(b)(7) applies to exports.
REQUIRED_IMPORT_FIELDS: dict[str, tuple[str, str]] = {
    "bill_of_lading": ("541.6(a)(1)", "bill of lading number"),
    "container_number": ("541.6(a)(2)", "container number"),
    "port_of_discharge": ("541.6(a)(3)", "port of discharge"),
    "liability_basis": ("541.6(a)(4)", "basis for why the billed party is liable"),
    "invoice_date": ("541.6(b)(1)", "invoice date"),
    "due_date": ("541.6(b)(2)", "invoice due date"),
    "free_time_days": ("541.6(b)(3)", "free time allowed in days"),
    "free_time_start": ("541.6(b)(4)", "start date of free time"),
    "free_time_end": ("541.6(b)(5)", "end date of free time"),
    "availability_date": ("541.6(b)(6)", "container availability date"),
    "lines": ("541.6(b)(8)", "specific dates charged"),
    "total_due": ("541.6(c)(1)", "total amount due"),
    "tariff_rule": ("541.6(c)(2)", "applicable tariff rule or contract section"),
    "rates": ("541.6(c)(3)", "specific rate"),
    "dispute_contact": ("541.6(d)(1)", "contact for questions and relief requests"),
    "dispute_url": ("541.6(d)(2)", "web address for the dispute instructions"),
    "request_days": ("541.6(d)(3)", "timeframe to request relief"),
    "resolve_days": ("541.6(d)(3)", "timeframe for resolving a request"),
    "compliance_statement": ("541.6(e)(1)", "statement that charges are consistent with FMC rules"),
    "no_fault_statement": ("541.6(e)(2)", "statement that the billing party did not cause the charges"),
}

_CITATION = re.compile(r"(?<![\d.,$])(54[0-9]\.\d{1,3})(?!\d)")


def cited_sections(text: str) -> list[str]:
    """Section numbers mentioned in free text, without paragraphs, in order and without repeats."""
    return list(dict.fromkeys(_CITATION.findall(text)))


def section_status(section: str) -> str:
    """'in_force', 'vacated' or 'unknown' for a bare section number such as '541.4'."""
    if section in VACATED:
        return "vacated"
    if section in PART_541_SECTIONS or section == "545.5":
        return "in_force"
    return "unknown"
