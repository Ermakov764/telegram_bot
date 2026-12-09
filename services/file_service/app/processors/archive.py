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


def _zip_entries(raw: bytes) -> list[dict]:
    entries = []
    unpacked = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist()[:MAX_ENTRIES]:
            if not _safe_name(info.filename):
                continue
            unpacked += info.file_size
            if unpacked > MAX_UNPACKED:
                break
            entries.append({"id": info.filename, "name": info.filename, "size": info.file_size, "type": "file"})
    return entries


def _seven_zip_entries(raw: bytes) -> list[dict]:
    import py7zr

    entries = []
    unpacked = 0
    with py7zr.SevenZipFile(io.BytesIO(raw), mode="r") as archive:
        for meta in archive.list():
            if len(entries) >= MAX_ENTRIES:
                break
            name = getattr(meta, "filename", None) or str(meta)
            size = int(getattr(meta, "uncompressed", 0) or 0)
            if not _safe_name(name):
                continue
            unpacked += size
            if unpacked > MAX_UNPACKED:
                break
            entries.append({"id": name, "name": name, "size": size, "type": "file"})
    return entries


def _rar_entries(raw: bytes) -> list[dict]:
    import rarfile

    entries = []
    unpacked = 0
    with rarfile.RarFile(io.BytesIO(raw)) as rf:
        for info in rf.infolist()[:MAX_ENTRIES]:
            if info.isdir() or not _safe_name(info.filename):
                continue
            unpacked += info.file_size
            if unpacked > MAX_UNPACKED:
                break
            entries.append({"id": info.filename, "name": info.filename, "size": info.file_size, "type": "file"})
    return entries


def process(raw: bytes, name: str) -> ProcessorResult:
    lower = name.lower()
    entries: list[dict] = []
    if lower.endswith(".zip") or raw[:2] == b"PK":
        entries = _zip_entries(raw)
    elif lower.endswith(".7z"):
        try:
            entries = _seven_zip_entries(raw)
        except Exception:
            entries = []
    elif lower.endswith(".rar"):
        try:
            entries = _rar_entries(raw)
        except Exception:
            entries = []
    elif lower.endswith((".tar", ".tgz", ".tar.gz")):
        unpacked = 0
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for member in tf.getmembers()[:MAX_ENTRIES]:
                if not member.isfile() or not _safe_name(member.name):
                    continue
                unpacked += member.size
                if unpacked > MAX_UNPACKED:
                    break
                entries.append({"id": member.name, "name": member.name, "size": member.size, "type": "file"})
    return ProcessorResult("archive", {"entries": entries, "processor_version": PROCESSOR_VERSION}, [])