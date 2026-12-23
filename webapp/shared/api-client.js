(() => {
  "use strict";

  function initData() {
    return window.TelegramAuth?.initData() || window.Telegram?.WebApp?.initData || "";
  }

  function authHeaders({ data = initData(), role = "", devId = "", headers = {} } = {}) {
    const result = { ...headers };
    if (data) {
      result.Authorization = "tma " + data;
      result["X-Telegram-Init-Data"] = data;
    } else if (devId && role && document.querySelector('meta[name="webapp-production"]')?.content !== "1") {
      result[`X-Dev-${role}-Id`] = devId;
    }
    return result;
  }

  async function fetchResponse(url, options = {}, policy = {}) {
    const attempts = (options.method || "GET").toUpperCase() === "GET" ? (policy.retries || 0) + 1 : 1;
    for (let attempt = 0; attempt < attempts; attempt++) {
      const controller = policy.timeoutMs ? new AbortController() : null;
      const timer = controller ? setTimeout(() => controller.abort(), policy.timeoutMs) : null;
      try {
        const response = await fetch(url, { ...options, ...(controller ? { signal: controller.signal } : {}) });
        return policy.consume ? await policy.consume(response) : response;
      } catch (error) {
        const networkFailure = error instanceof TypeError || error.name === "AbortError";
        if (networkFailure && attempt + 1 < attempts) {
          await new Promise(resolve => setTimeout(resolve, policy.retryDelayMs || 750));
          continue;
        }
        if (networkFailure && policy.networkMessage) throw new Error(policy.networkMessage);
        if (error.name === "AbortError" && policy.timeoutMessage) throw new Error(policy.timeoutMessage);
        throw error;
      } finally {
        if (timer !== null) clearTimeout(timer);
      }
    }
  }

  function responseError(payload, status, fallback = "Ошибка запроса") {
    const detail = payload?.detail ?? payload?.error;
    let message = fallback;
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

  function createClient(prefix, { sendFalsyBody = true, timeoutMs = 0 } = {}) {
    const productionMode =
      document.querySelector('meta[name="webapp-production"]')?.content === "1";
    const devAdminId = productionMode
      ? ""
      : document.querySelector('meta[name="dev-admin-id"]')?.content || "";

    async function request(path = "", options = {}) {
      if (!initData() && !devAdminId) await window.TelegramAuth?.ready();
      const url = path.startsWith("/api/") ? path : prefix + path;
      const headers = authHeaders({ data: initData(), role: "Admin", devId: devAdminId });
      const init = { method: options.method || "GET", headers };
      const hasBody = sendFalsyBody ? options.body !== undefined : Boolean(options.body);
      if (hasBody) {
        if (options.body instanceof FormData) init.body = options.body;
        else {
          headers["Content-Type"] = "application/json";
          init.body = JSON.stringify(options.body);
        }
      }
      const response = await fetchResponse(url, init, { timeoutMs, timeoutMessage: "Сервер не ответил вовремя. Повторите открытие панели." });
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

  async function readResponse(response, { blob = false, fallback } = {}) {
    if (response.ok && blob) return response.blob();
    const payload = await response.json().catch(error => {
      if (error instanceof TypeError || error.name === "AbortError") throw error;
      return {};
    });
    if (!response.ok) throw responseError(payload, response.status, fallback);
    return payload;
  }

  window.SharedAPI = { createClient, authHeaders, fetchResponse, readResponse, responseError };
})();
