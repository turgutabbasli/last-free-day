"""The evidence agent: picks the next tool call from the questions that could still change the result."""

from __future__ import annotations

import json

from pydantic import BaseModel

from .domain import Audit
from .facts import Fact
from .models.base import Call
from .sources import TOOLS


class NextCall(BaseModel):
    tool: str
    reason: str


SYSTEM = """You gather evidence for an importer who checks a container late fee.

You get the open questions that could still change the result, the tool that answers each one, and the facts known so
far. Choose the one tool call that is most likely to settle the case soonest. Give the reason in one short sentence.
Choose only a tool from the list of open questions."""


def evidence_call(audit: Audit, facts: dict[str, Fact]) -> Call:
    questions = [{"tool": q.tool, "answers": TOOLS[q.tool], "why_it_matters": q.why} for q in audit.open_questions]
    known = [{"id": f.id, "text": f.text} for f in facts.values() if f.kind != "regulation"]
    data = {"open_questions": questions, "facts": known}
    return Call(task="evidence", system=SYSTEM, schema=NextCall, payload=data,
                user=f"<case>\n{json.dumps(data, indent=1)}\n</case>")
