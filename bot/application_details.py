"""Поля и валидация расширенной заявки; сроки принимаются по Москве."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LAB_TYPES = {'lab', 'practice'}
PART_TYPES = {'thesis_higher', 'thesis_spo', 'article_vak1'}

def parse_customer_deadline(text: str, now=None) -> str:
    local = datetime.strptime(text.strip(), '%d.%m.%Y %H:%M').replace(tzinfo=ZoneInfo('Europe/Moscow'))
    current = now or datetime.now(timezone.utc)
    if local < current + timedelta(hours=24):
        raise ValueError('Срок должен быть не раньше чем через 24 часа.')
    return local.astimezone(timezone.utc).isoformat()

def required_attachments(app) -> int:
    return max(1, app.parts_count) if app.work_type_code == 'article_vak1' else 1

def validate_application_details(app, now=None) -> str | None:
    if not app.detailed_form: return None
    from bot.work_types import WORK_TYPES
    if app.work_type_code not in {row[0] for row in WORK_TYPES}: return 'Выберите вид работы.'
    if not 3 <= len((app.topic or '').strip()) <= 500 or len((app.discipline or '').strip()) < 2: return 'Укажите тему и дисциплину.'
    if not (app.description or '').strip(): return 'Укажите описание или знак —.'
    try:
        deadline = datetime.fromisoformat(app.customer_deadline_at or '')
        if deadline.tzinfo is None or deadline < (now or datetime.now(timezone.utc)) + timedelta(hours=24): return 'Укажите срок не раньше чем через 24 часа.'
    except (ValueError, TypeError): return 'Укажите корректный срок.'
    details = app.work_details or {}; code = app.work_type_code
    if code in LAB_TYPES:
        if details.get('complexity') not in ('простая', 'средняя', 'сложная'): return 'Укажите сложность.'
        positions = details.get('positions') or []
        if not 1 <= len(positions) <= 5 or any(not isinstance(p, dict) or not str(p.get('topic') or '').strip() or not str(p.get('discipline') or '').strip() for p in positions): return 'Укажите от 1 до 5 позиций с темами и дисциплинами.'
    if code == 'formatting' and not (isinstance(details.get('page_count'), int) and 1 <= details['page_count'] <= 10000): return 'Укажите количество страниц.'
    if code in PART_TYPES and (not 2 <= app.parts_count <= 10 or len(details.get('parts') or []) != app.parts_count or any(not str(p).strip() for p in details.get('parts', []))): return 'Укажите от 2 до 10 частей работы.'
    need = required_attachments(app)
    if len(app.draft_attachments or []) < need: return f'Прикрепите не менее {need} файл(ов).'
    return None

def format_application_details(app) -> str:
    from bot.formatting import escape_html
    if not app.detailed_form: return ''
    details = app.work_details or {}; lines = []
    if app.discipline: lines.append(f'• Дисциплина: {escape_html(app.discipline[:100])}')
    if app.customer_deadline_at:
        try:
            date = datetime.fromisoformat(app.customer_deadline_at).astimezone(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y %H:%M МСК')
            lines.append(f'• Срок: {date}')
        except (ValueError, TypeError): pass
    if details.get('complexity'): lines.append(f'• Сложность: {escape_html(details["complexity"])}')
    if details.get('positions'):
        lines.append('• Позиции: ' + '; '.join(f'{escape_html(p["topic"][:50])} — {escape_html(p["discipline"][:50])}' for p in details['positions']))
    if details.get('page_count'): lines.append(f'• Страниц: {details["page_count"]}')
    if details.get('journal_target'): lines.append(f'• Журнал: {escape_html(details["journal_target"][:100])}')
    if details.get('parts'): lines.append('• Части: ' + '; '.join(escape_html(p[:40]) for p in details['parts']))
    return '\n'.join(lines) + ('\n' if lines else '')
