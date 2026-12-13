"""Reusable HTTP responses for file downloads.

Mini App endpoints serve the same bytes from Telegram and UFS. Keep range
parsing, cache headers and browser fallback markup in one adapter instead of
repeating them across FastAPI modules.
"""
from __future__ import annotations

import json

from fastapi import HTTPException, Request, Response

from bot.http_range import RangeHeaderError, parse_byte_range
from bot.webapp_files import content_disposition_filename


def file_range_response(
    raw: bytes,
    mime: str,
    name: str,
    request: Request,
    *,
    inline: bool = False,
    cache_control: str = "no-store",
) -> Response:
    """Return a full or single-range response with safe download headers."""
    size = len(raw)
    headers = {
        "Content-Disposition": content_disposition_filename(name, inline=inline),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": cache_control,
        "Accept-Ranges": "bytes",
    }
    range_header = (request.headers.get("range") or "").strip()
    if not range_header:
        return Response(raw, media_type=mime, headers=headers)
    try:
        byte_range = parse_byte_range(range_header, size)
    except RangeHeaderError as exc:
        raise HTTPException(
            416,
            "Некорректный Range",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        ) from exc
    if byte_range is None:
        raise HTTPException(
            416,
            "Range not satisfiable",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )
    headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{size}"
    headers["Content-Length"] = str(byte_range.length)
    return Response(
        raw[byte_range.start : byte_range.end + 1],
        status_code=206,
        media_type=mime,
        headers=headers,
    )


def browser_download_page(content_path: str, default_name: str) -> str:
    """Fallback page that downloads a file with fetch and closes the tab."""
    url_js = json.dumps(content_path, ensure_ascii=False)
    name_js = json.dumps(default_name, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Скачивание</title>
<style>
html {{ background: #1a1d29; }}
body {{ font-family: system-ui, sans-serif; background: #1a1d29; color: #e8e8ef; margin: 2rem; min-height: 100vh; }}
p {{ max-width: 28rem; line-height: 1.5; }}
</style>
</head>
<body>
<p id="status">Скачивание файла…</p>
<script>
(function () {{
  const url = {url_js};
  const defaultName = {name_js};
  const extra = {{ "ngrok-skip-browser-warning": "1" }};
  fetch(url, {{ headers: extra, credentials: "same-origin" }})
  .then(async (res) => {{
    const ct = (res.headers.get("content-type") || "").toLowerCase();
    if (!res.ok || ct.includes("application/json")) {{
      const txt = await res.text().catch(() => "");
      try {{
        const data = JSON.parse(txt);
        if (data && data.detail) throw new Error(data.detail);
      }} catch (err) {{
        if (err && err.message && err.message !== "[object Object]")
          throw err;
      }}
      throw new Error(
        txt.slice(0, 240) || "Файл не получен (закройте панель и нажмите «Скачать» снова)"
      );
    }}
      const cd = res.headers.get("Content-Disposition") || "";
      let fn = defaultName;
      const star = cd.match(/filename\\*=UTF-8''([^;]+)/i);
      const plain = cd.match(/filename="([^"]+)"/i);
      if (star) fn = decodeURIComponent(star[1]);
      else if (plain) fn = plain[1];
      const blob = await res.blob();
      if (blob.size < 48) throw new Error("Пустой или слишком короткий ответ");
      if (blob.size < 4096) {{
        const head = (await blob.slice(0, 96).text()).trim();
        if (head.startsWith("{{")) {{
          try {{
            const data = JSON.parse(head);
            throw new Error(data.detail || "Вместо файла пришла ошибка сервера");
          }} catch (parseErr) {{
            if (parseErr && parseErr.message) throw parseErr;
          }}
        }}
      }}
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = fn || defaultName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => {{
        URL.revokeObjectURL(a.href);
        try {{
          window.close();
        }} catch (_) {{
          /* ignore */
        }}
        setTimeout(() => {{
          const el = document.getElementById("status");
          if (!el) return;
          if (typeof window.closed !== "boolean" || !window.closed) {{
            el.textContent =
              "Готово — файл в «Загрузках». Можно закрыть вкладку.";
          }}
        }}, 450);
      }}, 900);
    }})
    .catch((e) => {{
      document.getElementById("status").textContent =
        "Не удалось скачать: " + (e && e.message ? e.message : e);
    }});
}})();
</script>
</body>
</html>"""
