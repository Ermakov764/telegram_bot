from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.processors.types import PROCESSOR_VERSION, ProcessorResult

MAX_TRANSCODE_SEC = 45
TRANSCODE_MAX_BYTES = 80 * 1024 * 1024


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _ffprobe() -> str | None:
    return shutil.which("ffprobe")


def process(raw: bytes, name: str) -> ProcessorResult:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return ProcessorResult("media", {"status": "unavailable"}, [])
    if len(raw) > TRANSCODE_MAX_BYTES:
        return ProcessorResult(
            "media",
            {"status": "too_large", "processor_version": PROCESSOR_VERSION, "size_bytes": len(raw)},
            [],
        )
    suffix = Path(name).suffix or ".mp4"
    lower = name.lower()
    is_video = suffix.lower() in {".mp4", ".webm", ".mov", ".mkv"} or lower.endswith(
        (".mp4", ".webm", ".mov", ".m4v")
    )
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(raw)
        meta: dict = {}
        ffprobe = _ffprobe()
        if ffprobe:
            probe = subprocess.run(
                [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(src)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if probe.returncode == 0:
                try:
                    meta = json.loads(probe.stdout)
                except json.JSONDecodeError:
                    meta = {}
        duration = None
        if meta.get("format"):
            duration = meta["format"].get("duration")
        artifacts: list[tuple[str, bytes, str]] = []
        if is_video and ffmpeg:
            out = Path(tmp) / "preview.webm"
            tc = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(src),
                    "-t",
                    str(MAX_TRANSCODE_SEC),
                    "-c:v",
                    "libvpx-vp9",
                    "-crf",
                    "35",
                    "-b:v",
                    "0",
                    "-an",
                    str(out),
                ],
                capture_output=True,
                timeout=MAX_TRANSCODE_SEC + 30,
            )
            if tc.returncode == 0 and out.is_file() and out.stat().st_size > 0:
                artifacts.append(("media_preview", out.read_bytes(), "video/webm"))
        return ProcessorResult(
            "media",
            {
                "status": "ready",
                "processor_version": PROCESSOR_VERSION,
                "duration_sec": duration,
                "streams": len(meta.get("streams") or []),
                "transcoded": bool(artifacts),
                "media_type": "video" if is_video else "audio",
            },
            artifacts,
        )