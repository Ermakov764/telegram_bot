from __future__ import annotations

import socket
from collections.abc import Iterator

from app.config import settings


def scan_stream(chunks: Iterator[bytes]) -> tuple[str, str | None]:
    """Stream chunks to ClamAV INSTREAM (UFS-01)."""
    try:
        with socket.create_connection((settings.clamav_host, settings.clamav_port), timeout=30.0) as sock:
            sock.sendall(b"zINSTREAM\0")
            for piece in chunks:
                if not piece:
                    continue
                sock.sendall(len(piece).to_bytes(4, "big") + piece)
            sock.sendall((0).to_bytes(4, "big"))
            response = sock.recv(4096).decode("utf-8", errors="ignore")
        if "FOUND" in response:
            return "blocked", "clamd"
        if "OK" in response:
            return "clean", "clamd"
        return "scan_unavailable", None
    except OSError:
        return "scan_unavailable", None


def scan_bytes(raw: bytes) -> tuple[str, str | None]:
    """Return (status, engine_version). status: clean | blocked | scan_unavailable."""
    try:
        with socket.create_connection((settings.clamav_host, settings.clamav_port), timeout=3.0) as sock:
            sock.sendall(b"zINSTREAM\0")
            chunk_size = 2048
            offset = 0
            while offset < len(raw):
                piece = raw[offset : offset + chunk_size]
                sock.sendall(len(piece).to_bytes(4, "big") + piece)
                offset += chunk_size
            sock.sendall((0).to_bytes(4, "big"))
            response = sock.recv(4096).decode("utf-8", errors="ignore")
        if "FOUND" in response:
            return "blocked", "clamd"
        if "OK" in response:
            return "clean", "clamd"
        return "scan_unavailable", None
    except OSError:
        return "scan_unavailable", None


def ping_clamav() -> str:
    try:
        with socket.create_connection((settings.clamav_host, settings.clamav_port), timeout=2.0) as sock:
            sock.sendall(b"zPING\0")
            response = sock.recv(64).decode("utf-8", errors="ignore")
        return "ok" if "PONG" in response else "degraded"
    except OSError:
        return "unavailable"