"""Server-side owner reports with real XLSX/CSV/JSON/PDF artifacts."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from bot.owner_analytics import (
    category_analytics,
    finance_obligations,
    finance_operations,
    finance_summary,
    marketing_analytics,
    product_analytics,
    repeat_analytics,
    sales_analytics,
    seasonality_analytics,
    team_analytics,
)
from bot.owner_model import now_iso, now_utc, settings_document

SECTION_TITLES = {
    "summary": "Сводка",
    "finance": "Финансы",
    "sales": "Продажи",
    "categories": "Категории",
    "team": "Команда",
    "marketing": "Маркетинг",
    "product": "Продуктовая аналитика",
    "repeat": "Повторные заказы",
    "seasonality": "Сезонность",
    "methodology": "Методика",
}

FORMATS = {"xlsx", "csv", "json", "pdf"}

README_TEXT = """Superuser V1.1 — выгрузка отчёта CSV

Состав архива:
- <section>.csv — по одному файлу на выбранный раздел;
- manifest.json — параметры, период, список файлов, кодировка и schema_version;
- dictionary.json — словарь колонок по каждому разделу;
- README.txt — эта памятка.

Формат CSV:
- кодировка UTF-8 с BOM (utf-8-sig), разделитель — запятая;
- первая строка — заголовки колонок;
- денежные суммы в отчёте указаны в рублях (RUB), исходные факты CRM — в копейках;
- пустое или неизвестное значение обозначается пустой ячейкой, а не нулём;
- строки, начинающиеся с =, +, - или @, экранируются апострофом для защиты от формул.

