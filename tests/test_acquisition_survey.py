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


@pytest.fixture
def survey_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    survey.SurveyVersion.__table__.create(engine)
    survey.SurveyResponse.__table__.create(engine)
    monkeypatch.setattr(survey.crm_db._engine, "_Session", sessionmaker(engine, expire_on_commit=False))
    yield
    engine.dispose()


def test_once_and_answer_is_immutable(survey_db):
    assert survey.begin_survey(12)["question"] == "Откуда вы о нас узнали?"
    assert survey.begin_survey(12) is None
    assert survey.answer_survey(12, 1)
    assert not survey.answer_survey(12, 2)
    assert survey.begin_survey(12) is None
    report = survey.survey_report()
    assert report["shown"] == report["answered"] == 1
    assert report["answers"][0]["answer"] == survey.DEFAULT["options"][1]


def test_versions_preserve_pending_and_historical_answers(survey_db):
    survey.begin_survey(1)
    new = survey.save_survey("Новый вопрос", ["Новый вариант"], True, 99)
    assert survey.begin_survey(2)["id"] == new["id"]
    assert survey.answer_survey(1, 0)
    assert survey.answer_survey(2, 0)
    rows = {row["user_id"]: row for row in survey.survey_report()["answers"]}
    assert rows[1]["question"] == survey.DEFAULT["question"]
    assert rows[2]["question"] == "Новый вопрос"
    assert len(survey.survey_report()["groups"]) == 2


def test_other_validation_and_disabled_survey(survey_db):
    survey.begin_survey(1)
    assert not survey.answer_survey(1, -1)
    assert not survey.answer_survey(1, 4, " ")
    assert not survey.answer_survey(1, 4, "x" * 1001)
    assert survey.answer_survey(1, 4, " На конференции ")
    assert survey.survey_report()["answers"][0]["other"] == "На конференции"
    survey.save_survey("Вопрос", ["Источник"], False, 99)
    assert survey.begin_survey(2) is None


def test_api_configuration_report_and_csv(survey_db):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[owner_user] = lambda: SimpleNamespace(telegram_id=99)
    with TestClient(app) as client:
        response = client.put("/api/owner/survey", json={"question": "Источник?", "options": ["Поиск"]})
        assert response.status_code == 200
        survey.begin_survey(5)
        survey.answer_survey(5, 1, "=HYPERLINK(1)")
        assert client.get("/api/owner/survey").json()["report"]["answered"] == 1
        export = client.get("/api/owner/survey/export")
        assert export.status_code == 200
        assert "'=HYPERLINK(1)" in export.content.decode("utf-8-sig")
        assert client.put("/api/owner/survey", json={"question": "", "options": []}).status_code == 422


def test_validation_rejects_duplicate_and_reserved_answers():
    for options in (["Поиск", "поиск"], ["Другое"]):
        with pytest.raises(ValueError):
            SurveyInput(question="Источник?", options=options)
    assert export_cell(" +2") == "' +2"


def test_standard_answer_removes_question(survey_db, monkeypatch):
    from bot.handlers import acquisition_survey as handler
    survey.begin_survey(12)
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
    survey.begin_survey(12)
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
