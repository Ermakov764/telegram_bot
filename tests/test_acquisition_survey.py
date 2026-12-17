import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from bot import acquisition_survey as survey
from bot.acquisition_survey_api import SurveyInput, export_cell, router
from bot.owner_access_api import owner_user


def offer_survey(uid):
    document = survey.begin_survey(uid)
    if document:
        survey.mark_survey_delivered(uid, uid + 100)
    return document


@pytest.fixture
def survey_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    survey.SurveyVersion.__table__.create(engine)
    survey.SurveyConfiguration.__table__.create(engine)
    survey.SurveyResponse.__table__.create(engine)
    survey.SurveyDelivery.__table__.create(engine)
    monkeypatch.setattr(survey.crm_db._engine, "_Session", sessionmaker(engine, expire_on_commit=False))
    yield
    engine.dispose()


def test_once_and_answer_is_immutable(survey_db):
    assert offer_survey(12)["question"] == "Откуда вы о нас узнали?"
    assert offer_survey(12) is None
    assert survey.answer_survey(12, 1)
    assert not survey.answer_survey(12, 2)
    assert offer_survey(12) is None
    report = survey.survey_report()
    assert report["shown"] == report["answered"] == 1
    assert report["answers"][0]["answer"] == survey.DEFAULT["options"][1]


def test_versions_preserve_pending_and_historical_answers(survey_db):
    offer_survey(1)
    new = survey.save_survey("Новый вопрос", ["Новый вариант"], True, 99)
    assert offer_survey(2)["id"] == new["id"]
    assert survey.answer_survey(1, 0)
    assert survey.answer_survey(2, 0)
    rows = {row["user_id"]: row for row in survey.survey_report()["answers"]}
    assert rows[1]["question"] == survey.DEFAULT["question"]
    assert rows[2]["question"] == "Новый вопрос"
    assert len(survey.survey_report()["groups"]) == 2


def test_other_validation_and_disabled_survey(survey_db):
    offer_survey(1)
    assert not survey.answer_survey(1, -1)
    assert not survey.answer_survey(1, 4, " ")
    assert not survey.answer_survey(1, 4, "x" * 1001)
    assert survey.answer_survey(1, 4, " На конференции ")
    assert survey.survey_report()["answers"][0]["other"] == "На конференции"
    survey.save_survey("Вопрос", ["Источник"], False, 99)
    assert offer_survey(2) is None


def test_api_configuration_report_and_csv(survey_db):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[owner_user] = lambda: SimpleNamespace(telegram_id=99)
    with TestClient(app) as client:
        response = client.put("/api/owner/survey", json={"question": "Источник?", "options": ["Поиск"], "expected_version": "initial"})
        assert response.status_code == 200
        offer_survey(5)
        survey.answer_survey(5, 1, "=HYPERLINK(1)")
        assert client.get("/api/owner/survey").json()["report"]["answered"] == 1
        export = client.get("/api/owner/survey/export")
        assert export.status_code == 200
        assert "'=HYPERLINK(1)" in export.content.decode("utf-8-sig")
        assert client.put("/api/owner/survey", json={"question": "", "options": []}).status_code == 422


def test_validation_rejects_duplicate_and_reserved_answers():
    for options in (["Поиск", "поиск"], ["Другое"]):
        with pytest.raises(ValueError):
            SurveyInput(question="Источник?", options=options, expected_version="initial")
    assert export_cell(" +2") == "' +2"


def test_standard_answer_removes_question(survey_db, monkeypatch):
    from bot.handlers import acquisition_survey as handler
    offer_survey(12)
    monkeypatch.setattr(handler, "is_owner", lambda uid: False)
    monkeypatch.setattr(handler, "current_role", AsyncMock(return_value="customer"))
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12), data="acquisition:0",
                               message=SimpleNamespace(message_id=7, chat=SimpleNamespace(id=12)),
                               bot=SimpleNamespace(delete_message=AsyncMock()), answer=AsyncMock())
    asyncio.run(handler.choose_answer(callback, AsyncMock()))
    callback.bot.delete_message.assert_awaited_once_with(12, 7)
    assert survey.survey_report()["answered"] == 1