Период отчёта: [from, to) в часовом поясе, указанном в manifest.json.
Данные сформированы сервером на момент снимка; прогнозы и экстраполяция отсутствуют.
"""


def report_root() -> Path:
    from bot import storage as storage_module

    root = Path(storage_module.DATA_DIR) / "owner_reports"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@"}:
        return "'" + value
    return value


def _cell_value(value: Any) -> Any:
    """Spreadsheet-safe scalar for nested cohort/actual payloads."""
    value = _safe(value)
    if isinstance(value, (dict, list)):
        return _safe(json.dumps(value, ensure_ascii=False))
    return value


def _metric_rows(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "Показатель": _safe(row.get("label")),
            "Значение": row.get("value") if row.get("value") is not None else "н/д",
            "Единица": row.get("unit"),
            "Числитель": row.get("numerator"),
            "Знаменатель": row.get("denominator"),
            "Выборка": row.get("sample_size"),
            "Качество": row.get("quality"),
            "Определение": _safe(row.get("definition")),
        }
        for row in metrics
    ]


def _params_body(params: dict[str, Any]) -> dict[str, Any]:
    return {
        "from": params.get("from"), "to_exclusive": params.get("to"),
        "timezone": params.get("timezone"), "mode": params.get("mode") or "calendar",
        "as_of": params.get("as_of"), "sections": params.get("sections") or list(SECTION_TITLES),
    }


def _finance_rows(summary: dict, operations: dict, obligations: dict) -> dict[str, Any]:
    return {
        "columns": ["Тип", "Объект", "Сумма, ₽", "Фактическая дата", "Актор", "Ссылка", "Качество"],
        "rows": [
            {
                "Тип": row.get("type_label"), "Объект": _safe(row.get("title")),
                "Сумма, ₽": row.get("amount_rub"), "Фактическая дата": row.get("actual_at"),
                "Актор": row.get("actor_id"), "Ссылка": _safe(row.get("reference")),
                "Качество": row.get("quality"),
            }
            for row in operations.get("operations", [])
        ],
        "metrics": summary.get("metrics", []),
        "obligations": obligations,
    }


def collect_sections(st, params: dict[str, Any]) -> dict[str, dict[str, Any]]:
    period_kwargs = {
        "date_from": params.get("from"), "date_to": params.get("to"),
        "timezone_name": params.get("timezone"),
    }
    selected = list(dict.fromkeys(params.get("sections") or list(SECTION_TITLES)))
    result: dict[str, dict[str, Any]] = {}
    for section in selected:
        if section not in SECTION_TITLES:
            continue
        if section == "summary":
            from bot.owner_analytics import overview

            data = overview(st, **period_kwargs)
            result[section] = {
                "columns": ["Показатель", "Значение", "Единица", "Качество"],
                "rows": _metric_rows(data["metrics"]),
                "signals": data.get("signals", []),
            }
        elif section == "finance":
            result[section] = _finance_rows(
                finance_summary(st, **period_kwargs),
                finance_operations(st, **period_kwargs),
                finance_obligations(st),
            )
        elif section == "sales":
            data = sales_analytics(st, **period_kwargs)
            result[section] = {
                "columns": ["Показатель", "Значение", "Единица", "Числитель", "Знаменатель"],
                "rows": _metric_rows(data["metrics"]),
                "funnel": data["funnel"], "daily": data["daily"],
            }
        elif section == "categories":
            data = category_analytics(st, **period_kwargs)
            result[section] = {"columns": list(data["rows"][0]) if data["rows"] else [], "rows": data["rows"]}
        elif section == "team":
            data = team_analytics(st, **period_kwargs)
            result[section] = {"columns": list(data["rows"][0]) if data["rows"] else [], "rows": data["rows"]}
        elif section == "marketing":
            data = marketing_analytics(st, **period_kwargs)
            result[section] = {"columns": list(data["rows"][0]) if data["rows"] else [], "rows": data["rows"],
                               "funnel": data["funnel"]}
        elif section == "product":
            data = product_analytics(st, **period_kwargs)
            result[section] = {"columns": ["Вкладка", "Данные"], "rows": [
                {"Вкладка": "Воронка", "Данные": _safe(json.dumps(data["funnel"], ensure_ascii=False))},
                {"Вкладка": "Кнопки", "Данные": _safe(json.dumps(data["buttons"], ensure_ascii=False))},
                {"Вкладка": "Пути", "Данные": _safe(json.dumps(data["paths"], ensure_ascii=False))},
                {"Вкладка": "Ошибки", "Данные": _safe(json.dumps(data["errors"], ensure_ascii=False))},
                {"Вкладка": "Время", "Данные": _safe(json.dumps(data["time"], ensure_ascii=False))},
                {"Вкладка": "Устройства", "Данные": _safe(json.dumps(data["devices"], ensure_ascii=False))},
                {"Вкладка": "Отзывы", "Данные": _safe(json.dumps(data["feedback"], ensure_ascii=False))},
                {"Вкладка": "Версии", "Данные": _safe(json.dumps(data["versions"], ensure_ascii=False))},
            ], "quality": data.get("quality", {})}
        elif section == "repeat":
            result[section] = {
                "columns": ["Показатель", "Значение", "Единица"],
                "rows": _metric_rows(repeat_analytics(st, **period_kwargs)["metrics"]),
            }
        elif section == "seasonality":
            data = seasonality_analytics(st, **period_kwargs)
            result[section] = {"columns": list(data["rows"][0]) if data["rows"] else [], "rows": data["rows"]}
        elif section == "methodology":
            result[section] = {
                "columns": ["Правило", "Описание"],
                "rows": [
                    {"Правило": "Деньги", "Описание": "Копейки в источнике, RUB при отображении; без прогнозов."},
                    {"Правило": "Период", "Описание": "[from, to) в часовом поясе владельца, затем UTC."},
                    {"Правило": "Заявки и заказы", "Описание": "Заявка request_key, заказ root_order; этапы не увеличивают число заказов."},
                    {"Правило": "Маркетинг", "Описание": "Переходы, люди и заказы считаются раздельно; факт периода и когорта в окне наблюдения не смешиваются."},
                    {"Правило": "Продукт", "Описание": "Шаги формы имеют собственные ID; обязательные шаги засчитываются только полным набором; отправка — доменный факт CRM."},
                    {"Правило": "Приватность", "Описание": "Нет Telegram ID, переписки, реквизитов и сырых visitor mapping."},
                ],
            }
    return result


def _table_columns(section: dict[str, Any]) -> list[str]:
    columns = list(section.get("columns") or [])
    for row in section.get("rows") or []:
        for key in row:
            if key not in columns:
                columns.append(key)
    return columns


def _write_xlsx(path: Path, sections: dict[str, dict[str, Any]], params: dict[str, Any]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Параметры"
    summary.append(["Параметр", "Значение"])
    for key, value in _params_body(params).items():
        rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
        summary.append([key, _safe(rendered)])
    summary.freeze_panes = "A2"
    summary["A1"].font = Font(bold=True)
    summary["B1"].font = Font(bold=True)
    for key, section in sections.items():
        title = SECTION_TITLES.get(key, key)[:31]
        sheet = workbook.create_sheet(title=title)
        columns = _table_columns(section)
        if not columns:
            columns = ["Результат"]
            section["rows"] = [{"Результат": "Нет данных"}]
        sheet.append(columns)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="245AD1")
        for row in section.get("rows") or []:
            sheet.append([
                row.get(column) if isinstance(row.get(column), (int, float))
                else _cell_value(row.get(column))
                for column in columns
            ])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, column in enumerate(columns, start=1):
            width = min(60, max(12, len(str(column)) + 2))
            sheet.column_dimensions[get_column_letter(index)].width = width
    workbook.save(path)


def _write_csv(path: Path, sections: dict[str, dict[str, Any]], params: dict[str, Any]) -> None:
    from io import StringIO

    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        manifest = []
        dictionary = []
        for key, section in sections.items():
            title = SECTION_TITLES.get(key, key)
            columns = _table_columns(section) or ["Результат"]
            output = StringIO()
            writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for row in section.get("rows") or [{"Результат": "Нет данных"}]:
                writer.writerow({column: _cell_value(row.get(column)) for column in columns})
            name = f"{key}.csv"
            archive.writestr(name, ("\ufeff" + output.getvalue()).encode("utf-8"))
            manifest.append({"section": key, "title": title, "file": name,
                             "rows": len(section.get("rows") or [])})
            for column in columns:
                dictionary.append({"section": key, "column": column})
        archive.writestr("README.txt", README_TEXT.encode("utf-8"))
        archive.writestr("manifest.json", json.dumps({
            "schema_version": "1.0", "params": _params_body(params), "files": manifest,
            "readme": "README.txt", "separator": ",", "encoding": "utf-8-sig", "created_at": now_iso(),
        }, ensure_ascii=False, indent=2).encode("utf-8"))
        archive.writestr("dictionary.json", json.dumps(dictionary, ensure_ascii=False, indent=2).encode("utf-8"))


def _write_json(path: Path, sections: dict[str, dict[str, Any]], params: dict[str, Any]) -> None:
    payload = {
        "schema_version": "1.0", "generated_at": now_iso(), "params": _params_body(params),
        "units": {"money": "RUB", "source_money": "kopecks", "count": "integer", "percent": "%"},
        "sections": sections,
        "quality": {"missing_values": "null", "test_events_excluded": True, "no_client_identity": True},
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _pdf_font(pdf) -> bool:
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
    ]
    for font_path in candidates:
        if font_path.exists():
            pdf.add_font("OwnerSans", "", str(font_path))
            pdf.set_font("OwnerSans", size=9)
            return True
    pdf.set_font("Helvetica", size=9)
    return False


def _write_pdf(path: Path, sections: dict[str, dict[str, Any]], params: dict[str, Any]) -> None:
    import textwrap

    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_margins(12, 12, 12)
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    unicode_font = _pdf_font(pdf)
    pdf.set_font_size(16)
    pdf.set_x(pdf.l_margin)
    pdf.cell(0, 10, "Отчёт владельца · Superuser V1.1", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font_size(9)
    body = _params_body(params)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 5, f"Период: {body['from']} — {body['to_exclusive']} · {body['timezone']}")
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 5, "Документ сформирован сервером. Данные на момент снимка; без прогнозов.")
    for key, section in sections.items():
        pdf.ln(3)
        pdf.set_font_size(13)
        pdf.set_x(pdf.l_margin)
        pdf.cell(0, 7, SECTION_TITLES.get(key, key), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font_size(8)
        columns = _table_columns(section)[:5]
        if columns:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 4, " · ".join(str(column) for column in columns))
            for row in (section.get("rows") or [])[:300]:
                text = " | ".join(
                    str(row.get(column) if row.get(column) is not None else "н/д")
                    for column in columns
                )
                if not unicode_font:
                    text = text.encode("latin-1", "replace").decode("latin-1")
                for line in textwrap.wrap(text[:500], width=96, break_long_words=True) or [""]:
                    pdf.set_x(pdf.l_margin)
                    pdf.multi_cell(pdf.epw, 3.5, line)
    pdf.output(str(path))


def generate_artifact(report: dict[str, Any], files: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    import hashlib

    fmt = report["format"]
    path = report_root() / f"{report['id']}.{fmt}"
    if fmt == "xlsx":
        _write_xlsx(path, files, params)
    elif fmt == "csv":
        _write_csv(path, files, params)
    elif fmt == "json":
        _write_json(path, files, params)
    elif fmt == "pdf":
        _write_pdf(path, files, params)
    else:
        raise ValueError("unsupported report format")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def expires_at() -> str:
    from bot import storage as storage_module

    ttl = int(settings_document(storage_module.store).get("report_ttl_days") or 7)
    return (now_utc() + timedelta(days=ttl)).isoformat()
