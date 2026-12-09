from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process_image(raw: bytes, *, text: str = "PREVIEW") -> ProcessorResult:
    image = Image.open(io.BytesIO(raw)).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (255, 255, 255, 0))
    draw = ImageDraw.Draw(overlay)
    label = (text or "PREVIEW")[:64]
    draw.text((20, 20), label, fill=(255, 0, 0, 120))
    merged = Image.alpha_composite(image, overlay).convert("RGB")
    out = io.BytesIO()
    merged.save(out, format="WEBP", quality=85)
    return ProcessorResult(
        "image",
        {"watermarked": True, "processor_version": PROCESSOR_VERSION},
        [("watermark", out.getvalue(), "image/webp")],
    )