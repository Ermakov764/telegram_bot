"""Executor send quota, isolated from other roles."""
from bot.send_limits import SendQuota

_quota = SendQuota()
quota_remaining = _quota.remaining
check_executor_send_quota = _quota.check
consume_executor_send_quota = _quota.consume
