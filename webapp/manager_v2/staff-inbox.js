(() => {
  "use strict";
  const api = window.ManagerAPI,
    prefix = "/api/manager/workspace";
  const element = (id) => document.getElementById(id);
  const escape = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  let selected = "",
    messages = [],
    key = "",
    busy = false;
  const drafts = new Map();
  function error(err) {
    element("staffStatus").textContent = err.message;
  }
  async function loadThreads() {
    try {
      const data = await api.request(prefix + "/staff/threads");
      element("staffThreads").innerHTML =
        data.threads
          .map(
            (t) =>
              `<button class="v230-menu" data-thread="${escape(t.id)}"><span><strong>Менеджер ${escape(t.id)}</strong><small>${t.count} сообщений</small></span></button>`,
          )
          .join("") || '<p class="v230-empty">Обращений пока нет</p>';
      element("staffStatus").textContent = "Соединение установлено";
    } catch (err) {
      error(err);
    }
  }
  async function loadThread(id) {
    if (busy) return;
    if (selected && selected !== id) {
      drafts.set(selected, {
        text: element("staffText").value,
        files: [...element("staffFiles").files],
      });
      const draft = drafts.get(id);
      if (draft?.files.length) {
        error(new Error("Перед переключением отправьте или уберите вложения"));
        return;
      }
    }
    const changed = id !== selected;
    selected = id;
    try {
      const data = await api.request(
        prefix + "/staff/threads/" + encodeURIComponent(id),
      );
      if (selected !== id) return;
      messages = data.messages;
      element("staffTitle").textContent = "Менеджер " + id;
      element("staffMessages").innerHTML = messages
        .map(
          (m) =>
            `<div class="p31-bubble ${m.mine ? "mine" : ""}"><small>${escape(m.who)}</small>${escape(m.text)}${m.order ? `<p>Заявка ${escape(m.order)}</p>` : ""}${m.files.map((f) => `<button class="secondary" data-file="${escape(f.id)}">${escape(f.name)} ↓</button>`).join("")}<time>${escape(new Date(m.time).toLocaleString("ru-RU"))}</time></div>`,
        )
        .join("");
      element("staffReply").hidden = false;
      if (changed) {
        element("staffText").value = drafts.get(id)?.text || "";
        element("staffFiles").value = "";
        key = "";
      }
    } catch (err) {
      error(err);
    }
  }
  element("refreshInbox").onclick = () => {
    void loadThreads();
    if (selected) void loadThread(selected);
  };
  element("staffThreads").onclick = (event) => {
    const target = event.target.closest("[data-thread]");
    if (!target) return;
    if (element("staffFiles").files.length)
      return error(
        new Error("Перед переключением отправьте или уберите вложения"),
      );
    void loadThread(target.dataset.thread);
  };
  element("staffMessages").onclick = async (event) => {
    const target = event.target.closest("[data-file]");
    if (!target) return;
    const file = messages
      .flatMap((m) => m.files)
      .find((f) => f.id === target.dataset.file);
    try {
      const blob = await api.request(
        prefix + "/files/" + encodeURIComponent(file.id),
        { blob: true },
      );
      const url = URL.createObjectURL(blob),
        link = document.createElement("a");
      link.href = url;
      link.download = file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (err) {
      error(err);
    }
  };
  element("staffReply").oninput = () => {
    key = "";
  };
  element("staffReply").onsubmit = async (event) => {
    event.preventDefault();
    if (busy || !selected) return;
    const text = element("staffText").value.trim(),
      files = [...element("staffFiles").files];
    if (!text && !files.length) return;
    if (files.length > 5 || files.some((f) => f.size > 20 * 1024 * 1024))
      return error(new Error("До 5 файлов по 20 МБ"));
    key ||= crypto.randomUUID();
    const body = new FormData();
    body.append("key", key);
    body.append("text", text);
    files.forEach((file) => body.append("files", file, file.name));
    busy = true;
    element("staffSend").disabled = true;
    try {
      await api.request(
        prefix + "/staff/threads/" + encodeURIComponent(selected),
        { method: "POST", body },
      );
      element("staffText").value = "";
      element("staffFiles").value = "";
      drafts.delete(selected);
      key = "";
      busy = false;
      await loadThread(selected);
      await loadThreads();
    } catch (err) {
      error(err);
    } finally {
      busy = false;
      element("staffSend").disabled = false;
    }
  };
  void loadThreads();
  setInterval(() => {
    if (!document.hidden) {
      void loadThreads();
      if (selected && !busy) void loadThread(selected);
    }
  }, 15000);
})();
