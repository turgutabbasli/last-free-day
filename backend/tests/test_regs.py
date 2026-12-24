"""541.4 was vacated. These tests fail if anything starts to rely on it."""

import re
from pathlib import Path

import pytest
from helpers import audit_scenario

from lfd import regs
from lfd.generator.demo import demo_cases
from lfd.generator.families import FAMILIES, generate


def test_541_4_is_not_a_usable_rule():
    assert not any(s.startswith("541.4") for s in regs.RULES)
    assert not any(p.startswith("541.4") for p, _ in regs.REQUIRED_IMPORT_FIELDS.values())
    assert regs.section_status("541.4") == "vacated"


def test_no_position_ever_cites_541_4():
    cases = demo_cases() + [generate(f, seed) for f in FAMILIES for seed in range(5)]
    for s in cases:
        for ground in audit_scenario(s).grounds:
            assert not any(c.startswith("541.4") for c in ground.cites)
            assert "541.4" not in ground.explanation


def test_541_4_appears_only_in_the_regulation_table():
    """The one other place is a false claim put in the carrier's mouth, which the agent has to answer."""
    root = Path(regs.__file__).parent
    users = {p.name for p in root.rglob("*.py") if re.search(r"541\.4(?!\d)", p.read_text(encoding="utf-8"))}
    assert users == {"regs.py", "demo.py", "families.py"}
    demo = (root / "generator" / "demo.py").read_text(encoding="utf-8")
    said = [s.text for case in demo_cases() for s in case.suggested]
    assert demo.count("541.4") == 2 and sum(t.count("541.4") for t in said) == 1  # the text and its button label


@pytest.mark.parametrize(("text", "found"), [
    ("Under 46 CFR 541.4(b) you must pay", ["541.4"]), ("see 541.7 and 541.7(a)", ["541.7"]),
    ("USD 1541.40 is due", []), ("rule 541.12", ["541.12"]), ("46 CFR 545.5.", ["545.5"])])
def test_citations_in_free_text(text, found):
    assert regs.cited_sections(text) == found


def test_unknown_section():
    assert regs.section_status("541.12") == "unknown" and regs.section_status("541.7") == "in_force"
