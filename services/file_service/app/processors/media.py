from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process(raw: bytes, name: str) -> ProcessorResult:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return ProcessorResult("media", {"status": "unavailable"}, [])
    suffix = Path(name).suffix or ".mp4"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(raw)
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(src)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        meta = {}
        if probe.returncode == 0:
            try:
                meta = json.loads(probe.stdout)
            except json.JSONDecodeError:
                meta = {}
        duration = None
        if meta.get("format"):
            duration = meta["format"].get("duration")
        return ProcessorResult(
            "media",
            {"status": "ready", "processor_version": PROCESSOR_VERSION, "duration_sec": duration, "streams": len(meta.get("streams") or [])},
            [],
        )