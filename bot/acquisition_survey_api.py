"""Owner configuration and export of acquisition survey responses."""
import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator

from bot.acquisition_survey import (
    StaleSurveyVersion, current_survey, iter_survey_answers, save_survey, survey_report, survey_versions,
)
from bot.owner_access_api import owner_user
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/owner/survey")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class SurveyInput(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    options: list[Label] = Field(min_length=1, max_length=8)
    enabled: bool = True
    expected_version: str = Field(pattern=r"^(initial|[a-f0-9]{32})$")

    @field_validator("options")
    @classmethod
    def unique_options(cls, options):
        normalized = [value.casefold() for value in options]
        if len(set(normalized)) != len(options) or "другое" in normalized:
            raise ValueError("Варианты должны отличаться. «Другое» добавляется автоматически.")
        return options


@router.get("")
async def get_survey(
    user: WebAppUser = Depends(owner_user),
    version: str | None = Query(default=None, pattern=r"^(initial|[a-f0-9]{32})$"),
    page: int = Query(default=0, ge=0),
):
    return {"survey": current_survey(), "versions": survey_versions(),
            "report": survey_report(version=version, page=page)}


@router.put("")
async def update_survey(body: SurveyInput, user: WebAppUser = Depends(owner_user)):
    try:
        return save_survey(body.question, body.options, body.enabled, user.telegram_id,
                           expected_version=body.expected_version)
    except StaleSurveyVersion as exc:
        raise HTTPException(409, str(exc)) from exc


def export_cell(value):
    text = str(value or "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def export_rows(version):
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Telegram ID", "Версия", "Вопрос", "Ответ", "Другой источник", "Дата UTC"])
    yield b"\xef\xbb\xbf" + output.getvalue().encode("utf-8")
    for row in iter_survey_answers(version):
        output.seek(0)
        output.truncate()
        writer.writerow([export_cell(row[key]) for key in (
            "user_id", "version", "question", "answer", "other", "answered_at",
        )])
        yield output.getvalue().encode("utf-8")


@router.get("/export")
async def export_survey(
    user: WebAppUser = Depends(owner_user),
    version: str | None = Query(default=None, pattern=r"^(initial|[a-f0-9]{32})$"),
):
    return StreamingResponse(export_rows(version), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="acquisition-survey.csv"'})
