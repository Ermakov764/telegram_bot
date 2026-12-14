"""Контрактные smoke-тесты для quality gate.

Проверяют, что центральные статусы, каталог подписей и проекция доменных
ошибок не расходятся между собой. Эти тесты намеренно быстрые и не поднимают
HTTP-сервер.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from bot.api_errors import call_domain
from bot.domain_errors import DomainError, ErrorCode
from bot.domain_statuses import (
    TERMINAL_STATUSES,
    ApplicationStatus,
    OrderStatus,
    TaskStatus,
)
from bot.manager_presenters import TERMINAL_STATUSES as PRESENTER_TERMINAL_STATUSES
from bot.status_catalog import ORDER_STATUS_RU, STATUS_RU


def test_application_status_catalog_covers_all_statuses() -> None:
    assert {status.value for status in ApplicationStatus} == set(STATUS_RU)


def test_order_status_catalog_covers_all_statuses() -> None:
    assert {status.value for status in OrderStatus} == set(ORDER_STATUS_RU)


def test_terminal_statuses_are_shared() -> None:
    assert TERMINAL_STATUSES == frozenset(
        {OrderStatus.CLOSED.value, OrderStatus.CANCELLED.value}
    )
    assert PRESENTER_TERMINAL_STATUSES == TERMINAL_STATUSES


def test_task_status_values_are_stable() -> None:
    assert {status.value for status in TaskStatus} == {
        "queued",
        "claimed",
        "done",
        "cancelled",
    }


def test_domain_error_maps_to_http_exception() -> None:
    def fail() -> None:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")

    with pytest.raises(HTTPException) as raised:
        call_domain(fail)

    assert raised.value.status_code == 404
    assert raised.value.detail == "Заявка не найдена"


def test_domain_error_preserves_code_and_message() -> None:
    error = DomainError(ErrorCode.CONFLICT, "Оплата уже на проверке")

    assert error.code is ErrorCode.CONFLICT
    assert error.message == "Оплата уже на проверке"
    assert str(error) == "Оплата уже на проверке"


def test_webapp_and_handler_modules_import() -> None:
    """Smoke-test import boundaries and re-exports used by entrypoints."""
    import bot.handlers.customer  # noqa: F401
    import bot.handlers.executor  # noqa: F401
    import bot.webapp_api as webapp_api

    assert webapp_api.app.title == "Manager WebApp API"
