from __future__ import annotations

import io

import boto3
from botocore.client import Config

from app.config import settings


def _client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4"),
    )


def ensure_buckets() -> None:
    client = _client()
    for bucket in (settings.s3_bucket_quarantine, settings.s3_bucket_originals, settings.s3_bucket_derivatives):
        try:
            client.head_bucket(Bucket=bucket)
        except Exception:
            client.create_bucket(Bucket=bucket)


def put_bytes(bucket: str, key: str, data: bytes, *, content_type: str = "application/octet-stream") -> None:
    _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def put_stream(bucket: str, key: str, stream: io.BufferedReader, length: int, *, content_type: str = "application/octet-stream") -> None:
    _client().upload_fileobj(stream, bucket, key, ExtraArgs={"ContentType": content_type})


def get_bytes(bucket: str, key: str) -> bytes:
    response = _client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def get_range(bucket: str, key: str, start: int, end: int) -> bytes:
    response = _client().get_object(Bucket=bucket, Key=key, Range=f"bytes={start}-{end}")
    return response["Body"].read()


def move_object(src_bucket: str, src_key: str, dst_bucket: str, dst_key: str) -> None:
    client = _client()
    client.copy_object(Bucket=dst_bucket, Key=dst_key, CopySource={"Bucket": src_bucket, "Key": src_key})
    client.delete_object(Bucket=src_bucket, Key=src_key)


def delete_object(bucket: str, key: str) -> None:
    _client().delete_object(Bucket=bucket, Key=key)