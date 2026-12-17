"""Run against an isolated PostgreSQL database supplied by the test runner."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from bot import acquisition_survey as survey


@pytest.fixture
def postgres_survey(monkeypatch):
    url = os.environ.get("TEST_SURVEY_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_SURVEY_POSTGRES_URL is required")
    schema = "survey_test_" + uuid4().hex
    admin_engine = create_engine(url)
    with admin_engine.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    for model in (survey.SurveyVersion, survey.SurveyConfiguration, survey.SurveyResponse, survey.SurveyDelivery):
        model.__table__.create(engine)
    monkeypatch.setattr(survey.crm_db._engine, "_Session", sessionmaker(engine, expire_on_commit=False))
    try:
        yield
    finally:
        engine.dispose()
        with admin_engine.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


def test_concurrent_initial_configuration_has_one_winner(postgres_survey):
    barrier = Barrier(2)

    def save(question):
        barrier.wait(timeout=10)
        try:
            return survey.save_survey(question, ["Источник"], True, 99, expected_version="initial")
        except survey.StaleSurveyVersion:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["Первый", "Второй"]))
    winners = [result for result in results if result]
    assert len(winners) == 1
    assert survey.current_survey()["id"] == winners[0]["id"]


def test_concurrent_answers_and_report(postgres_survey):
    barrier = Barrier(2)

    def begin(_):
        barrier.wait(timeout=10)
        return survey.begin_survey(12)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(result is not None for result in pool.map(begin, range(2))) == 1
    survey.mark_survey_delivered(12, 100)
    barrier.reset()

    def answer(index):
        barrier.wait(timeout=10)
        return survey.answer_survey(12, index)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(answer, range(2))) == 1
    report = survey.survey_report(version="initial")
    assert report["shown"] == report["answered"] == 1
    assert len(list(survey.iter_survey_answers("initial"))) == 1
