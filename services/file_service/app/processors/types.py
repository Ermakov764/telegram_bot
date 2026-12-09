from __future__ import annotations

from dataclasses import dataclass

PROCESSOR_VERSION = "ufs-1.0.0"


@dataclass
class ProcessorResult:
    preview_kind: str
    metadata: dict
    artifacts: list[tuple[str, bytes, str]]