def test_first_start_greets_then_surveys_and_repeat_does_not(survey_db, monkeypatch):
    from bot.handlers import common
    selected = {}
    store = SimpleNamespace(admin_settings={}, customer_unread_total=lambda uid: 0)
    monkeypatch.setattr(common, "store", store)
    monkeypatch.setattr(common, "current_role", AsyncMock(side_effect=lambda uid: selected.get(uid)))
    monkeypatch.setattr(common, "split_mode", lambda: False)
    monkeypatch.setattr(common, "role_allowed", lambda uid, role: True)
    monkeypatch.setattr("bot.role_access.initial_role", lambda uid: "customer")
    monkeypatch.setattr("bot.staff_access.is_owner", lambda uid: False)

    async def select_role(uid, role):
        selected[uid] = role

    monkeypatch.setattr(common, "select_role", select_role)
    monkeypatch.setattr(common, "main_menu_for_user", lambda uid: None)
    monkeypatch.setattr(common, "remember_menu_anchor", lambda *args: None)
    monkeypatch.setattr("bot.customer_feed.refresh_customer_feed", AsyncMock())
    monkeypatch.setattr("bot.owner_events.resolve_start", lambda *args, **kwargs: None)
    message = SimpleNamespace(text="/start", from_user=SimpleNamespace(id=12),
                              message_id=1, bot=SimpleNamespace(),
                              answer=AsyncMock(return_value=SimpleNamespace(message_id=2)))
    asyncio.run(common.cmd_start(message, AsyncMock()))
    texts = [call.args[0] for call in message.answer.await_args_list]
    assert "Заполните заявку" in texts[0]
    assert texts[1] == survey.DEFAULT["question"]
    message.answer.reset_mock()
    asyncio.run(common.cmd_start(message, AsyncMock()))
    assert message.answer.await_count == 1
    assert survey.survey_report()["shown"] == 1


def test_other_response_saved_and_question_removed(survey_db, monkeypatch):
    from bot.handlers import acquisition_survey as handler
    offer_survey(12)
    monkeypatch.setattr(handler, "is_owner", lambda uid: False)
    monkeypatch.setattr(handler, "current_role", AsyncMock(return_value="customer"))
    state = AsyncMock()
    state.get_data.return_value = {"survey_index": 4, "survey_message_id": 7}
    message = SimpleNamespace(from_user=SimpleNamespace(id=12), chat=SimpleNamespace(id=12),
                              text="На встрече", bot=SimpleNamespace(delete_message=AsyncMock()))
    asyncio.run(handler.other_answer(message, state))
    message.bot.delete_message.assert_awaited_once_with(12, 7)
    assert survey.survey_report()["answers"][0]["other"] == "На встрече"
    state.clear.assert_awaited_once()


def test_configuration_conflicts_and_noop_saves(survey_db):
    first = survey.save_survey("Первый вопрос", ["Поиск"], True, 99, expected_version="initial")
    assert survey.save_survey("Первый вопрос", ["Поиск"], True, 99,
                              expected_version=first["id"])["id"] == first["id"]
    with pytest.raises(survey.StaleSurveyVersion):
        survey.save_survey("Устаревший вопрос", ["Источник"], True, 99, expected_version="initial")
    assert survey.current_survey()["id"] == first["id"]
    assert len(survey.survey_versions()) == 2


def test_pagination_filters_and_export_keep_all_answers(survey_db):
    from bot.acquisition_survey_api import export_rows
    for uid in range(53):
        offer_survey(uid)
        survey.answer_survey(uid, 0)
    survey.save_survey("Новая версия", ["Реклама"], True, 99)
    offer_survey(100)
    survey.answer_survey(100, 0)
    first = survey.survey_report(version="initial")
    second = survey.survey_report(version="initial", page=1)
    assert first["shown"] == first["answered"] == 53
    assert first["pages"] == 2
    assert len(first["answers"]) == 50
    assert len(second["answers"]) == 3
    assert {row["user_id"] for row in first["answers"]}.isdisjoint(
        {row["user_id"] for row in second["answers"]},
    )
    assert len(b"".join(export_rows("initial")).decode("utf-8-sig").splitlines()) == 54
    assert survey.survey_report(page=999)["page"] == 1
    assert survey.survey_report(version="missing")["answered"] == 0


def test_cleanup_and_callback_failures_do_not_lose_answers(survey_db, monkeypatch):
    from aiogram.exceptions import TelegramNetworkError
    from bot.handlers import acquisition_survey as handler
    from bot.crm_transactions import bind_session
    offer_survey(12)
    monkeypatch.setattr(handler, "is_owner", lambda uid: False)
    monkeypatch.setattr(handler, "current_role", AsyncMock(return_value="customer"))
    failure = TelegramNetworkError(method="test", message="offline")
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12), data="acquisition:0",
                               message=SimpleNamespace(message_id=7, chat=SimpleNamespace(id=12)),
                               bot=SimpleNamespace(delete_message=AsyncMock(side_effect=failure)),
                               answer=AsyncMock(side_effect=failure))
    with survey.crm_db.independent_session() as db, db.begin(), bind_session(db):
        asyncio.run(handler.choose_answer(callback, AsyncMock()))
    assert survey.survey_report()["answered"] == 1


