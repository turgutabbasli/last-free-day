"""Writes synthetic cases to a folder: python -m lfd.generator OUT [--seeds N]

Each case gets invoice.pdf, contract.pdf and records.json. The answers go to OUT/answer_key.json.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from .demo import demo_cases
from .families import FAMILIES, generate
from .pdf import contract_pdf, invoice_pdf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seeds", type=int, default=1, help="cases per family")
    args = parser.parse_args()
    cases = demo_cases() + [generate(f, seed) for f in FAMILIES for seed in range(1, args.seeds + 1)]
    key = {}
    for s in cases:
        folder = args.out / s.id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "invoice.pdf").write_bytes(invoice_pdf(s.printed))
        (folder / "contract.pdf").write_bytes(contract_pdf(s))
        (folder / "records.json").write_text(json.dumps(s.records, indent=2), encoding="utf-8")
        key[s.id] = {"title": s.title, "traps": s.traps, **asdict(s.truth)}
        if s.corrected and s.corrected_truth:
            (folder / "invoice_corrected.pdf").write_bytes(invoice_pdf(s.corrected))
            key[s.id]["after_correction"] = asdict(s.corrected_truth)
    (args.out / "answer_key.json").write_text(json.dumps(key, indent=2, default=str), encoding="utf-8")
    print(f"{len(cases)} cases written to {args.out}")


if __name__ == "__main__":
    main()
