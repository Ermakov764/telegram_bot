"""Versioned acquisition survey and one lifetime response per customer."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, JSON, String, Text, select, update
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


class SurveyResponse(crm_db.Base):
    __tablename__ = "crm_acquisition_responses"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    survey: Mapped[dict] = mapped_column(JSON)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    other: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def current_survey():
    with crm_db.session() as db:
        row = db.scalar(select(SurveyVersion).order_by(SurveyVersion.created_at.desc(), SurveyVersion.id.desc()).limit(1))
        return dict(row.document) if row else dict(DEFAULT)


def save_survey(question, options, enabled, actor_id):
    document = {"id": uuid4().hex, "question": question, "options": options, "enabled": enabled}
    with crm_db.session() as db:
        db.add(SurveyVersion(id=document["id"], document=document, actor_id=actor_id,
                             created_at=datetime.now(timezone.utc)))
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
                db.flush()
        except IntegrityError:
            return None
        db.commit()
    return document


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


def survey_report():
    with crm_db.session() as db:
        rows = db.scalars(select(SurveyResponse).order_by(SurveyResponse.created_at.desc())).all()
        answers = [{"user_id": row.user_id, "version": row.survey["id"],
                    "question": row.survey["question"], "answer": row.answer,
                    "other": row.other, "answered_at": row.answered_at.isoformat() if row.answered_at else None}
                   for row in rows if row.answered_at]
        counts = {}
        for row in answers:
            key = (row["version"], row["question"], row["answer"])
            counts[key] = counts.get(key, 0) + 1
        return {"shown": len(rows), "answered": len(answers), "answers": answers,
                "groups": [{"version": key[0], "question": key[1], "answer": key[2], "count": count}
                           for key, count in counts.items()]}
