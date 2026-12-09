(() => {
  "use strict";

  const state = {
    selected: "",
    messages: [],
    key: "",
    busy: false,
    drafts: new Map(),
    pendingThread: "",
    replyTo: "",
  };

  window.AdminChat = {
    clearKey() {
      state.key = "";
    },
    setPendingThread(id) {
      state.pendingThread = String(id || "");
    },
    async page(api, esc, btn, ico, mname, empty) {
      const data = await api.request("/chat/threads");
      const threads = data.threads || [];
      if (state.pendingThread && threads.some((t) => t.id === state.pendingThread)) {
        state.selected = state.pendingThread;
        state.pendingThread = "";
      }
      const list =
        threads
          .map(
            (t) =>
              `<button type="button" class="ad-item ad-open ${state.selected === t.id ? "ad-active" : ""}" data-ad="chatPick" data-av="${esc(t.id)}" style="width:100%"><span class="ad-item-main"><b>${esc(mname(t.id))}</b><small>${t.count} сообщ. · ${t.unread ? t.unread + " новых" : "прочитано"}</small></span></button>`,
          )
          .join("") || empty("Нет переписок", "Менеджеры пишут в служебный чат");
      const paneEmpty = state.selected
        ? ""
        : `${empty("Выберите менеджера", "Слева список активных диалогов")}`;
      return `<div class="ad-rule">Переписка с менеджерами. Вложения до 5 файлов по 20 МБ.</div>
<div class="ad-chat ${state.selected ? "ad-thread-open" : ""}">
  <aside class="ad-chat-list ad-panel"><label class="ad-chat-search"><span>Поиск менеджера</span><input id="adThreadSearch" type="search" placeholder="Имя или номер"></label><div id="adChatThreads">${list}</div></aside>
  <section class="ad-thread">
    <div id="adChatPane" class="ad-thread-scroll">${paneEmpty}</div>
    <form class="ad-composer" id="adChatForm" hidden>
      <label class="ad-muted">Заказ (необязательно)<input id="adChatOrder" placeholder="A-0001"></label>
      <div id="adChatReply" hidden></div>
      <textarea id="adChatText" rows="3" placeholder="Сообщение…"></textarea>
      <div class="ad-row">
        <input id="adChatFiles" type="file" multiple>
        ${btn("chatSend", "Отправить", "chat", "", "primary")}
      </div>
      <small id="adChatStatus" class="ad-muted"></small>
    </form>
  </section>
</div>`;
    },
    async refreshPane(api, esc, ico, mname) {
      const pane = document.getElementById("adChatPane");
      const form = document.getElementById("adChatForm");
      if (!pane || !state.selected) return;
      const data = await api.request(
        "/chat/threads/" + encodeURIComponent(state.selected),
      );
      state.messages = data.messages || [];
      pane.innerHTML = `<div class="ad-thread-head"><button type="button" class="ad-btn secondary ad-mobile-back" data-ad="chatBack">Назад</button><b>${esc(mname(state.selected))}</b><small>Менеджер ${esc(state.selected)}</small></div>
<div class="ad-thread-scroll" id="adChatMessages" style="padding:0">${state.messages
        .map(
          (m) =>
            `<div class="ad-bubble ${m.mine ? "mine" : ""}"><small>${esc(m.who)}</small>${m.reply_to ? `<blockquote>${esc(state.messages.find(x => x.id === m.reply_to)?.text || "Сообщение")}</blockquote>` : ""}${esc(m.text)}${m.order ? `<p>Заявка ${esc(m.order)}</p>` : ""}${(m.files || [])
              .map(
                (f) =>
                  `<button type="button" class="ad-btn secondary" data-ad="chatFile" data-av="${esc(f.id)}">${esc(f.name)}</button>`,
              )
              .join("")}<time>${esc(new Date(m.time).toLocaleString("ru-RU"))}</time><button type="button" class="ad-btn secondary" data-ad="chatReply" data-av="${esc(m.id)}">Ответить</button></div>`,
        )
        .join("")}</div>`;
      if (form) form.hidden = false;
      const draft = state.drafts.get(state.selected);
      const text = document.getElementById("adChatText");
      const order = document.getElementById("adChatOrder");
      if (text && draft && !text.value) text.value = draft.text || "";
      if (order && draft?.order) order.value = draft.order;
      for (const field of [text, order, document.getElementById("adChatFiles")]) {
        if (field && !field.dataset.keyResetBound) {
          field.addEventListener("input", () => { state.key = ""; });
          field.addEventListener("change", () => { state.key = ""; });
          field.dataset.keyResetBound = "1";
        }
      }
      const box = document.getElementById("adChatMessages");
      if (box) box.scrollTop = box.scrollHeight;
    },
    async pick(api, esc, ico, mname, id) {
      if (state.busy) return;
      if (state.selected && state.selected !== id) {
        const textEl = document.getElementById("adChatText");
        const orderEl = document.getElementById("adChatOrder");
        state.drafts.set(state.selected, {
          text: textEl?.value || "",
          order: orderEl?.value || "",
        });
        const files = document.getElementById("adChatFiles");
        if (files?.files?.length) {
          const status = document.getElementById("adChatStatus");
          if (status) status.textContent = "Уберите вложения перед сменой диалога";
          return;
        }
      }
      state.selected = id;
      state.replyTo = "";
      const reply = document.getElementById("adChatReply");
      if (reply) reply.hidden = true;
      document.querySelector(".ad-chat")?.classList.add("ad-thread-open");
      state.key = "";
      const text = document.getElementById("adChatText");
      const order = document.getElementById("adChatOrder");
      const draft = state.drafts.get(id);
      if (text) text.value = draft?.text || "";
      if (order) order.value = draft?.order || "";
      await AdminChat.refreshPane(api, esc, ico, mname);
      const threads = document.getElementById("adChatThreads");
      if (threads) {
        threads.querySelectorAll("[data-ad=chatPick]").forEach((b) => {
          b.classList.toggle("ad-active", b.dataset.av === id);
        });
      }
    },
    reply(id) {
      const message = state.messages.find(item => item.id === id);
      if (!message) return;
      state.replyTo = id;
      state.key = "";
      const reply = document.getElementById("adChatReply");
      reply.replaceChildren(document.createTextNode("Ответ: " + (message.text || "Вложение")));
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.textContent = "Отменить";
      cancel.onclick = () => { state.replyTo = ""; state.key = ""; reply.hidden = true; };
      reply.append(cancel);
      reply.hidden = false;
      document.getElementById("adChatText")?.focus();
    },
    async send(api) {
      if (state.busy || !state.selected) return;
      const textEl = document.getElementById("adChatText");
      const orderEl = document.getElementById("adChatOrder");
      const filesEl = document.getElementById("adChatFiles");
      const status = document.getElementById("adChatStatus");
      const text = (textEl?.value || "").trim();
      const order = (orderEl?.value || "").trim();
      const files = filesEl ? [...filesEl.files] : [];
      if (!text && !order && !files.length) return;
      if (files.length > 5 || files.some((f) => f.size > 20 * 1024 * 1024)) {
        if (status) status.textContent = "До 5 файлов по 20 МБ";
        return;
      }
      state.key ||= crypto.randomUUID();
      const body = new FormData();
      body.append("key", state.key);
      body.append("text", text);
      body.append("reply_to", state.replyTo);
      if (order) body.append("order", order);
      files.forEach((f) => body.append("files", f, f.name));
      state.busy = true;
      try {
        await api.request("/chat/threads/" + encodeURIComponent(state.selected), {
          method: "POST",
          body,
        });
        if (textEl) textEl.value = "";
        if (filesEl) filesEl.value = "";
        if (orderEl) orderEl.value = "";
        state.drafts.delete(state.selected);
        state.key = "";
        state.replyTo = "";
        const reply = document.getElementById("adChatReply");
        if (reply) reply.hidden = true;
        if (status) status.textContent = "";
        const ctx = window.__adminChatCtx;
        if (ctx) await AdminChat.refreshPane(ctx.api, ctx.esc, ctx.ico, ctx.mname);
      } catch (err) {
        if (status) status.textContent = err.message || "Ошибка отправки";
      } finally {
        state.busy = false;
      }
    },
    async download(api, fileId) {
      const file = state.messages
        .flatMap((m) => m.files || [])
        .find((f) => f.id === fileId);
      if (!file) return;
      const blob = await api.request("/chat/files/" + encodeURIComponent(fileId), {
        blob: true,
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    },
  };
})();