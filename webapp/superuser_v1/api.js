(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  const productionMode =
    document.querySelector('meta[name="webapp-production"]')?.content === "1";
  const devAdminId = productionMode
    ? ""
    : document.querySelector('meta[name="dev-admin-id"]')?.content || "";

  function initData() {
    return window.TelegramAuth?.initData() || window.Telegram?.WebApp?.initData || "";
  }

  function headers(extra = {}) {
    const value = { ...extra };
    if (initData()) value.Authorization = "tma " + initData();
    else if (devAdminId) value["X-Dev-Admin-Id"] = devAdminId;
    return value;
  }

  async function request(path, options = {}) {
    if (!initData() && !devAdminId) await window.TelegramAuth?.ready();
    const url = path.startsWith("/api/") ? path : "/api/superuser" + path;
    const method = options.method || "GET";
    const init = { method, headers: headers() };
    if (options.body instanceof FormData) init.body = options.body;
    else if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(url, init);
    if (response.ok && options.blob) return response.blob();
    const text = await response.text();
    let payload = null;
    try {
      payload = text ? JSON.parse(text) : null;
    } catch {
      payload = { detail: text };
    }
    if (!response.ok) {
      const detail = payload?.detail;
      const error = new Error(
        typeof detail === "string" ? detail : detail?.message || "Ошибка запроса",
      );
      error.status = response.status;
      error.code = detail?.code;
      error.payload = payload;
      throw error;
    }
    return payload;
  }

  function saveBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name || "report";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }

  async function download(path, name) {
    const blob = await request(path, { blob: true });
    const filename = name || "report";
    saveBlob(blob, filename);
    return { blob, filename, size: blob.size };
  }

  window.OwnerAPI = { request, download, saveBlob, initData };
  if (tg) {
    try {
      tg.ready();
      tg.expand?.();
      tg.setHeaderColor?.("secondary_bg_color");
      tg.enableClosingConfirmation?.();
    } catch {
      /* Telegram host may be partial */
    }
  }
})();
