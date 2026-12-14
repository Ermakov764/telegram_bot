"""The upload lifecycle and job helpers stay independent from app.domain."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services" / "file_service"
sys.path.insert(0, str(FS))

from app import domain, domain_common, domain_jobs, upload_domain

assert domain._utcnow is domain_common._utcnow
assert domain.audit is domain_common.audit
assert domain.enqueue_job is domain_jobs.enqueue_job
assert domain.create_upload is upload_domain.create_upload
assert domain.complete_upload is upload_domain.complete_upload
assert domain.assert_upload_session_scope is upload_domain.assert_upload_session_scope
assert domain.abort_upload is upload_domain.abort_upload

upload_source = Path(upload_domain.__file__).read_text(encoding="utf-8")
assert "from app.domain import" not in upload_source
assert "from app.domain_common import" in upload_source
assert "from app.domain_jobs import" in upload_source

for name in (
    "create_upload",
    "store_upload_part",
    "sweep_expired_upload_sessions",
    "complete_upload",
):
    assert hasattr(upload_domain, name), name

print("PASS upload lifecycle is isolated from the file domain")
