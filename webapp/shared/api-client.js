(() => {
  "use strict";

  function initData() {
    return window.TelegramAuth?.initData() || window.Telegram?.WebApp?.initData || "";
  }

  function responseError(payload, status) {
    const detail = payload?.detail;
    let message = "Ошибка запроса";
    if (typeof detail === "string") message = detail;
    else if (typeof detail?.message === "string") message = detail.message;
    else if (Array.isArray(detail)) {
      message = detail.map(item => item.msg || "Некорректное значение").join(". ");
    }
    const error = new Error(message);
    error.status = status;
    error.code = detail?.code;
    error.payload = payload;
    return error;
  }

  function createClient(prefix, { sendFalsyBody = true } = {}) {
    const productionMode =
      document.querySelector('meta[name="webapp-production"]')?.content === "1";
    const devAdminId = productionMode
      ? ""
      : document.querySelector('meta[name="dev-admin-id"]')?.content || "";

    async function request(path = "", options = {}) {
      if (!initData() && !devAdminId) await window.TelegramAuth?.ready();
      const url = path.startsWith("/api/") ? path : prefix + path;
      const headers = {};
      const data = initData();
      if (data) headers.Authorization = "tma " + data;
      else if (devAdminId) headers["X-Dev-Admin-Id"] = devAdminId;
      const init = { method: options.method || "GET", headers };
      const hasBody = sendFalsyBody ? options.body !== undefined : Boolean(options.body);
      if (hasBody) {
        if (options.body instanceof FormData) init.body = options.body;
        else {
          headers["Content-Type"] = "application/json";
          init.body = JSON.stringify(options.body);
        }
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
      if (!response.ok) throw responseError(payload, response.status);
      return payload;
    }

    return { request, initData };
  }

  window.SharedAPI = { createClient };
})();
