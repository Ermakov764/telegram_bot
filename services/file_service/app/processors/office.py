from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def _soffice() -> str | None:
    custom = (os.environ.get("LIBREOFFICE_BIN") or "").strip()
    if custom and Path(custom).exists():
        return custom
    return shutil.which("soffice") or shutil.which("libreoffice")


def process(raw: bytes, name: str) -> ProcessorResult:
    binary = _soffice()
    if not binary:
        return ProcessorResult("office", {"status": "unavailable", "reason": "libreoffice_missing"}, [])
    suffix = Path(name).suffix or ".docx"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(raw)
        cmd = [binary, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp, str(src)]
        subprocess.run(cmd, check=False, capture_output=True, timeout=120)
        pdf_path = Path(tmp) / f"input.pdf"
        if not pdf_path.exists():
            return ProcessorResult("office", {"status": "conversion_failed"}, [])
        pdf_bytes = pdf_path.read_bytes()
        return ProcessorResult(
            "office",
            {"status": "ready", "processor_version": PROCESSOR_VERSION, "pdf_pages": 1},
            [("office_pdf", pdf_bytes, "application/pdf")],
        )