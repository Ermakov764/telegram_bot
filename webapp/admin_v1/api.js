(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  const prefix = "/api/admin";

  function initData() {
    return window.TelegramAuth?.initData() || window.Telegram?.WebApp?.initData || "";
  }

  const productionMode =
    document.querySelector('meta[name="webapp-production"]')?.content === "1";
  const devAdminId = productionMode
    ? ""
    : document.querySelector('meta[name="dev-admin-id"]')?.content || "";

  function headers(extra = {}) {
    const h = { ...extra };
    const data = initData();
    if (data) h.Authorization = "tma " + data;
    else if (devAdminId) h["X-Dev-Admin-Id"] = devAdminId;
    return h;
  }

  async function request(path = "", options = {}) {
    if (!initData() && !devAdminId) await window.TelegramAuth?.ready();
    const url = path.startsWith("/api/") ? path : prefix + path;
    const init = {
      method: options.method || "GET",
      headers: headers(
        options.body && !(options.body instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {},
      ),
    };
    if (options.body) {
      init.body =
        options.body instanceof FormData
          ? options.body
          : JSON.stringify(options.body);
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
      const error = new Error(payload?.detail || "Ошибка запроса");
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  window.AdminAPI = { request, initData };
  if (tg) {
    try {
      tg.ready();
      tg.expand?.();
    } catch {
      /* ignore */
    }
  }
})();
