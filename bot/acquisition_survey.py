"""Versioned acquisition survey and one lifetime response per customer."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, JSON, String, Text, func, or_, select, update
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.exc import IntegrityError

from bot import crm_db

DEFAULT = {
    "id": "initial", "question": "Откуда вы о нас узнали?",
    "options": [
        "Соцсети (TikTok, VK Клипы, VK посты, Instagram)",
        "Рассказал знакомый или одногруппник",
        "Прочитал статью (Дзен, vc.ru, Яндекс Кью)",
        "Нашёл в поиске",
    ],
    "enabled": True,
}


class SurveyVersion(crm_db.Base):
    __tablename__ = "crm_acquisition_surveys"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    document: Mapped[dict] = mapped_column(JSON)
    actor_id: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SurveyConfiguration(crm_db.Base):
    __tablename__ = "crm_acquisition_survey_configuration"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version_id: Mapped[str] = mapped_column(String(32))


class SurveyDelivery(crm_db.Base):
    __tablename__ = "crm_acquisition_survey_deliveries"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class StaleSurveyVersion(ValueError):
    pass


class SurveyResponse(crm_db.Base):
    __tablename__ = "crm_acquisition_responses"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    survey: Mapped[dict] = mapped_column(JSON)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    other: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def _current_survey(db):
    configuration = db.get(SurveyConfiguration, "main")
    if configuration:
        row = db.get(SurveyVersion, configuration.version_id)
    else:
        row = db.scalar(select(SurveyVersion).order_by(
            SurveyVersion.created_at.desc(), SurveyVersion.id.desc(),
        ).limit(1))
    return dict(row.document) if row else dict(DEFAULT)


def current_survey():
    with crm_db.session() as db:
        return _current_survey(db)


def save_survey(question, options, enabled, actor_id, *, expected_version=None):
    with crm_db.session() as db:
        # Seed the lock row for installations whose survey versions predate it.
        if db.get(SurveyConfiguration, "main") is None:
            version_id = _current_survey(db)["id"]
            try:
                with db.begin_nested():
                    db.add(SurveyConfiguration(id="main", version_id=version_id))
                    db.flush()
            except IntegrityError:
                pass
        configuration = db.scalar(select(SurveyConfiguration).where(
            SurveyConfiguration.id == "main",
        ).with_for_update().execution_options(populate_existing=True))
        if expected_version is not None and configuration.version_id != expected_version:
            raise StaleSurveyVersion("Опрос изменён в другой панели. Обновите страницу и проверьте актуальные настройки.")
        previous = _current_survey(db)
        if (previous["question"], previous["options"], previous["enabled"]) == (question, options, enabled):
            db.commit()
            return previous
        document = {"id": uuid4().hex, "question": question, "options": options, "enabled": enabled}
        db.add(SurveyVersion(id=document["id"], document=document, actor_id=actor_id,
                             created_at=datetime.now(timezone.utc)))
        configuration.version_id = document["id"]
        db.commit()
    return document


def begin_survey(user_id):
    document = current_survey()
    if not document["enabled"]:
        return None
    with crm_db.session() as db:
        if db.get(SurveyResponse, user_id):
            return None
        try:
            with db.begin_nested():
                db.add(SurveyResponse(user_id=user_id, survey=document, created_at=datetime.now(timezone.utc)))
                db.add(SurveyDelivery(user_id=user_id))
                db.flush()
        except IntegrityError:
            return None
        db.commit()
    return document


def undelivered_survey(user_id):
    with crm_db.session() as db:
        delivery = db.get(SurveyDelivery, user_id)
        response = db.get(SurveyResponse, user_id)
        if delivery and delivery.message_id is None and response and response.answered_at is None:
            return dict(response.survey)
    return None


def mark_survey_delivered(user_id, message_id):
    with crm_db.session() as db:
        db.execute(update(SurveyDelivery).where(SurveyDelivery.user_id == user_id).values(message_id=message_id))
        db.commit()


def pending_survey(user_id):
    with crm_db.session() as db:
        row = db.get(SurveyResponse, user_id)
        return dict(row.survey) if row and row.answered_at is None else None


def answer_survey(user_id, index, other=None):
    document = pending_survey(user_id)
    if not document or index < 0 or index > len(document["options"]):
        return False
    is_other = index == len(document["options"])
    if is_other and (not other or not other.strip() or len(other) > 1000):
        return False
    answer = "Другое" if is_other else document["options"][index]
    with crm_db.session() as db:
        result = db.execute(update(SurveyResponse).where(
            SurveyResponse.user_id == user_id, SurveyResponse.answered_at.is_(None),
        ).values(answer=answer, other=other.strip() if is_other else None,
                 answered_at=datetime.now(timezone.utc)))
        db.commit()
        return result.rowcount == 1


def _answer_document(row):
    return {"user_id": row.user_id, "version": row.survey["id"],
            "question": row.survey["question"], "answer": row.answer,
            "other": row.other, "answered_at": row.answered_at.isoformat() if row.answered_at else None}


def survey_versions():
    with crm_db.session() as db:
        rows = db.scalars(select(SurveyVersion).order_by(SurveyVersion.created_at.desc())).all()
        return [{"id": row.id, "question": row.document["question"], "actor_id": row.actor_id,
                 "created_at": row.created_at.isoformat(), "enabled": row.document["enabled"]}
                for row in rows] + [{"id": "initial", "question": DEFAULT["question"],
                                    "actor_id": None, "created_at": None, "enabled": True}]


def _report_conditions(version):
    # Rows created before delivery tracking was introduced were already shown.
    delivered = or_(
        ~select(SurveyDelivery.user_id).where(SurveyDelivery.user_id == SurveyResponse.user_id).exists(),
        select(SurveyDelivery.user_id).where(
            SurveyDelivery.user_id == SurveyResponse.user_id, SurveyDelivery.message_id.is_not(None),
        ).exists(),
    )
    conditions = [delivered]
    if version:
        conditions.append(SurveyResponse.survey["id"].as_string() == version)
    return conditions


def survey_report(*, version=None, page=0, page_size=50):
    conditions = _report_conditions(version)
    with crm_db.session() as db:
        shown, answered = db.execute(select(func.count(), func.count(SurveyResponse.answered_at)).select_from(
            SurveyResponse,
        ).where(*conditions)).one()
        answered_conditions = [*conditions, SurveyResponse.answered_at.is_not(None)]
        page = max(0, min(page, max(0, (answered - 1) // page_size)))
        rows = db.scalars(select(SurveyResponse).where(*answered_conditions).order_by(
            SurveyResponse.answered_at.desc(), SurveyResponse.user_id,
        ).offset(page * page_size).limit(page_size)).all()
        version_column = SurveyResponse.survey["id"].as_string()
        question_column = SurveyResponse.survey["question"].as_string()
        groups = db.execute(select(version_column, question_column, SurveyResponse.answer, func.count()).where(
            *answered_conditions,
        ).group_by(version_column, question_column, SurveyResponse.answer).order_by(version_column, SurveyResponse.answer)).all()
        return {"shown": shown, "answered": answered, "pending": shown - answered,
                "page": page, "pages": max(1, (answered + page_size - 1) // page_size),
                "answers": [_answer_document(row) for row in rows],
                "groups": [{"version": key, "question": question, "answer": answer, "count": count}
                           for key, question, answer, count in groups]}


def iter_survey_answers(version=None):
    with crm_db.independent_session() as db:
        rows = db.scalars(select(SurveyResponse).where(
            *_report_conditions(version), SurveyResponse.answered_at.is_not(None),
        ).order_by(SurveyResponse.answered_at.desc(), SurveyResponse.user_id).execution_options(yield_per=500))
        for row in rows:
            yield _answer_document(row)
