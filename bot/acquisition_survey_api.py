"""Owner configuration and export of acquisition survey responses."""
import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field, StringConstraints, field_validator

from bot.acquisition_survey import current_survey, save_survey, survey_report
from bot.owner_access_api import owner_user
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/owner/survey")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class SurveyInput(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    options: list[Label] = Field(min_length=1, max_length=8)
    enabled: bool = True

    @field_validator("options")
    @classmethod
    def unique_options(cls, options):
        normalized = [value.casefold() for value in options]
        if len(set(normalized)) != len(options) or "другое" in normalized:
            raise ValueError("Варианты должны отличаться. «Другое» добавляется автоматически.")
        return options


@router.get("")
async def get_survey(user: WebAppUser = Depends(owner_user)):
    return {"survey": current_survey(), "report": survey_report()}


@router.put("")
async def update_survey(body: SurveyInput, user: WebAppUser = Depends(owner_user)):
    return save_survey(body.question, body.options, body.enabled, user.telegram_id)


def export_cell(value):
    text = str(value or "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


@router.get("/export")
async def export_survey(user: WebAppUser = Depends(owner_user)):
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Telegram ID", "Версия", "Вопрос", "Ответ", "Другой источник", "Дата UTC"])
    for row in survey_report()["answers"]:
        writer.writerow([export_cell(row[key]) for key in (
            "user_id", "version", "question", "answer", "other", "answered_at",
        )])
    return Response(content=output.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="acquisition-survey.csv"'})
