"""Turns a PDF page into numbered text segments with positions, from the text layer or by OCR."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pdfplumber
import pypdfium2 as pdfium
from PIL import Image

from .generator.pdf import PDFIUM

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Segment:
    id: str
    page: int
    text: str
    box: Box  # left, top, right, bottom as shares of the page


@dataclass
class Reading:
    segments: list[Segment] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)  # text a person would not see
    ocr_pages: list[int] = field(default_factory=list)

    def get(self, segment_id: str | None) -> Segment | None:
        return next((s for s in self.segments if s.id == segment_id), None)

    def as_prompt(self) -> str:
        return "\n".join(f"[{s.id}] {s.text}" for s in self.segments)


def squeeze(text: str) -> str:
    """Lower case without spaces. OCR loses spaces, so comparisons ignore them."""
    return re.sub(r"\s+", "", text).lower()


def page_image(pdf: bytes, page: int, scale: float) -> Image.Image:
    with PDFIUM:
        doc = pdfium.PdfDocument(pdf)
        try:
            return doc[page - 1].render(scale=scale).to_pil().convert("RGB")
        finally:
            doc.close()


def page_png(pdf: bytes, page: int = 1, scale: float = 2.0) -> bytes:
    out = io.BytesIO()
    page_image(pdf, page, scale).save(out, "PNG")
    return out.getvalue()


def read(pdf: bytes) -> Reading:
    reading = Reading()
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        for number, page in enumerate(doc.pages, 1):
            shown = page.filter(lambda o: o["object_type"] != "char" or not _invisible(o))
            unseen = "".join(c["text"] for c in page.chars if _invisible(c)).strip()
            if unseen:
                reading.hidden.append(unseen)
            words = shown.extract_words(keep_blank_chars=False)
            found = _from_words(words, float(page.width), float(page.height))
            if not found:
                found = _from_ocr(pdf, number)
                reading.ocr_pages.append(number)
            reading.segments += [Segment(f"p{number}.{i}", number, text, box) for i, (text, box) in enumerate(found, 1)]
    return reading


def _invisible(char: dict) -> bool:
    color = char.get("non_stroking_color")
    values = color if isinstance(color, (tuple, list)) else (color,) if color is not None else ()
    # White in grey or RGB. CMYK white is all zeros, but nobody prints CMYK invoices with hidden text by accident.
    white = bool(values) and len(values) in (1, 3) and all(v is not None and v > 0.95 for v in values)
    return char["size"] < 5 or white


def _from_words(words: list[dict], width: float, height: float) -> list[tuple[str, Box]]:
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        if rows and abs(rows[-1][0]["bottom"] - w["bottom"]) < 2.5:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        group: list[dict] = []
        for w in [*sorted(row, key=lambda w: w["x0"]), None]:
            if group and (w is None or w["x0"] - group[-1]["x1"] > 9):
                box = (group[0]["x0"] / width, min(g["top"] for g in group) / height, group[-1]["x1"] / width,
                       max(g["bottom"] for g in group) / height)
                out.append((" ".join(g["text"] for g in group), box))
                group = []
            if w is not None:
                group.append(w)
    return out


@lru_cache(maxsize=1)
def _ocr_engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _from_ocr(pdf: bytes, page: int) -> list[tuple[str, Box]]:
    image = np.array(page_image(pdf, page, 2.5))
    height, width = image.shape[:2]
    result, _ = _ocr_engine()(image)
    out = []
    for corners, text, confidence in result or []:
        if float(confidence) < 0.6:
            continue
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        out.append((text, (min(xs) / width, min(ys) / height, max(xs) / width, max(ys) / height)))
    return out
