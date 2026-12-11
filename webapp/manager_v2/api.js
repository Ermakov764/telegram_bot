/* Telegram credentials stay in memory and are sent only to this origin. */
(() => {
  "use strict";
  const telegram = window.Telegram?.WebApp;
  const DESKTOP_PLATFORMS = new Set(["tdesktop", "macos", "web", "weba", "unigram", "unknown"]);
  function desktopLike() {
    const platform = telegram?.platform || "unknown";
    return DESKTOP_PLATFORMS.has(platform);
  }
  function applyThemeVars(tp = telegram?.themeParams || {}) {
    const root = document.documentElement.style;
    if (tp.bg_color) root.setProperty("--bg", tp.bg_color);
    if (tp.secondary_bg_color) root.setProperty("--surface", tp.secondary_bg_color);
    if (tp.text_color) root.setProperty("--ink", tp.text_color);
    if (tp.hint_color) root.setProperty("--sub", tp.hint_color);
    if (tp.link_color) root.setProperty("--blue", tp.link_color);
  }
  function applyTelegramChrome() {
    if (!telegram) return;
    syncTelegramTheme();
  }
  function syncTelegramTheme() {
    if (!telegram) return;
    const scheme = telegram.colorScheme === "dark" ? "dark" : "light";
    document.documentElement.classList.toggle("tg-theme-dark", scheme === "dark");
    document.documentElement.classList.toggle("tg-theme-light", scheme === "light");
    applyThemeVars(telegram.themeParams || {});
    const tp = telegram.themeParams || {};
    if (tp.bg_color) {
      document.body.style.background = tp.bg_color;
      document.documentElement.style.background = tp.bg_color;
      try {
        telegram.setHeaderColor(tp.bg_color);
        telegram.setBackgroundColor(tp.bg_color);
      } catch { /* ignore */ }
    }
  }
  function maximizeWebApp() {
    if (!telegram) return;
    try { telegram.expand?.(); } catch { /* Older clients may not support expanding. */ }
    if (typeof telegram.requestFullscreen === "function") {
      try { telegram.requestFullscreen(); } catch { /* ignore */ }
    }
    applyDesktopViewport();
  }
  function exitWebAppFullscreen() {
    if (!telegram || typeof telegram.exitFullscreen !== "function") return;
    try { telegram.exitFullscreen(); } catch { /* ignore */ }
    try { telegram.expand?.(); } catch { /* Older clients may not support expanding. */ }
    applyDesktopViewport();
  }
  function updateViewportButton() {
    const btn = document.getElementById("tgViewportBtn");
    if (!btn || !telegram) return;
    if (!desktopLike()) {
      btn.hidden = true;
      return;
    }
    btn.hidden = false;
    btn.textContent = telegram.isFullscreen ? "Свернуть окно" : "На весь экран";
  }
  function wireViewportButton() {
    const btn = document.getElementById("tgViewportBtn");
    if (!btn || !telegram) return;
    btn.addEventListener("click", () => {
      if (telegram.isFullscreen) exitWebAppFullscreen();
      else maximizeWebApp();
      updateViewportButton();
    });
    telegram.onEvent?.("fullscreenChanged", () => {
      updateViewportButton();
      applyDesktopViewport();
    });
    updateViewportButton();
  }
  function applyDesktopViewport() {
    if (!telegram || !desktopLike()) return;
    const height = window.innerHeight || telegram.viewportHeight || 1;
    const px = `${height}px`;
    document.documentElement.style.height = px;
    document.documentElement.style.minHeight = px;
    document.body.style.minHeight = px;
    document.body.style.height = px;
    document.body.style.overflow = "auto";
    const shell = document.querySelector(".shell");
    if (shell) {
      shell.style.minHeight = px;
      shell.style.height = px;
    }
  }
  if (telegram) {
    try { telegram.ready?.(); } catch { /* Continue if the client bridge is unavailable. */ }
    try { telegram.expand?.(); } catch { /* Continue with the available window size. */ }
    const platform = telegram.platform || "unknown";
    document.documentElement.classList.add(`tg-platform-${platform}`);
    if (desktopLike()) {
      document.documentElement.classList.add("tg-use-vh");
      applyDesktopViewport();
      telegram.onEvent?.("viewportChanged", applyDesktopViewport);
      window.addEventListener("resize", applyDesktopViewport);
      wireViewportButton();
    }
    syncTelegramTheme();
    telegram.onEvent?.("themeChanged", syncTelegramTheme);
  }
  const productionMode = document.querySelector('meta[name="webapp-production"]')?.content === "1";
  let devManagerId = productionMode ? "" : document.querySelector('meta[name="dev-manager-id"]')?.content || "";
  function scrubInitDataFromUrl() {
    try {
      const url = new URL(location.href);
      let changed = false;
      if (url.searchParams.has("tgWebAppData")) {
        url.searchParams.delete("tgWebAppData");
        changed = true;
      }
      if (url.hash.includes("tgWebAppData")) {
        url.hash = "";
        changed = true;
      }
      if (changed) history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    } catch { /* ignore */ }
  }
  function initData() {
    const direct = telegram?.initData || "";
    if (direct) {
      scrubInitDataFromUrl();
      return direct;
    }
    if (productionMode) return "";
    const hash = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
    if (hash) return hash;
    const query = new URLSearchParams(location.search).get("tgWebAppData");
    return query || "";
  }
  let httpGeneration = 0;
  function bumpHttpGeneration() {
    httpGeneration += 1;
    return httpGeneration;
  }
  function authHeaders() {
    const headers = { Accept: "application/json", "Ngrok-Skip-Browser-Warning": "1" };
    if (initData()) headers.Authorization = `tma ${initData()}`;
    else if (devManagerId) headers["X-Dev-Manager-Id"] = devManagerId;
    return headers;
  }
  async function request(path, { method = "GET", body, version, requestId, blob = false, keepalive = false } = {}) {
    const generation = httpGeneration;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 60000);
    const headers = authHeaders();
    if (body !== undefined && !(body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    if (version !== undefined) headers["If-Match"] = String(version);
    if (requestId) headers["Idempotency-Key"] = requestId;
    try {
      const response = await fetch(path, {
        method,
        body,
        headers,
        signal: controller.signal,
        cache: "no-store",
        keepalive: Boolean(keepalive),
      });
      if (generation !== httpGeneration) {
        throw Object.assign(new Error("Ответ устарел — экран уже сменился"), { status: 409, stale: true });
      }
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        const error = new Error(typeof data.detail === "string" ? data.detail : "Не удалось выполнить действие");
        error.status = response.status;
        throw error;
      }
      return blob ? await response.blob() : await response.json();
    } catch (error) {
      if (error.name === "AbortError") throw new Error("Операция выполняется дольше обычного. Обновите карточку для проверки результата.");
      throw error;
    } finally {
      clearTimeout(timeout);
    }
  }
  window.ManagerAPI = Object.freeze({
    request, authHeaders, initData, bumpHttpGeneration, desktopLike, applyTelegramChrome, applyDesktopViewport, syncTelegramTheme, maximizeWebApp,
    bootstrap: (lite = true) =>
      request(`/api/manager/bootstrap?lite=${lite ? "true" : "false"}`),
    requestDetail: (appId) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}`),
    conversation: (appId, { role = "customer", after = "", limit = 80 } = {}) => {
      const q = new URLSearchParams({ role, limit: String(limit) });
      if (after) q.set("after", after);
      return request(`/api/manager/requests/${encodeURIComponent(appId)}/conversation?${q}`);
    },
    listRequests: ({
      panel = "apps",
      filter: uiFilter = "all",
      search = "",
      status = "all",
      statuses = "",
      sort = "priority",
      offset = 0,
      limit = 12,
      board = true,
    } = {}) => {
      const q = new URLSearchParams({
        panel,
        ui_filter: uiFilter,
        search,
        status,
        sort,
        offset: String(offset),
        limit: String(limit),
        board: board ? "true" : "false",
      });
      const workspace = window.ManagerWorkspaceQuery?.(panel);
      if (workspace?.quick) q.set("quick", workspace.quick);
      if (workspace?.pinned) q.set("pinned", workspace.pinned);
      if (statuses) q.set("statuses", statuses);
      return request(`/api/manager/requests?${q}`);
    },
    saveQuoteDraft: (appId, values, version) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}/quote-draft`, {
        method: "PUT",
        body: { values },
        version,
      }),
    command: (id, command, payload, version, requestId) => request(`/api/manager/requests/${encodeURIComponent(id)}/commands`, {method:"POST", body:{command,payload}, version, requestId}),
    commandStatus: (appId, commandKey) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}/commands/${encodeURIComponent(commandKey)}`),
    saveQuoteDraftKeepalive: (appId, values, version) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}/quote-draft`, {
        method: "PUT",
        body: { values },
        version,
        keepalive: true,
      }),
    upload: (id, files, category, version, requestId, comment = "") => {
      const body = new FormData();
      for (const file of files) body.append("files", file, file.name);
      body.append("category", category);
      body.append("comment", comment);
      return request(`/api/manager/requests/${encodeURIComponent(id)}/files`, {method:"POST", body, version, requestId});
    },
    file: (id) => request(`/api/manager/files/${encodeURIComponent(id)}/download`, {blob:true}),
    previewCapabilities: () => request("/api/manager/files/preview-capabilities"),
    preview: async (id) => {
      let last = null;
      for (let attempt = 0; attempt < 45; attempt += 1) {
        last = await request(`/api/manager/files/${encodeURIComponent(id)}/preview`);
        if (!last || last.kind !== "pending") return last;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      return last;
    },
    archive: (id, fileIds) => request(`/api/manager/requests/${encodeURIComponent(id)}/archive`, {method:"POST", body:{file_ids:fileIds}, blob:true}),
    events: (since = 0, epoch = "") =>
      request(`/api/manager/events?since=${encodeURIComponent(since)}&epoch=${encodeURIComponent(epoch || "")}`),
    handoffs: () => request("/api/manager/handoffs"),
    previewHandoff: (body) =>
      request("/api/manager/handoffs/preview", { method: "POST", body }),
    createHandoff: (body) =>
      request("/api/manager/handoffs", { method: "POST", body }),
    acceptHandoff: (id, expectedVersion) =>
      request(`/api/manager/handoffs/${encodeURIComponent(id)}/accept`, {
        method: "POST",
        body: { expected_version: expectedVersion },
      }),
    cancelHandoff: (id, reason) =>
      request(`/api/manager/handoffs/${encodeURIComponent(id)}/cancel`, {
        method: "POST",
        body: { reason },
      }),
    sendCustomerChat: (appId, { text = "", files = [], caption = "", replyToMsgId = "" } = {}) => {
      const path = files.length > 1
        ? `/api/manager/applications/${encodeURIComponent(appId)}/messages/files`
        : files.length === 1
          ? `/api/manager/applications/${encodeURIComponent(appId)}/messages/file`
          : `/api/manager/applications/${encodeURIComponent(appId)}/messages`;
      if (!files.length) return request(path, { method: "POST", body: { text } });
      const body = new FormData();
      if (files.length === 1) body.append("file", files[0], files[0].name);
      else for (const file of files) body.append("files", file, file.name);
      if (caption) body.append("caption", caption);
      if (replyToMsgId) body.append("reply_to_msg_id", replyToMsgId);
      body.append("group", files.length > 1 ? "1" : "0");
      return request(path, { method: "POST", body });
    },
    messageTemplates: (role = "customer") =>
      request(
        role === "executor"
          ? "/api/manager/executor-message-templates"
          : "/api/manager/message-templates",
      ),
    saveMessageTemplate: (role, { id, title, body }) =>
      id
        ? request(
            `${role === "executor" ? "/api/manager/executor-message-templates" : "/api/manager/message-templates"}/${encodeURIComponent(id)}`,
            { method: "PUT", body: { title, body } },
          )
        : request(
            role === "executor"
              ? "/api/manager/executor-message-templates"
              : "/api/manager/message-templates",
            { method: "POST", body: { title, body } },
          ),
    deleteMessageTemplate: (role, id) =>
      request(
        `${role === "executor" ? "/api/manager/executor-message-templates" : "/api/manager/message-templates"}/${encodeURIComponent(id)}`,
        { method: "DELETE" },
      ),
    reorderMessageTemplates: (role, ids) =>
      request(
        `${role === "executor" ? "/api/manager/executor-message-templates" : "/api/manager/message-templates"}/order`,
        { method: "PUT", body: { ids } },
      ),
    ufsSheets: (fileId) => request(`/api/manager/files/${encodeURIComponent(fileId)}/sheets`),
    ufsSheetCells: (fileId, sheetId, { row = 0, rows = 100, col = 0, cols = 30 } = {}) => {
      const q = new URLSearchParams({
        row: String(row),
        rows: String(rows),
        col: String(col),
        cols: String(cols),
      });
      return request(
        `/api/manager/files/${encodeURIComponent(fileId)}/sheets/${encodeURIComponent(sheetId)}/cells?${q}`,
      );
    },
    ufsSearch: (appId, { query, mode = "metadata", cursor = 0, limit = 50 } = {}) => {
      const q = new URLSearchParams({
        query,
        mode,
        cursor: String(cursor),
        limit: String(limit),
      });
      return request(`/api/manager/requests/${encodeURIComponent(appId)}/ufs/search?${q}`);
    },
    ufsCompleteness: (appId, body) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}/ufs/completeness`, {
        method: "POST",
        body,
      }),
    ufsFileVersions: (fileId, cursor = 0, limit = 50) =>
      request(
        `/api/manager/files/${encodeURIComponent(fileId)}/ufs/versions?cursor=${cursor}&limit=${limit}`,
      ),
    ufsStartDiff: (fileId, body) =>
      request(`/api/manager/files/${encodeURIComponent(fileId)}/ufs/diff`, { method: "POST", body }),
    ufsPollDiff: (fileId, jobId, versionB = "") => {
      const q = versionB ? `?version_b=${encodeURIComponent(versionB)}` : "";
      return request(
        `/api/manager/files/${encodeURIComponent(fileId)}/ufs/diff/jobs/${encodeURIComponent(jobId)}${q}`,
      );
    },
    ufsCreateManifest: (appId, body) =>
      request(`/api/manager/requests/${encodeURIComponent(appId)}/ufs/manifests`, {
        method: "POST",
        body,
      }),
    ufsGetManifest: (appId, manifestId) =>
      request(
        `/api/manager/requests/${encodeURIComponent(appId)}/ufs/manifests/${encodeURIComponent(manifestId)}`,
      ),
    ufsManifestZip: (appId, manifestId) =>
      request(
        `/api/manager/requests/${encodeURIComponent(appId)}/ufs/manifests/${encodeURIComponent(manifestId)}/zip`,
        { method: "POST" },
      ),
    sendExecutorChat: (orderId, { text = "", files = [], caption = "", replyToMsgId = "", batchId = "" } = {}) => {
      if (!files.length) {
        return request(`/api/manager/orders/${encodeURIComponent(orderId)}/executor-chat`, { method: "POST", body: { text } });
      }
      const body = new FormData();
      if (replyToMsgId) body.append("reply_to_msg_id", replyToMsgId);
      if (files.length === 1) {
        body.append("file", files[0], files[0].name);
        if (caption) body.append("caption", caption);
        return request(`/api/manager/orders/${encodeURIComponent(orderId)}/executor-chat/file`, { method: "POST", body });
      }
      for (const file of files) body.append("files", file, file.name);
      if (caption) body.append("caption", caption);
      body.append("idempotency_key", batchId || crypto.randomUUID());
      return request(`/api/manager/orders/${encodeURIComponent(orderId)}/executor-chat/files`, { method: "POST", body });
    },
  });
})();
