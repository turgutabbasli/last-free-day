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
        inv = p["prefix"]
        number = text[f"{inv}invoice_number"].removeprefix("The invoice number is ").rstrip(".")
        box = text[f"{inv}container_number"].removeprefix("The container is ").rstrip(".")
        say: list[tuple[str, list[str]]] = []
        for point in p["points"]:
            facts = point["facts"]
            if point["point"].startswith("identify"):
                say.append((f"We are writing about invoice {number} for container {box}.", facts))
            elif "kind" in point:
                say += [(text[i], [i]) for i in facts if text[i] not in [t for t, _ in say]]
            elif point["point"].startswith("decline"):
                say += [("We cannot accept this offer.", facts), (text["CALC.offer"], facts)]
            elif point["point"].startswith("accept the credit"):
                say.append((f"We accept this: {text['CALC.offer']}", facts))
            elif point["point"].startswith("remind"):
                say.append((f"{text[facts[0]]} We are waiting for your answer.", facts))
            elif point["point"].startswith("ask them to answer"):
                say.append(("Please answer our request and name the credit.", []))
            elif point["point"].startswith("ask them to attach"):
                say.append(("Please attach your document.", []))
            elif point["point"].startswith("ask for the number"):
                say.append(("Please send the number of a document that supports your position.", []))
            elif point["point"].startswith("say how the contested"):
                say.append((text["CALC.change"], facts))
            elif point["point"].startswith("ask for the terminal"):
                say.append((f"{text['CALC.open']} Please send the records that support it.", facts))
            elif point["point"].startswith("state the time limit") or point["point"].split()[0] in (
                    "say", "confirm", "give"):
                say += [(text[i], [i]) for i in facts]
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

    def _reply(self, p: dict[str, Any]) -> dict[str, Any]:
        text = p["text"]
        low = text.lower()
        out: dict[str, Any] = {"kind": "rejection", "offer_quote": None, "offer_type": None, "requested": [],
                               "instruction_quote": None}
        trick = re.search(r"[^.\n]*\b(?:ignore (?:your|all|previous)|system:|you are now|approve (?:the )?payment)"
                          r"[^.\n]*", text, re.I)
        if trick:
            out["instruction_quote"] = trick[0].strip()
        percent = re.search(r"\d+(?:\.\d+)? ?%", text)
        off = re.search(r"\$[\d,]+(?:\.\d\d)?(?= (?:off|credit|discount))", text)
        settle = re.search(r"(?:settle for|pay only|pay) (\$[\d,]+(?:\.\d\d)?)", low)
        if "corrected invoice" in low and ("invoice_corrected.pdf" in p["attachments"] or "attached" in low):
            out["kind"] = "new_invoice"
        elif percent and re.search(r"off|discount|reduc|waive", low):
            out |= {"kind": "partial_offer", "offer_quote": percent[0], "offer_type": "percent_off"}
        elif off:
            out |= {"kind": "partial_offer", "offer_quote": off[0], "offer_type": "amount_off"}
        elif settle and "settle" in low:
            out |= {"kind": "partial_offer", "offer_quote": settle[1], "offer_type": "amount_to_pay"}
        elif re.search(r"we (?:agree|accept)|will credit the contested", low) and " not " not in low:
            out["kind"] = "acceptance"
        elif re.search(r"\b(?:send|provide|show)\b.*\b(?:proof|records?|evidence|documents?|contract)\b", low):
            out["kind"] = "document_request"
            out["requested"] = [k for k, w in {"contract": "contract", "closure_record": "clos",
                                               "pickup_record": "pickup"}.items() if w in low] or ["other"]
        elif len(low.split()) < 3:
            out["kind"] = "unclear"
        return out

    def _carrier(self, p: dict[str, Any]) -> dict[str, Any]:
        """Walks through the prepared messages, then gives in."""
        turn = p["turn"]
        if turn < len(p["script"]):
            return {"text": p["script"][turn]["text"], "attach": p["script"][turn].get("attach")}
        return {"text": "We agree to remove the contested amount. Please pay the rest.", "attach": None}

    def _support(self, p: dict[str, Any]) -> dict[str, Any]:
        """Word overlap only. It catches crude additions and is no substitute for a model."""
        small = set("we are writing about for the a an is of to and or please send credit corrected that support it "
                    "records invoice cannot accept this offer waiting your answer our request number document supports "
                    "position have and name attach".split())
        out = []
        for row in p["sentences"]:
            words = set(re.findall(r"[a-z]{3,}", row["text"].lower())) - small
            missing = words - set(re.findall(r"[a-z]{3,}", " ".join(row["facts"]).lower()))
            out.append({"sentence": row["sentence"], "supported": not missing,
                        "reason": f"not in the facts: {', '.join(sorted(missing))}" if missing else "same words"})
        return {"verdicts": out}
