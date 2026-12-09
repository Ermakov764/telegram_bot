from __future__ import annotations

import io
import tarfile
import zipfile

from app.processors.types import PROCESSOR_VERSION, ProcessorResult

MAX_ENTRIES = 1000
MAX_UNPACKED = 512 * 1024 * 1024


def _safe_name(name: str) -> bool:
    if name.startswith("/") or ".." in name.replace("\\", "/"):
        return False
    return True


def process(raw: bytes, name: str) -> ProcessorResult:
    lower = name.lower()
    entries = []
    unpacked = 0
    if lower.endswith(".zip") or raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist()[:MAX_ENTRIES]:
                if not _safe_name(info.filename):
                    continue
                unpacked += info.file_size
                if unpacked > MAX_UNPACKED:
                    break
                entries.append({"id": info.filename, "name": info.filename, "size": info.file_size, "type": "file"})
        return ProcessorResult("archive", {"entries": entries, "processor_version": PROCESSOR_VERSION}, [])
    if lower.endswith((".tar", ".tgz", ".tar.gz")):
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for member in tf.getmembers()[:MAX_ENTRIES]:
                if not member.isfile() or not _safe_name(member.name):
                    continue
                unpacked += member.size
                if unpacked > MAX_UNPACKED:
                    break
                entries.append({"id": member.name, "name": member.name, "size": member.size, "type": "file"})
    return ProcessorResult("archive", {"entries": entries, "processor_version": PROCESSOR_VERSION}, [])