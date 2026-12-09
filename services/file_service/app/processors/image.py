from __future__ import annotations

import io

from PIL import Image

from app.processors.types import PROCESSOR_VERSION, ProcessorResult

MAX_PIXELS = 40_000_000


def process(raw: bytes, name: str) -> ProcessorResult:
    image = Image.open(io.BytesIO(raw))
    image.load()
    pixels = image.width * image.height
    if pixels > MAX_PIXELS:
        return ProcessorResult("image", {"error": "pixel_limit", "processor_version": PROCESSOR_VERSION}, [])
    thumb = image.copy()
    thumb.thumbnail((640, 640))
    out = io.BytesIO()
    thumb.save(out, format="WEBP", quality=80)
    return ProcessorResult(
        "image",
        {"width": image.width, "height": image.height, "processor_version": PROCESSOR_VERSION},
        [("thumbnail", out.getvalue(), "image/webp")],
    )