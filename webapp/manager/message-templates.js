/* Server-backed chat message templates (customer / executor). */
(() => {
  "use strict";
  const api = () => window.ManagerAPI;
  const store = { customer: [], executor: [], globalCustomer: [], globalExecutor: [] };

  function pathFor(role) {
    return role === "executor"
      ? "/api/manager/executor-message-templates"
      : "/api/manager/message-templates";
  }

  function expandTemplateText(r, role, text) {
    if (!text) return "";
    const st = typeof currentStage === "function" ? currentStage(r) : null;
    const values = {
      order: r.displayId || r.id,
      recipient: typeof roleName === "function" ? roleName(r, role) : "",
      amount:
        typeof rub === "function"
          ? rub(
              role === "executor"
                ? st?.fee ?? r.payout ?? 0
                : st?.price ?? r.amount ?? 0,
            )
          : String(role === "executor" ? r.payout : r.amount ?? ""),
      deadline:
        typeof fmtDue === "function"
          ? fmtDue(
              role === "executor"
                ? st?.execDue || r.executorDeadline || r.customerDeadline || r.due
                : st?.clientDue || r.customerDeadline || r.due,
            )
          : String(r.due || ""),
    };
    if (role === "customer" && r.person) values.customer = r.person;
    const allowed = role === "customer"
      ? ["order", "recipient", "amount", "deadline", "customer"]
      : ["order", "recipient", "amount", "deadline"];
    return text.replace(/\{([^{}]+)\}/g, (_, key) => {
      if (!allowed.includes(key)) return `{${key}}`;
      const v = values[key];
      return v != null && String(v).trim() ? String(v) : "";
    });
  }

  function validateTemplateVariables(role, text) {
    const allowed =
      role === "customer"
        ? new Set(["order", "recipient", "amount", "deadline", "customer"])
        : new Set(["order", "recipient", "amount", "deadline"]);
    const unknown = [...text.matchAll(/\{([^{}]+)\}/g)]
      .map((m) => m[1])
      .filter((k) => !allowed.has(k));
    return unknown.length ? `Неизвестная переменная: {${unknown[0]}}` : "";
  }

  function chatTemplatesFor(r, role) {
    const globalKey = role === "executor" ? "globalExecutor" : "globalCustomer";
    const global = (store[globalKey] || []).map((t) => ({
      id: "g" + t.id,
      name: "Общий · " + t.title,
      text: t.body,
      builtin: true,
    }));
    const builtin =
      typeof macrosFor === "function"
        ? macrosFor(r, role).map(([name, text], i) => ({
            id: `b${i}`,
            name,
            text,
            builtin: true,
          }))
        : [];
    const saved = (store[role] || []).map((t) => ({
      id: t.id,
      name: t.title,
      text: t.body,
      builtin: false,
    }));
    return [...global, ...saved, ...builtin];
  }

  function resolveTemplate(r, role, entry) {
    if (!entry) return "";
    if (entry.builtin) return entry.text;
    return expandTemplateText(r, role, entry.text);
  }

  async function loadMessageTemplates(role) {
    if (!api()?.request) return;
    try {
      const data = await api().request(pathFor(role));
      store[role] = data.templates || [];
    } catch {
      store[role] = store[role] || [];
    }
  }

  async function loadGlobalMessageTemplates() {
    if (!api()?.request) return;
    try {
      const data = await api().request("/api/manager/global-message-templates");
      store.globalCustomer = data.customer || [];
      store.globalExecutor = data.executor || [];
    } catch {
      store.globalCustomer = store.globalCustomer || [];
      store.globalExecutor = store.globalExecutor || [];
    }
  }

  async function loadAllMessageTemplates() {
    await Promise.all([
      loadGlobalMessageTemplates(),
      loadMessageTemplates("customer"),
      loadMessageTemplates("executor"),
    ]);
  }

  async function saveTemplate(role, { id, title, body }) {
    const payload = { title: title.trim(), body: body.trim() };
    if (id) {
      await api().request(`${pathFor(role)}/${encodeURIComponent(id)}`, {
        method: "PUT",
        body: payload,
      });
    } else {
      await api().request(pathFor(role), { method: "POST", body: payload });
    }
    await loadMessageTemplates(role);
  }

  async function deleteTemplate(role, id) {
    await api().request(`${pathFor(role)}/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
    await loadMessageTemplates(role);
  }

  async function reorderTemplates(role, ids) {
    const data = await api().request(`${pathFor(role)}/order`, {
      method: "PUT",
      body: { ids },
    });
    store[role] = data.templates || store[role];
  }

  window.ManagerTemplates = Object.freeze({
    store,
    pathFor,
    expandTemplateText,
    validateTemplateVariables,
    chatTemplatesFor,
    resolveTemplate,
    loadMessageTemplates,
    loadAllMessageTemplates,
    saveTemplate,
    deleteTemplate,
    reorderTemplates,
  });
})();