from __future__ import annotations

import io
import re
import shutil

from PIL import Image

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def _tesseract_available() -> bool:
    return bool(shutil.which("tesseract"))


def process_image(raw: bytes) -> ProcessorResult:
    if not _tesseract_available():
        return ProcessorResult(
            "ocr",
            {"processor_version": PROCESSOR_VERSION, "status": "unavailable", "text": "", "blocks": []},
            [],
        )
    import pytesseract

    image = Image.open(io.BytesIO(raw))
    image.thumbnail((4000, 4000))
    text = pytesseract.image_to_string(image, lang="rus+eng")
    amount = None
    m = re.search(r"(\d[\d\s.,]{2,})\s*(?:руб|₽|rub)?", text, re.I)
    if m:
        amount = re.sub(r"\s+", "", m.group(1)).replace(",", ".")
    meta = {
        "processor_version": PROCESSOR_VERSION,
        "status": "ready",
        "text": text[:20000],
        "confidence": "medium",
        "hints": {"amount": amount},
        "blocks": [],
    }
    return ProcessorResult("ocr", meta, [])


def process_pdf_page_image(raw: bytes) -> ProcessorResult:
    return process_image(raw)