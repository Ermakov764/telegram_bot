# File preview API (manager panel)

Встроенный preview-сервис (`bot/file_preview.py`), версия capabilities **2**.

## Capabilities

`GET /api/manager/files/preview-capabilities`

- `inline` — форматы с предпросмотром в UI  
- `listing_only` — zip / rar / 7z (только список, без распаковки)  
- `download_only` — если на сервере нет LibreOffice / unrar  
- `features` — `pdf_visual`, `libreoffice_doc`, `rar_listing`, `seven_zip_listing`, `download_range`  
- `pdf_visual_max_bytes` (25 МБ), `media_max_bytes` (80 МБ)

### Серверные зависимости (опционально)

| Формат | Пакет / бинарник |
|--------|------------------|
| `.doc` | LibreOffice (`soffice`, env `LIBREOFFICE_BIN`) |
| `.rar` | `rarfile` + `unrar` (`UNRAR_TOOL`) |
| `.7z` | `py7zr` |
| `.xls` | `xlrd` |

## Preview

`GET /api/manager/files/{file_id}/preview`

| kind | Форматы |
|------|---------|
| `pdf` | `.pdf` — `text` + `visual: true` до 25 МБ; клиент показывает iframe + переключатель «Текстовая версия» |
| `docx`, `pptx`, `doc`, `text` | текст |
| `xlsx`, `xls`, `csv` | HTML-таблица |
| `zip`, `rar`, `7z` | `entries[]` без распаковки |
| `media` | `.mp3`, `.wav`, `.ogg`, `.m4a`, `.mp4`, `.webm` — метаданные; клиент строит `<audio>` / `<video>` из blob |

## Download (оригинал + Range)

`GET /api/manager/files/{file_id}/download`

- `Accept-Ranges: bytes`, ответ `206` при заголовке `Range`  
- `?inline=1` — `Content-Disposition: inline` (для вспомогательных сценариев; Mini App использует blob + object URL)

## ZIP материалов

`POST /api/manager/requests/{app_id}/archive` — как раньше; один файл — прямое скачивание без архива.