"""Regression: dev header impersonation must fail closed in production.

Audit finding (HIGH, config-dependent): ``WEBAPP_DEV_BYPASS`` and
``WEBAPP_PRODUCTION`` used to be two independent flags.  If production was
deployed with ``WEBAPP_DEV_BYPASS=1`` and ``WEBAPP_PRODUCTION`` left unset,
anyone could impersonate a manager (``X-Dev-Manager-Id``) or a customer
(``X-Dev-Customer-Id``) and read foreign files or act on foreign records.

These tests pin the fail-closed contract: strict mode always wins and the
hardening flag requires strict mode.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError


def test_strict_mode_disables_dev_bypass() -> None:
    from bot.config import Settings

    cfg = Settings(
        webapp_dev_bypass=True,
        webapp_production=True,
        _env_file=None,
    )
    # Strict mode wins and the raw flag is normalized off.
    assert cfg.webapp_dev_bypass is False
    assert cfg.dev_bypass_enabled is False


def test_dev_bypass_allowed_outside_production() -> None:
    from bot.config import Settings

    cfg = Settings(
        webapp_dev_bypass=True,
        webapp_production=False,
        _env_file=None,
    )
    assert cfg.dev_bypass_enabled is True


def test_hardening_flag_requires_strict_mode() -> None:
    from bot.config import Settings

    with pytest.raises(ValidationError):
        Settings(
            forbid_insecure_defaults=True,
            webapp_production=False,
            _env_file=None,
        )


def test_dev_resolvers_return_none_in_production(monkeypatch) -> None:
    from bot.config import settings
    from bot.webapp_auth import dev_customer_from_headers, dev_user_from_headers

    monkeypatch.setattr(settings, "webapp_dev_bypass", True)
    monkeypatch.setattr(settings, "webapp_production", True)

    assert dev_user_from_headers({"x-dev-manager-id": "2"}) is None
    assert dev_customer_from_headers({"x-dev-customer-id": "1"}) is None
