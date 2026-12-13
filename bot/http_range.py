"""HTTP byte-range parsing (RFC 9110, single range only)."""

from __future__ import annotations

from dataclasses import dataclass


class RangeHeaderError(ValueError):
    """The Range header is malformed or uses an unsupported form."""


@dataclass(frozen=True)
class ByteRange:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


def parse_byte_range(value: str, size: int) -> ByteRange | None:
    """Return an inclusive byte range or None when it is unsatisfiable.

    Supports ``bytes=first-last``, ``bytes=first-`` and ``bytes=-suffix``.
    Multiple ranges are intentionally rejected because the endpoint returns a
    single representation and does not emit ``multipart/byteranges``.
    """

    if size < 0:
        raise RangeHeaderError("negative object size")
    raw = (value or "").strip()
    unit, separator, span = raw.partition("=")
    if not separator or unit.strip().lower() != "bytes":
        raise RangeHeaderError("only bytes ranges are supported")
    span = span.strip()
    if not span or "," in span or span.count("-") != 1:
        raise RangeHeaderError("a single start-end range is required")

    first, last = (part.strip() for part in span.split("-", 1))
    if not first and not last:
        raise RangeHeaderError("empty byte range")

    if first:
        if (
            not first.isdigit()
            or (last and not last.isdigit())
            or len(first) > 19
            or (last and len(last) > 19)
        ):
            raise RangeHeaderError("range bounds must be non-negative integers")
        try:
            start = int(first)
        except ValueError as exc:
            raise RangeHeaderError("range bounds must be non-negative integers") from exc
        if last:
            try:
                end = int(last)
            except ValueError as exc:
                raise RangeHeaderError("range bounds must be non-negative integers") from exc
        else:
            end = size - 1
    else:
        if not last.isdigit() or len(last) > 19:
            raise RangeHeaderError("suffix length must be a non-negative integer")
        try:
            suffix = int(last)
        except ValueError as exc:
            raise RangeHeaderError("suffix length must be a non-negative integer") from exc
        if suffix == 0:
            return None
        start = max(0, size - suffix)
        end = size - 1

    if size == 0 or start >= size:
        return None
    end = min(end, size - 1)
    if end < start:
        return None
    return ByteRange(start=start, end=end)