def test_owner_api_requires_owner_and_current_version(survey_db, monkeypatch):
    from bot import admin_api_deps, owner_access_api
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr(admin_api_deps, "admin_user", AsyncMock(return_value=SimpleNamespace(telegram_id=2)))
    monkeypatch.setattr(owner_access_api, "is_owner", lambda uid: False)
    with TestClient(app) as client:
        for path in ("/api/owner/survey", "/api/owner/survey/export"):
            assert client.get(path).status_code == 403
        payload = {"question": "Вопрос", "options": ["Источник"], "expected_version": "initial"}
        assert client.put("/api/owner/survey", json=payload).status_code == 403
        monkeypatch.setattr(owner_access_api, "is_owner", lambda uid: True)
        assert client.put("/api/owner/survey", json=payload).status_code == 200
        payload["question"] = "Устаревший вопрос"
        assert client.put("/api/owner/survey", json=payload).status_code == 409
        assert client.get("/api/owner/survey?page=-1").status_code == 422


def test_other_can_return_to_options_without_answer(survey_db, monkeypatch):
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.memory import MemoryStorage
    from aiogram.fsm.storage.base import StorageKey
    from bot.handlers import acquisition_survey as handler
    offer_survey(12)
    monkeypatch.setattr(handler, "is_owner", lambda uid: False)
    monkeypatch.setattr(handler, "current_role", AsyncMock(return_value="customer"))
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=12, user_id=12))
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12), data="acquisition:4",
                               message=SimpleNamespace(message_id=7, chat=SimpleNamespace(id=12), edit_text=AsyncMock()),
                               bot=SimpleNamespace(), answer=AsyncMock())

    async def scenario():
        await handler.choose_answer(callback, state)
        assert await state.get_state() == handler.SurveyState.other.state
        callback.data = "acquisition:back"
        await handler.choose_answer(callback, state)
        assert await state.get_state() is None

    asyncio.run(scenario())
    keyboard = callback.message.edit_text.await_args.kwargs["reply_markup"]
    assert len(keyboard.inline_keyboard) == 5
    assert survey.survey_report()["answered"] == 0


def test_failed_delivery_retries_without_resurveying_existing_customers(survey_db):
    from aiogram.exceptions import TelegramNetworkError
    from bot.handlers.acquisition_survey import show_survey
    message = SimpleNamespace(from_user=SimpleNamespace(id=12),
                              answer=AsyncMock(side_effect=TelegramNetworkError(method="test", message="offline")))
    asyncio.run(show_survey(message))
    assert survey.survey_report()["shown"] == 0
    message.answer = AsyncMock(return_value=SimpleNamespace(message_id=123))
    asyncio.run(show_survey(message, first_start=False))
    assert survey.survey_report()["shown"] == 1
    message.answer.assert_awaited_once()
    asyncio.run(show_survey(message, first_start=False))
    message.answer.assert_awaited_once()
    message.from_user.id = 99
    asyncio.run(show_survey(message, first_start=False))
    message.answer.assert_awaited_once()


def test_legacy_answers_remain_in_reports(survey_db):
    from datetime import datetime, timezone
    with survey.crm_db.session() as db:
        db.add(survey.SurveyResponse(user_id=99, survey=survey.DEFAULT, answer="Поиск",
                                    created_at=datetime.now(timezone.utc), answered_at=datetime.now(timezone.utc)))
        db.commit()
    assert survey.survey_report()["answered"] == 1
    assert survey.undelivered_survey(99) is None


def test_navigation_leaves_other_answer_and_reaches_menu(survey_db):
    from datetime import datetime, timezone
    from aiogram.dispatcher.event.bases import UNHANDLED
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.memory import MemoryStorage
    from aiogram.fsm.storage.base import StorageKey
    from aiogram.types import Message, Chat, User
    from bot.handlers import acquisition_survey as handler
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=12, user_id=12))
    message = Message(message_id=7, date=datetime.now(timezone.utc), chat=Chat(id=12, type="private"),
                      from_user=User(id=12, is_bot=False, first_name="Клиент"), text="Оплата")

    async def scenario():
        await state.set_state(handler.SurveyState.other)
        result = await handler.router.propagate_event(
            "message", message, state=state, raw_state=handler.SurveyState.other.state,
        )
        assert result is UNHANDLED
        assert await state.get_state() is None

    asyncio.run(scenario())


@pytest.mark.parametrize("owner,role", [(True, "customer"), (False, "manager"), (False, "executor")])
def test_staff_and_owner_cannot_answer(survey_db, monkeypatch, owner, role):
    from bot.handlers import acquisition_survey as handler
    offer_survey(12)
    monkeypatch.setattr(handler, "is_owner", lambda uid: owner)
    monkeypatch.setattr(handler, "current_role", AsyncMock(return_value=role))
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12), data="acquisition:0", answer=AsyncMock())
    asyncio.run(handler.choose_answer(callback, AsyncMock()))
    assert survey.survey_report()["answered"] == 0
    assert callback.answer.await_args.kwargs["show_alert"]
