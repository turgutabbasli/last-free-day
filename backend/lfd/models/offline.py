"""A stand-in for a model, for development and tests without a key.

It is not a language model. It follows fixed patterns that fit the synthetic invoices of this project, and every
result it gives is marked as offline in the event log and in the interface.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .base import Call, Misconfigured, RawReply


class OfflineProvider:
    offline = True

    def complete(self, model: str, call: Call) -> RawReply:
        task = getattr(self, f"_{call.task}", None)
        if task is None:
            raise Misconfigured(f"the offline stand-in cannot do '{call.task}'")
        return RawReply(json.dumps(task(call.payload)), 0, 0)

    LABELLED = {
        "invoice_number": "invoicenumber", "invoice_date": "invoicedate", "due_date": "paymentdue",
        "bill_of_lading": "billoflading", "container_number": "container", "port_of_discharge": "portofdischarge",
        "free_time_days": "freetimeallowed", "free_time_start": "freetimestarts", "free_time_end": "freetimeends",
        "availability_date": "containeravailable", "tariff_rule": "ratebasis", "liability_basis": "billedpartybasis",
    }
    SENTENCES = {
        "dispute_contact": "reliefrequests:", "dispute_url": "disputeinstructions:",
        "request_days": "mustbemadewithin", "resolve_days": "willresolvearequest",
        "compliance_statement": "consistentwith", "no_fault_statement": "causeorcontribute",
    }

    def _intake(self, p: dict[str, Any]) -> dict[str, Any]:
        segments = [{**s, "flat": re.sub(r"\s+", "", s["text"]).lower()} for s in p["segments"]]
        fields = []

        def add(name: str, value: dict | None, label: dict | None = None) -> None:
            fields.append({"name": name, "segment": value and value["id"], "label_segment": label and label["id"],
                           "quote": value and value["text"]})

        def below(label: dict) -> dict | None:
            near = [s for s in segments if 0 < s["box"][1] - label["box"][1] < 0.03
                    and abs(s["box"][0] - label["box"][0]) < 0.03]
            return min(near, key=lambda s: s["box"][1], default=None)

        roles = ("carrier", "(nvocc)", "terminaloperator")
        add("biller_role", next((s for s in segments[:6] if s["flat"].endswith(roles)), None))
        for name, flat in self.LABELLED.items():
            label = next((s for s in segments if s["flat"] == flat), None)
            add(name, below(label) if label else None, label)
        for name, flat in self.SENTENCES.items():
            add(name, next((s for s in segments if flat in s["flat"]), None))

        def row_of(s: dict) -> list[dict]:
            return sorted((o for o in segments if abs(o["box"][1] - s["box"][1]) < 0.008), key=lambda o: o["box"][0])

        total = next((s for s in segments if s["flat"] == "totalamountdue"), None)
        add("total_due", row_of(total)[-1] if total else None, total)
        lines = []
        for s in segments:
            row = row_of(s)
            if len(row) == 5 and row[0] is s and re.fullmatch(r"\d+", row[2]["flat"]) and "usd" in row[3]["flat"]:
                lines.append({"segments": [o["id"] for o in row], "first": row[0]["text"], "last": row[1]["text"],
                              "rate": row[3]["text"], "amount": row[4]["text"]})
        return {"fields": fields, "lines": lines}

    def _evidence(self, p: dict[str, Any]) -> dict[str, Any]:
        question = p["open_questions"][0]
        return {"tool": question["tool"], "reason": question["why_it_matters"]}

    def _draft(self, p: dict[str, Any]) -> dict[str, Any]:
        text = {f["id"]: f["text"] for f in p["facts"]}
        inv = next(i.split(".")[0] for i in text if i.startswith("INV"))
        number = text[f"{inv}.invoice_number"].removeprefix("The invoice number is ").rstrip(".")
        box = text[f"{inv}.container_number"].removeprefix("The container is ").rstrip(".")
        say: list[tuple[str, list[str]]] = []
        for point in p["points"]:
            facts = point["facts"]
            if point["point"].startswith("identify"):
                say.append((f"We are writing about invoice {number} for container {box}.", facts))
            elif "kind" in point:
                say += [(text[i], [i]) for i in facts if text[i] not in [t for t, _ in say]]
            elif point["point"].startswith("ask for the terminal"):
                say.append((f"{text['CALC.open']} Please send the records that support it.", facts))
            elif "contested" in point["point"]:
                say.append((text["CALC.contested"], facts))
            elif "accepted" in point["point"]:
                say.append((text["CALC.accepted"], facts))
            else:
                amount = re.search(r"\$[\d,.]+\d", text["CALC.contested"])[0]
                say.append((f"Please credit {amount} or send a corrected invoice.", ["CALC.contested"]))
                say.append((text["REG.541.8(b)"], ["REG.541.8(b)"]))
        return {"subject": f"Request for relief: invoice {number}",
                "sentences": [{"text": t, "facts": f} for t, f in say]}

    def _support(self, p: dict[str, Any]) -> dict[str, Any]:
        """Word overlap only. It catches crude additions and is no substitute for a model."""
        small = set("we are writing about for the a an is of to and or please send credit corrected that support it "
                    "records invoice".split())
        out = []
        for row in p["sentences"]:
            words = set(re.findall(r"[a-z]{3,}", row["text"].lower())) - small
            missing = words - set(re.findall(r"[a-z]{3,}", " ".join(row["facts"]).lower()))
            out.append({"sentence": row["sentence"], "supported": not missing,
                        "reason": f"not in the facts: {', '.join(sorted(missing))}" if missing else "same words"})
        return {"verdicts": out}
