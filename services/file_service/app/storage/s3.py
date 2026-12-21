from __future__ import annotations

import hashlib
import io
import tempfile
from typing import Iterator

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.config import settings


def _client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": settings.s3_addressing_style},
            connect_timeout=10,
            read_timeout=60,
            retries={"max_attempts": 2},
        ),
    )


def ensure_buckets() -> None:
    client = _client()
    buckets = dict.fromkeys((settings.s3_bucket_quarantine, settings.s3_bucket_originals, settings.s3_bucket_derivatives))
    for bucket in buckets:
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            if not settings.s3_create_buckets or exc.response["Error"]["Code"] not in {"404", "NoSuchBucket"}:
                raise
            client.create_bucket(Bucket=bucket)


def put_bytes(bucket: str, key: str, data: bytes, *, content_type: str = "application/octet-stream") -> None:
    _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def put_stream(bucket: str, key: str, stream: io.BufferedReader, length: int, *, content_type: str = "application/octet-stream") -> None:
    _client().upload_fileobj(stream, bucket, key, ExtraArgs={"ContentType": content_type})


def get_bytes(bucket: str, key: str) -> bytes:
    response = _client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def object_size(bucket: str, key: str) -> int:
    return int(_client().head_object(Bucket=bucket, Key=key)["ContentLength"])


def iter_range_chunks(
    bucket: str,
    key: str,
    start: int,
    end: int,
    *,
    chunk_size: int = 1024 * 1024,
) -> Iterator[bytes]:
    """Stream an inclusive byte range without buffering the whole range in RAM."""

    if end < start:
        return
    body = _client().get_object(Bucket=bucket, Key=key, Range=f"bytes={start}-{end}")["Body"]
    remaining = end - start + 1
    try:
        while remaining > 0:
            piece = body.read(min(chunk_size, remaining))
            if not piece:
                break
            remaining -= len(piece)
            yield piece
    finally:
        close = getattr(body, "close", None)
        if close:
            close()


def get_range(bucket: str, key: str, start: int, end: int) -> bytes:
    return b"".join(iter_range_chunks(bucket, key, start, end))


def move_object(src_bucket: str, src_key: str, dst_bucket: str, dst_key: str) -> None:
    client = _client()
    client.copy_object(Bucket=dst_bucket, Key=dst_key, CopySource={"Bucket": src_bucket, "Key": src_key})
    client.delete_object(Bucket=src_bucket, Key=src_key)


def delete_object(bucket: str, key: str) -> None:
    _client().delete_object(Bucket=bucket, Key=key)


def read_prefix(bucket: str, key: str, max_bytes: int) -> bytes:
    """Read at most max_bytes without loading the whole object."""
    if max_bytes <= 0:
        return b""
    buf = bytearray()
    step = min(65536, max_bytes)
    for piece in iter_chunks(bucket, key, chunk_size=step):
        buf.extend(piece)
        if len(buf) >= max_bytes:
            break
    return bytes(buf[:max_bytes])


def iter_chunks(bucket: str, key: str, *, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    body = _client().get_object(Bucket=bucket, Key=key)["Body"]
    while True:
        piece = body.read(chunk_size)
        if not piece:
            break
        yield piece


def sha256_object(bucket: str, key: str, *, chunk_size: int = 1024 * 1024) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    for piece in iter_chunks(bucket, key, chunk_size=chunk_size):
        digest.update(piece)
        size += len(piece)
    return digest.hexdigest(), size


def assemble_parts_to_key(
    *,
    src_bucket: str,
    part_keys: list[str],
    dst_bucket: str,
    dst_key: str,
    expected_size: int,
    spool_max: int = 32 * 1024 * 1024,
    chunk_size: int = 1024 * 1024,
) -> tuple[str, int]:
    """Stream-assemble parts into dst_key without loading the full object into RAM (UFS-01)."""
    digest = hashlib.sha256()
    with tempfile.SpooledTemporaryFile(max_size=spool_max) as tmp:
        for part_key in part_keys:
            for piece in iter_chunks(src_bucket, part_key, chunk_size=chunk_size):
                digest.update(piece)
                tmp.write(piece)
        size = tmp.tell()
        if size != expected_size:
            raise ValueError(f"assembled size {size} != expected {expected_size}")
        tmp.seek(0)
        put_stream(dst_bucket, dst_key, tmp, size)
    return digest.hexdigest(), size
