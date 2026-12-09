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


def _office_timeout_sec() -> int:
    raw = (os.environ.get("UFS_OFFICE_TIMEOUT_SEC") or "120").strip()
    try:
        return max(30, min(int(raw), 600))
    except ValueError:
        return 120


def office_net_isolate_required() -> bool:
    return (os.environ.get("UFS_OFFICE_NET_ISOLATE") or "1").strip() in {"1", "true", "yes"}


def conversion_isolation_available() -> bool:
    if not office_net_isolate_required():
        return True
    if shutil.which("firejail") or shutil.which("unshare"):
        return True
    return False


def _conversion_prefix() -> list[str]:
    """Optional network isolation for soffice (UFS-04 / R47)."""
    if not office_net_isolate_required():
        return []
    firejail = shutil.which("firejail")
    if firejail:
        return [firejail, "--quiet", "--net=none", "--private=tmp", "--"]
    unshare = shutil.which("unshare")
    if unshare:
        return [unshare, "--net", "--map-root-user", "--"]
    return []


def _run_convert(cmd: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[bytes]:
    env = {
        **os.environ,
        "HOME": str(cwd),
        "TMPDIR": str(cwd),
        "SAL_USE_VCLPLUGIN": "svp",
        "PYTHONUNBUFFERED": "1",
    }
    wrapped = _conversion_prefix() + cmd
    return subprocess.run(
        wrapped,
        check=False,
        capture_output=True,
        timeout=timeout,
        cwd=str(cwd),
        env=env,
    )


def process(raw: bytes, name: str) -> ProcessorResult:
    if office_net_isolate_required() and not conversion_isolation_available():
        return ProcessorResult(
            "office",
            {
                "status": "isolation_unavailable",
                "reason": "firejail_or_unshare_required",
                "processor_version": PROCESSOR_VERSION,
            },
            [],
        )
    binary = _soffice()
    if not binary:
        return ProcessorResult("office", {"status": "unavailable", "reason": "libreoffice_missing"}, [])
    suffix = Path(name).suffix or ".docx"
    timeout = _office_timeout_sec()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(raw)
        cmd = [binary, "--headless", "--norestore", "--invisible", "--convert-to", "pdf", "--outdir", tmp, str(src)]
        try:
            proc = _run_convert(cmd, cwd=Path(tmp), timeout=timeout)
        except subprocess.TimeoutExpired:
            return ProcessorResult(
                "office",
                {"status": "timeout", "processor_version": PROCESSOR_VERSION, "timeout_sec": timeout},
                [],
            )
        pdf_path = Path(tmp) / "input.pdf"
        if not pdf_path.exists():
            err = (proc.stderr or b"").decode("utf-8", errors="replace")[:400]
            return ProcessorResult(
                "office",
                {
                    "status": "conversion_failed",
                    "processor_version": PROCESSOR_VERSION,
                    "exit_code": proc.returncode,
                    "detail": err,
                },
                [],
            )
        pdf_bytes = pdf_path.read_bytes()
        pages = 1
        try:
            import fitz

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            pages = doc.page_count
        except Exception:
            pass
        return ProcessorResult(
            "office",
            {"status": "ready", "processor_version": PROCESSOR_VERSION, "pdf_pages": pages},
            [("office_pdf", pdf_bytes, "application/pdf")],
        )