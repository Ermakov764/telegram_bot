"""Role quotas remain isolated and retain the exact 60-second boundary."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import customer_limits, executor_limits
from bot.config import settings
from bot.send_limits import SendQuota, attachment_too_large

with patch.object(settings, "customer_max_sends_per_minute", 2):
    with patch("bot.send_limits.time.monotonic", return_value=100):
        customer_limits.consume_customer_send_quota(123, 2)
        assert customer_limits.quota_remaining(123) == 0
        assert executor_limits.quota_remaining(123) == 2
        assert customer_limits.quota_remaining(124) == 2
        assert not customer_limits.check_customer_send_quota(123, 1)[0]
        assert customer_limits.check_customer_send_quota(123, 0) == (True, "")
        executor_limits.consume_executor_send_quota(123, -1)
        assert executor_limits.quota_remaining(123) == 2
    with patch("bot.send_limits.time.monotonic", return_value=160):
        assert customer_limits.quota_remaining(123) == 0
    with patch("bot.send_limits.time.monotonic", return_value=160.01):
        assert customer_limits.quota_remaining(123) == 2
        quota = SendQuota()
        assert quota.check(1, 2) == (True, "")
        assert quota.remaining(1) == 2
with patch.object(settings, "customer_max_file_mb", 1):
    assert not attachment_too_large(None)
    assert not attachment_too_large(1024 * 1024)
    assert attachment_too_large(1024 * 1024 + 1)
print("PASS send quotas, role isolation, expiry boundary and attachment size")
