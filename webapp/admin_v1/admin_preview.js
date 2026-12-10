(() => {
  "use strict";

  const PDF_EMBED_MAX_BYTES = 25 * 1024 * 1024;

  function $(id) {
    return document.getElementById(id);
  }

  async function fileBlob(api, fileId) {
    const blob = await api.request("/files/" + encodeURIComponent(fileId) + "/download", {
      blob: true,
    });
    return blob;
  }

  function renderPdfIframe(body, blobUrl, name) {
    body.replaceChildren();
    const frame = document.createElement("iframe");
    frame.title = "Просмотр PDF " + name;
    frame.setAttribute("sandbox", "");
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.src = blobUrl;
    const note = document.createElement("p");
    note.className = "ad-preview-note";
    note.textContent =
      "Встроенный просмотр зависит от WebView. Если экран пустой — переключитесь на текстовую версию или скачайте оригинал.";
    body.append(frame, note);
  }

  function renderTextPreview(body, preview) {
    body.replaceChildren();
    if (preview?.kind === "html" && preview.html) {
      const wrap = document.createElement("div");
      wrap.className = "ad-html-preview";
      const frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "");
      frame.title = "Предпросмотр документа";
      frame.srcdoc = preview.html;
      wrap.append(frame);
      body.append(wrap);
      return;
    }
    const pre = document.createElement("pre");
    pre.textContent = preview?.text || "Текст недоступен";
    body.append(pre);
  }

  async function renderSpreadsheet(api, body, fileId, preview) {
    let sheets = preview.sheets || [];
    if (!sheets.length) {
      const index = await api.request("/files/" + encodeURIComponent(fileId) + "/sheets");
      sheets = index.items || [];
    }
    if (!sheets.length) throw new Error("Листы таблицы недоступны");
    body.replaceChildren();
    const tabs = document.createElement("div");
    tabs.className = "ad-row";
    const grid = document.createElement("div");
    grid.className = "ad-sheet-grid";
    const status = document.createElement("p");
    const more = document.createElement("button");
    more.type = "button";
    more.className = "ad-btn secondary";
    more.textContent = "Следующие строки";
    const state = {sheet: String(sheets[0].sheet_id), next: null, request: 0};
    async function load(append) {
      const current = ++state.request;
      const query = new URLSearchParams({row: String(append ? state.next : 0), rows: "50"});
      const data = await api.request("/files/" + encodeURIComponent(fileId) + "/sheets/" + encodeURIComponent(state.sheet) + "/cells?" + query);
      if (current !== state.request) return;
      if (!append) grid.replaceChildren(document.createElement("table"));
      const table = grid.querySelector("table");
      const byRow = new Map();
      for (const cell of data.cells || []) {
        if (!byRow.has(cell.row)) byRow.set(cell.row, new Map());
        byRow.get(cell.row).set(cell.col, cell.value);
      }
      for (const cells of byRow.values()) {
        const tr = document.createElement("tr");
        const last = Math.max(...cells.keys());
        for (let col = 0; col <= last; col++) {
          const td = document.createElement("td");
          td.textContent = String(cells.get(col) ?? "");
          tr.append(td);
        }
        table.append(tr);
      }
      state.next = data.next_cursor ?? null;
      more.hidden = state.next === null;
      status.textContent = "Показано строк: " + (state.next ?? data.total_rows ?? 0);
      for (const button of tabs.children) button.classList.toggle("primary", button.dataset.sheet === state.sheet);
    }
    for (const sheet of sheets) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ad-btn secondary";
      button.dataset.sheet = String(sheet.sheet_id);
      button.textContent = sheet.name || "Лист " + sheet.sheet_id;
      button.onclick = () => {state.sheet = button.dataset.sheet; void load(false).catch(showError)};
      tabs.append(button);
    }
    function showError(error) { status.textContent = error.message || "Ошибка загрузки листа"; }
    more.onclick = () => void load(true).catch(showError);
    body.append(tabs, grid, status, more);
    await load(false);
  }

  async function renderPdfJs(body, blob, name, pageCount) {
    if (!window.ManagerPdfViewer?.renderPdfCanvas) {
      throw new Error("PDF.js недоступен");
    }
    const maxPages = pageCount > 100 ? 100 : Math.min(pageCount || 100, 100);
    body.setAttribute("aria-busy", "true");
    try {
      await window.ManagerPdfViewer.renderPdfCanvas(body, blob, {
        maxPages,
        fileName: name,
      });
    } finally {
      body.removeAttribute("aria-busy");
    }
  }

  async function open(api, fileId, nameHint = "Файл") {
    const dlg = $("adFilePreview");
    if (!dlg) return;
    const title = $("adFilePreviewTitle");
    const meta = $("adFilePreviewMeta");
    const body = $("adFilePreviewBody");
    const toggle = $("adFilePreviewToggle");
    const dl = $("adFilePreviewDownload");
    title.textContent = nameHint;
    meta.textContent = "Загрузка…";
    body.replaceChildren();
    const wait = document.createElement("div");
    wait.className = "ad-preview-wait";
    wait.textContent = "Загружаем файл…";
    body.append(wait);
    let objectUrl = "";
    let closed = false;
    const thumbUrls = [];
    const onClose = () => {
      closed = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      thumbUrls.forEach((url) => URL.revokeObjectURL(url));
      dlg.removeEventListener("close", onClose);
    };
    dlg.addEventListener("close", onClose);
    dlg.showModal();
    try {
      const originalBlob = await fileBlob(api, fileId);
      if (closed) return;
      let blob = originalBlob;
      let head = (await blob.slice(0, 8).text()).trim();
      let isPdf = /\.pdf$/i.test(nameHint) || head.startsWith("%PDF");
      const isImage = /\.(png|jpe?g|webp|gif|heic)$/i.test(nameHint);
      objectUrl = URL.createObjectURL(blob);
      const previewMeta = await api
        .request("/files/" + encodeURIComponent(fileId) + "/preview")
        .catch(() => null);
      if (closed) return;
      if (!isPdf && previewMeta?.kind === "pdf" && previewMeta.url) {
        const source = new URL(previewMeta.url, location.origin);
        blob = await api.request("/files/" + encodeURIComponent(fileId) + "/download" + source.search, {blob: true});
        if (closed) return;
        head = (await blob.slice(0, 8).text()).trim();
        isPdf = head.startsWith("%PDF");
        URL.revokeObjectURL(objectUrl);
        objectUrl = URL.createObjectURL(blob);
      }
      const compare = $("adFileCompare");
      compare.hidden = true;
      const versions = await api.request("/files/" + encodeURIComponent(fileId) + "/ufs/versions").catch(() => null);
      if (closed) return;
      const items = versions?.items || [];
      if (items.length >= 2) {
        compare.hidden = false;
        compare.onclick = async () => {
          compare.disabled = true;
          try {
            body.replaceChildren(document.createTextNode("Сравниваем версии…"));
            const previous = items.find(item => item.version_id !== versions.current_version_id);
            if (!previous) throw new Error("Предыдущая версия отсутствует");
            const started = await api.request("/files/" + encodeURIComponent(fileId) + "/ufs/diff", {
              method: "POST", body: {version_a: previous.version_id, version_b: versions.current_version_id,
                kind: ["xlsx", "spreadsheet"].includes(previewMeta?.kind) ? "spreadsheet" : "text"},
            });
            let job;
            for (let attempt = 0; attempt < 30 && !closed; attempt++) {
              job = await api.request("/files/" + encodeURIComponent(fileId) + "/ufs/diff/jobs/" + encodeURIComponent(started.job_id) + "?version_b=" + encodeURIComponent(versions.current_version_id));
              if (["completed", "failed", "cancelled"].includes(job.state)) break;
              await new Promise(resolve => setTimeout(resolve, 1000));
            }
            if (closed) return;
            if (job?.state !== "completed") throw new Error("Сравнение ещё не готово");
            const output = document.createElement("pre");
            const changes = job.diff?.hunks?.length ? job.diff.hunks : (job.diff?.cell_changes || []);
            output.textContent = changes.length ? JSON.stringify(changes, null, 2) : "Изменения не найдены";
            body.replaceChildren(output);
          } catch (error) {
            body.textContent = error.message || "Не удалось сравнить версии";
          } finally {compare.disabled = false;}
        };
      }
      const parts = [];
      if (blob.size) parts.push(Math.round(blob.size / 1024) + " КБ");
      if (previewMeta?.page_count) parts.push(previewMeta.page_count + " стр.");
      meta.textContent = parts.join(" · ") || nameHint;

      const showText = async () => {
        const p =
          previewMeta ||
          (await api.request("/files/" + encodeURIComponent(fileId) + "/preview"));
        renderTextPreview(body, p);
        toggle.textContent = isPdf ? "Визуальный PDF" : "Обновить";
        toggle.onclick = () => void showVisual();
      };
      const showVisual = async () => {
        if (isImage) {
          body.replaceChildren();
          const img = document.createElement("img");
          img.alt = nameHint;
          img.src = objectUrl;
          body.append(img);
          toggle.hidden = true;
          return;
        }
        if (!isPdf) {
          await showText();
          return;
        }
        if (blob.size <= PDF_EMBED_MAX_BYTES && head.startsWith("%PDF")) {
          renderPdfIframe(body, objectUrl, nameHint);
          toggle.textContent = "Текстовая версия";
          toggle.onclick = () => void showText();
        } else {
          await renderPdfJs(body, blob, nameHint, previewMeta?.page_count || 0);
          toggle.textContent = "Текстовая версия";
          toggle.onclick = () => void showText();
        }
      };

      toggle.hidden = false;
      dl.onclick = async (e) => {
        e.preventDefault();
        const url = URL.createObjectURL(originalBlob);
        const a = document.createElement("a");
        a.href = url;
        a.download = nameHint;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      };

      const large =
        (previewMeta?.page_count || 0) > 35 || blob.size > PDF_EMBED_MAX_BYTES;
      if (isPdf && previewMeta?.pdf_mode === "thumbs" && previewMeta.page_thumbs?.length) {
        body.replaceChildren();
        const gallery = document.createElement("div");
        gallery.className = "ad-preview-thumbnails";
        body.append(gallery);
        for (const thumb of previewMeta.page_thumbs) {
          const source = new URL(thumb.url, location.origin);
          const imageBlob = await api.request("/files/" + encodeURIComponent(fileId) + "/download" + source.search, {blob: true});
          if (!dlg.open) break;
          const url = URL.createObjectURL(imageBlob);
          thumbUrls.push(url);
          const figure = document.createElement("figure");
          const image = document.createElement("img");
          image.src = url;
          image.alt = `Страница ${thumb.page}`;
          const caption = document.createElement("figcaption");
          caption.textContent = `Страница ${thumb.page}`;
          figure.append(image, caption);
          gallery.append(figure);
        }
        toggle.textContent = "Визуальный PDF";
        toggle.onclick = () => void showVisual();
      } else if (["spreadsheet", "xlsx"].includes(previewMeta?.kind) && (previewMeta.paged || previewMeta.sheets?.length)) {
        toggle.hidden = true;
        await renderSpreadsheet(api, body, fileId, previewMeta);
      } else if (previewMeta?.kind === "media") {
        toggle.hidden = true;
        body.replaceChildren();
        const player = document.createElement(previewMeta.media_type === "video" ? "video" : "audio");
        player.controls = true;
        player.src = objectUrl;
        body.append(player);
      } else if (isPdf && !large && head.startsWith("%PDF")) {
        toggle.textContent = "Текстовая версия";
        toggle.onclick = () => void showText();
        renderPdfIframe(body, objectUrl, nameHint);
      } else if (isPdf) {
        toggle.textContent = "Визуальный PDF";
        toggle.onclick = () => void showVisual();
        await renderPdfJs(body, blob, nameHint, previewMeta?.page_count || 0);
      } else if (isImage) {
        await showVisual();
      } else if (previewMeta) {
        toggle.textContent = "Обновить";
        toggle.onclick = () => void showText();
        await showText();
      } else {
        renderPdfIframe(body, objectUrl, nameHint);
      }
    } catch (err) {
      if (dlg.open) dlg.close();
      throw err;
    }
  }

  window.AdminPreview = { open };
})();
