/* Telegram credentials stay in memory and are sent only to this origin. */
(() => {
  "use strict";
  const telegram = window.Telegram?.WebApp;
  telegram?.ready();
  telegram?.expand();
  let devManagerId = document.querySelector('meta[name="dev-manager-id"]')?.content || "";
  function initData() {
    return telegram?.initData || new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";
  }
  function authHeaders() {
    const headers = { Accept: "application/json" };
    if (initData()) headers.Authorization = `tma ${initData()}`;
    else if (devManagerId) headers["X-Dev-Manager-Id"] = devManagerId;
    return headers;
  }
  async function request(path, { method = "GET", body, version, requestId, blob = false } = {}) {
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
      const response = await fetch(path, { method, body, headers, signal: controller.signal, cache: "no-store" });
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
    request, authHeaders, initData,
    bootstrap: () => request("/api/manager/bootstrap"),
    command: (id, command, payload, version, requestId) => request(`/api/manager/requests/${encodeURIComponent(id)}/commands`, {method:"POST", body:{command,payload}, version, requestId}),
    upload: (id, files, category, version, requestId, comment = "") => {
      const body = new FormData();
      for (const file of files) body.append("files", file, file.name);
      body.append("category", category);
      body.append("comment", comment);
      return request(`/api/manager/requests/${encodeURIComponent(id)}/files`, {method:"POST", body, version, requestId});
    },
    file: (id) => request(`/api/manager/files/${encodeURIComponent(id)}/download`, {blob:true}),
    preview: (id) => request(`/api/manager/files/${encodeURIComponent(id)}/preview`),
    archive: (id, fileIds) => request(`/api/manager/requests/${encodeURIComponent(id)}/archive`, {method:"POST", body:{file_ids:fileIds}, blob:true}),
  });
})();
