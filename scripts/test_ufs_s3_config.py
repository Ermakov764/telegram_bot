"""External S3 startup and antivirus readiness regressions."""
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/file_service"))
from app.config import settings
from app.storage import s3


def test_shared_bucket_is_checked_once(monkeypatch):
    for name in ("s3_bucket_originals", "s3_bucket_quarantine", "s3_bucket_derivatives"):
        monkeypatch.setattr(settings, name, "shared-private-bucket")
    client = Mock()
    with patch.object(s3, "_client", return_value=client):
        s3.ensure_buckets()
    client.head_bucket.assert_called_once_with(Bucket="shared-private-bucket")
    client.create_bucket.assert_not_called()


@pytest.mark.parametrize("code,allow_create,created", [
    ("404", True, True), ("404", False, False), ("403", True, False),
])
def test_bucket_creation_only_for_missing_development_bucket(monkeypatch, code, allow_create, created):
    for name in ("s3_bucket_originals", "s3_bucket_quarantine", "s3_bucket_derivatives"):
        monkeypatch.setattr(settings, name, "bucket")
    monkeypatch.setattr(settings, "s3_create_buckets", allow_create)
    client = Mock()
    client.head_bucket.side_effect = ClientError({"Error": {"Code": code}}, "HeadBucket")
    with patch.object(s3, "_client", return_value=client):
        if created:
            s3.ensure_buckets()
            client.create_bucket.assert_called_once_with(Bucket="bucket")
        else:
            with pytest.raises(ClientError):
                s3.ensure_buckets()
            client.create_bucket.assert_not_called()


@pytest.mark.parametrize("status", ["unavailable", "degraded"])
def test_antivirus_failure_blocks_readiness(monkeypatch, status):
    from app.api.routes import health_ready
    from app.errors import UfsError
    monkeypatch.setattr(settings, "ready_requires_clamav", True)
    with patch.object(s3, "ensure_buckets"), patch("app.security.scanner.ping_clamav", return_value=status), patch("app.processors.office._soffice", return_value="soffice"):
        with pytest.raises(UfsError):
            health_ready(Mock())
