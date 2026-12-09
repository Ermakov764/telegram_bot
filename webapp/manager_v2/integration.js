/* Server-backed behaviour for the supplied Manager Mini App layout. */
const serverApi = window.ManagerAPI;
const productionMode = document.querySelector('meta[name="webapp-production"]')?.content === "1";
let serverConnected = false;
document.body.classList.add("server-required");
let requestBusy = false;
let pendingSnapshot = null;
let panelSequence = 0;
let panelEpoch = "";
let appliedPanelSequence = 0;
const DRAFT_TTL_MS = 14 * 24 * 60 * 60 * 1000;
const DRAFT_MAX_LEN = 8000;
const previewBlobBudget = { bytes: 0, maxBytes: 80 * 1024 * 1024, entries: [] };
let uxPreviewGeneration = 0;

function registerPreviewBlob(id, blob) {
  const size = blob?.size || 0;
  let entry = previewBlobBudget.entries.find(row => row.id === id);
  if (entry?.url) {
    URL.revokeObjectURL(entry.url);
    previewBlobBudget.bytes = Math.max(0, previewBlobBudget.bytes - entry.size);
    previewBlobBudget.entries = previewBlobBudget.entries.filter(row => row !== entry);
  }
  while (previewBlobBudget.bytes + size > previewBlobBudget.maxBytes && previewBlobBudget.entries.length) {
    const drop = previewBlobBudget.entries.shift();
    previewBlobBudget.bytes = Math.max(0, previewBlobBudget.bytes - drop.size);
    if (drop.url) URL.revokeObjectURL(drop.url);
    const cached = fileRegistry.get(drop.id);
    if (cached?.url === drop.url) {
      cached.url = undefined;
      cached.blob = undefined;
    }
  }
  entry = { id, size, url: null };
  previewBlobBudget.entries.push(entry);
  previewBlobBudget.bytes += size;
  const url = URL.createObjectURL(blob);
  entry.url = url;
  return url;
}
const commandIds = new Map();
const uploadIds = new Map();
const nativeRenderChat = renderChat;
const chatReplies = {};
const chatBatchIds = {};
let loadedDraftManager = null;
let savedDraftAssignments = {};

function saveChatDrafts() {
  try {
    const trimmed = {};
    for (const [key, value] of Object.entries(drafts)) {
      if (typeof value === "string" && value.trim()) trimmed[key] = value.slice(0, DRAFT_MAX_LEN);
    }
    const assignments = Object.fromEntries(rows.map(row => [row.id, row.conversationId || ""]));
    localStorage.setItem(
      `manager-chat-drafts-${managerId}`,
      JSON.stringify({ values: trimmed, assignments, savedAt: Date.now() }),
    );
  } catch { /* The chat remains usable when storage is unavailable. */ }
}

function finishBoot(message = "") {
  document.documentElement.classList.remove("panel-loading");
  if (message) setConnection(message, true);
  else {
    setConnection("");
    document.body.classList.add("server-integrated");
  }
}

function panelPainted() {
  const nav = document.getElementById("nav");
  const list = document.getElementById("list");
  if (nav?.childElementCount > 0 || list?.childElementCount > 0) return true;
  const shell = document.querySelector(".shell");
  return Boolean(shell && shell.innerText.trim().length > 24 && shell.offsetHeight > 120);
}

function revealPanel() {
  serverApi.applyDesktopViewport?.();
  serverApi.syncTelegramTheme?.();
  serverApi.maximizeWebApp?.();
  window.ManagerViewport?.sync?.();
  window.ManagerViewport?.syncBackButton?.();
  if (panelPainted()) finishBoot();
  else finishBoot("Не удалось отрисовать панель. Обновите окно.");
}

function setConnection(message, error = false) {
  const banner = $("connectionBanner");
  banner.textContent = message;
  banner.classList.toggle("error", error);
  banner.hidden = !message;
  $("connectionStatus").textContent = error ? "Нет связи с сервером" : "Сервер подключён";
}

function replaceValues(target, values = {}) {
  for (const key of Object.keys(target)) delete target[key];
  Object.assign(target, values);
}

const rowHydration = new Map();

function mergeRequestDetail(bundle) {
  if (!bundle?.row?.id) return;
  const id = bundle.row.id;
  const idx = rows.findIndex((r) => r.id === id);
  if (idx >= 0) Object.assign(rows[idx], bundle.row, { _lite: false });
  else rows.push({ ...bundle.row, _lite: false });
  Object.assign(logs, bundle.messages || {});
  if (bundle.notes) Object.assign(notesByOrder, bundle.notes);
  if (bundle.unreadByRole) Object.assign(unreadByRole, bundle.unreadByRole);
  if (bundle.quoteDraft) quoteDrafts[id] = bundle.quoteDraft;
  for (const [fid, metadata] of Object.entries(bundle.files || {})) {
    const previous = fileRegistry.get(fid);
    fileRegistry.set(fid, {
      ...metadata,
      type: metadata.mime || "application/octet-stream",
      url: previous?.url,
      file: previous?.file,
      blob: previous?.blob,
    });
  }
}

window.ensureManagerRowHydrated = async function ensureManagerRowHydrated(id) {
  if (!id || !serverConnected) return rows.find((r) => r.id === id);
  const row = rows.find((r) => r.id === id);
  if (row && !row._lite) return row;
  if (rowHydration.has(id)) return rowHydration.get(id);
  const job = serverApi
    .requestDetail(id)
    .then((bundle) => {
      mergeRequestDetail(bundle);
      return rows.find((r) => r.id === id);
    })
    .finally(() => rowHydration.delete(id));
  rowHydration.set(id, job);
  return job;
};

document.addEventListener(
  "click",
  (e) => {
    const rowBtn = e.target.closest("[data-row],[data-next-row],[data-quick-row],[data-open-chat]");
    if (!rowBtn || !serverConnected) return;
    const id =
      rowBtn.dataset.row ||
      rowBtn.dataset.nextRow ||
      rowBtn.dataset.quickRow ||
      rowBtn.closest("tr,[data-row]")?.dataset?.row ||
      (rowBtn.dataset.openChat && selected ? selected : null);
    if (id) void ensureManagerRowHydrated(id);
  },
  true,
);

function applyServerSnapshot(snapshot, { renderPage = true } = {}) {
  if (!Array.isArray(snapshot.rows) || !snapshot.manager?.id) throw new Error("Некорректный ответ сервера");
  const incomingSeq = Number(snapshot.sequence) || 0;
  if (incomingSeq > 0 && appliedPanelSequence > 0 && incomingSeq < appliedPanelSequence) {
    return;
  }
  managerId = snapshot.manager.id;
  if (loadedDraftManager !== managerId) {
    for (const key of Object.keys(drafts)) delete drafts[key];
    try {
      const saved = JSON.parse(localStorage.getItem(`manager-chat-drafts-${managerId}`) || "{}");
      if (!saved.savedAt || Date.now() - saved.savedAt <= DRAFT_TTL_MS) Object.assign(drafts, saved.values || {});
      savedDraftAssignments = saved.assignments || {};
    }
    catch { /* An invalid or unavailable local cache is ignored. */ }
    loadedDraftManager = managerId;
  }
  replaceValues(managers, Object.fromEntries([snapshot.manager, ...(snapshot.managers || [])].map(item => [item.id, item.name])));
  const existing = new Map(rows.map(row => [row.id, row]));
  const previouslyOwned = rows.filter(row => row.owner).map(row => row.id);
  rows = snapshot.rows.map(row => {
    const previous = existing.get(row.id);
    if (previous && previous.conversationId !== row.conversationId) {
      const key = chatKey(previous, "executor");
      delete drafts[key];
      delete attachments[key];
      delete chatReplies[key];
      delete chatBatchIds[key];
      saveChatDrafts();
    }
    return Object.assign(previous || {}, row);
  });
  for (const row of rows) {
    if (Object.hasOwn(savedDraftAssignments, row.id) && savedDraftAssignments[row.id] !== (row.conversationId || "")) {
      delete drafts[chatKey(row, "executor")];
    }
  }
  savedDraftAssignments = Object.fromEntries(rows.map(row => [row.id, row.conversationId || ""]));
  const priorChatKey = selected && tab === "chat" ? chatKey(rows.find(row => row.id === selected) || {id: selected}, chatRole) : "";
  const priorThread = $("thread");
  const keepScroll = priorThread && tab === "chat" ? priorThread.scrollHeight - priorThread.scrollTop - priorThread.clientHeight < 90 : false;
  const liteSnapshot = !!snapshot.lite;
  if (liteSnapshot) {
    Object.assign(unreadByRole, snapshot.unreadByRole || {});
    Object.assign(quoteDrafts, snapshot.quoteDrafts || {});
    Object.assign(logs, snapshot.messages || {});
    Object.assign(notesByOrder, snapshot.notes || {});
    for (const [id, metadata] of Object.entries(snapshot.files || {})) {
      const previous = fileRegistry.get(id);
      fileRegistry.set(id, {
        ...metadata,
        type: metadata.mime || "application/octet-stream",
        url: previous?.url,
        file: previous?.file,
        blob: previous?.blob,
      });
    }
  } else {
    replaceValues(logs, snapshot.messages);
    replaceValues(notesByOrder, snapshot.notes);
    replaceValues(unreadByRole, snapshot.unreadByRole);
    replaceValues(quoteDrafts, snapshot.quoteDrafts);
  }
  panelSequence = snapshot.sequence || panelSequence;
  panelEpoch = snapshot.epoch || panelEpoch;
  appliedPanelSequence = panelSequence;
  reqMacros = snapshot.requisiteMacros || [];
  const accessibleIds = new Set(rows.filter(row => row.owner).map(row => row.id));
  for (const id of previouslyOwned) {
    if (accessibleIds.has(id)) continue;
    const previous = existing.get(id);
    for (const role of ["customer", "executor"]) {
      const key = chatKey(previous, role);
      for (const fileId of attachments[key] || []) {
        const file = fileRegistry.get(fileId);
        if (file?.url) URL.revokeObjectURL(file.url);
        fileRegistry.delete(fileId);
      }
      delete drafts[key];
      delete attachments[key];
      delete chatReplies[key];
      delete chatBatchIds[key];
    }
  }
  saveChatDrafts();
  if (!liteSnapshot) {
    for (const [id, entry] of fileRegistry) {
      if (!snapshot.files?.[id] && !id.startsWith("file-")) {
        if (entry.url) URL.revokeObjectURL(entry.url);
        fileRegistry.delete(id);
      }
    }
    for (const [id, metadata] of Object.entries(snapshot.files || {})) {
      const previous = fileRegistry.get(id);
      fileRegistry.set(id, {
        ...metadata,
        type: metadata.mime || "application/octet-stream",
        url: previous?.url,
        file: previous?.file,
        blob: previous?.blob,
      });
    }
  }
  window.managerCapacity = snapshot.capacity || {ready:0, paused:0};
  document.querySelector(".manager-static228").textContent = `Менеджер · ${snapshot.manager.name}`;
  if (selected && !rows.some(row => row.id === selected)) {
    selected = null;
    tab = "overview";
    mobileDetail = false;
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  }
  if (tab === "chat" && selected && rows.some(row => row.id === selected)) {
    renderChat(rows.find(row => row.id === selected));
    if (keepScroll && priorChatKey === chatKey(rows.find(row => row.id === selected), chatRole)) {
      const thread = $("thread");
      if (thread) thread.scrollTop = thread.scrollHeight;
    }
  } else if (renderPage) {
    try { render(); } catch (error) {
      console.error(error);
      finishBoot("Ошибка интерфейса. Обновите окно или откройте панель с телефона.");
      throw error;
    }
  }
  if (serverConnected) revealPanel();
  if (serverConnected && selected) {
    const current = rows.find((r) => r.id === selected);
    if (current?._lite) void ensureManagerRowHydrated(selected).then(() => renderPage && render());
  }
}

const originalCapacity = renderCapacity;
renderCapacity = function () {
  originalCapacity();
  const capacity = window.managerCapacity || {ready:0, paused:0};
  $("capacityWidget").querySelector("[data-ready]").textContent = capacity.ready;
  $("capacityWidget").querySelector("[data-notready]").textContent = capacity.paused;
};
renderCapacityDialog = function () {
  const capacity = window.managerCapacity || {ready:0, paused:0};
  $("capacityBody").innerHTML = `<p>Готовы принимать предложения <b>${capacity.ready}</b></p><p>Приостановили приём <b>${capacity.paused}</b></p>`;
};

async function waitForTelegramInitData(maxMs = 4000) {
  const deadline = Date.now() + maxMs;
  while (Date.now() < deadline) {
    if (serverApi.initData?.()) return true;
    await new Promise(resolve => setTimeout(resolve, 80));
  }
  return Boolean(serverApi.initData?.());
}

function mergeLiveChatUpdates(snapshot) {
  if (!selected) return false;
  const incoming = snapshot.rows.find(row => row.id === selected);
  if (!incoming) return false;
  const idx = rows.findIndex(row => row.id === selected);
  if (idx < 0) return false;
  rows[idx] = Object.assign(rows[idx], incoming);
  if (snapshot.unreadByRole?.[selected]) unreadByRole[selected] = snapshot.unreadByRole[selected];
  if (snapshot.messages) {
    for (const [key, records] of Object.entries(snapshot.messages)) {
      if (key.startsWith(`${selected}|`)) logs[key] = records;
    }
  }
  renderChat(rows[idx]);
  panelSequence = snapshot.sequence ?? panelSequence;
  panelEpoch = snapshot.epoch || panelEpoch;
  appliedPanelSequence = panelSequence;
  return true;
}

async function connectManagerFrontend({ background = false } = {}) {
  if (requestBusy) return;
  try {
    if (!serverApi.initData?.()) await waitForTelegramInitData();
    if (!serverApi.initData?.() && !document.querySelector('meta[name="dev-manager-id"]')?.content) {
      throw Object.assign(new Error("Telegram не передал данные входа. Закройте окно и нажмите «📱 Открыть панель» под сообщением бота (не ссылку в браузере и не закладку)."), { status: 401 });
    }
    const snapshot = await serverApi.bootstrap(true);
    serverConnected = true;
    document.body.classList.remove("server-offline");
    setConnection("");
    if (background && tab === "chat" && selected && snapshot.rows.some(row => row.id === selected)) {
      mergeLiveChatUpdates(snapshot);
    } else if (background && (document.querySelector("dialog[open]") || isBoard())) {
      const changed = JSON.stringify(snapshot.rows.map(row => [row.id, row.version, row.unread])) !== JSON.stringify(rows.map(row => [row.id, row.version, row.unread]));
      if (changed) {
        if (!pendingSnapshot || (snapshot.sequence || 0) >= (pendingSnapshot.sequence || 0)) pendingSnapshot = snapshot;
        $("liveBoard").hidden = false;
        $("liveBoardText").textContent = "Есть обновления";
      }
      if (selected && !snapshot.rows.some(row => row.id === selected)) applyServerSnapshot(snapshot);
    } else applyServerSnapshot(snapshot);
    void window.ManagerTemplates?.loadAllMessageTemplates?.();
  } catch (error) {
    serverConnected = false;
    document.body.classList.add("server-offline");
    const text = productionMode ? "Откройте панель из бота (📱 Панель). Прямой вход по ссылке без Telegram недоступен." : error.message;
    setConnection(text, true);
    finishBoot(text);
    if ([401,403].includes(error.status)) {
      rows = [];
      try { render(); } catch { /* ignore */ }
    }
  }
}

async function runServerCommand(row, command, payload = {}, after) {
  if (!serverConnected || requestBusy || !row) return false;
  const identity = JSON.stringify([row.id, command, payload]);
  const requestId = commandIds.get(identity) || crypto.randomUUID();
  commandIds.set(identity, requestId);
  requestBusy = true;
  document.body.classList.add("server-busy");
  try {
    const snapshot = await serverApi.command(row.id, command, payload, row.version, requestId);
    commandIds.delete(identity);
    if (after) after(snapshot);
    applyServerSnapshot(snapshot, {renderPage:!document.querySelector("dialog[open]")});
    refreshOpenDialogs();
    return true;
  } catch (error) {
    toast(error.message);
    if ([403,409,502].includes(error.status)) {
      // Keep the operation key until the user sees the server state.
      const snapshot = await serverApi.bootstrap(true).catch(() => null);
      if (snapshot) applyServerSnapshot(snapshot, {renderPage:!document.querySelector("dialog[open]")});
      if (snapshot && error.status === 502) refreshOpenDialogs();
    }
    return false;
  } finally {
    requestBusy = false;
    document.body.classList.remove("server-busy");
  }
}

function refreshOpenDialogs() {
  if (materialDialog.open) matRender();
  if (pkgDialog.open) drawPackage223();
  if (resultDialog.open) drawResults224();
}

async function uploadManagerFiles(row, files, category, comment = "") {
  if (requestBusy || !files.length) return [];
  const identity = JSON.stringify([row.id, category, comment, ...files.map(file => [file.name, file.size, file.lastModified])]);
  const requestId = uploadIds.get(identity) || crypto.randomUUID();
  uploadIds.set(identity, requestId);
  requestBusy = true;
  document.body.classList.add("server-busy");
  try {
    const snapshot = await serverApi.upload(row.id, files, category, row.version, requestId, comment);
    uploadIds.delete(identity);
    applyServerSnapshot(snapshot, {renderPage:false});
    return snapshot.uploadedIds || [];
  } catch (error) {
    toast(error.message);
    return [];
  } finally {
    requestBusy = false;
    document.body.classList.remove("server-busy");
  }
}

reserveQuote = row => row.displayId || row.id.slice(0, 8);
const saveLocalQuoteDraft = saveQuoteDraft;
let quoteSaveTimer;
saveQuoteDraft = function (announce = false) {
  saveLocalQuoteDraft(false);
  if (!quoteRow || !$("orderTitle")) return;
  clearTimeout(quoteSaveTimer);
  const row = quoteRow;
  const values = quoteValues();
  const state = $("quoteDraftState");
  quoteSaveTimer = setTimeout(async () => {
    if (!$("modal").open) return;
    if (!serverConnected) {
      if (state) state.textContent = "Офлайн · черновик только в этом сеансе";
      return;
    }
    if (requestBusy) {
      quoteSaveTimer = setTimeout(() => saveQuoteDraft(announce), 500);
      return;
    }
    if (state) state.textContent = "Сохранение черновика…";
    try {
      const result = await serverApi.saveQuoteDraft(row.id, values, row.version);
      if (result.version != null) row.version = result.version;
      if (result.quoteDraft) quoteDrafts[row.id] = result.quoteDraft;
      if (state) state.textContent = "Сохранено на сервере";
      if (announce) toast("Черновик сохранён");
    } catch (error) {
      if (error.status === 409) {
        if (state) state.textContent = "Запись изменилась — обновите карточку";
        toast("Карточка изменилась на сервере. Обновите снимок перед сохранением.");
        void connectManagerFrontend({ background: true });
      } else if (state) state.textContent = "Ошибка сохранения черновика";
    }
  }, announce ? 0 : 1200);
};

renderChat = function (row) {
  const role = roleName(row, chatRole) ? chatRole : "customer";
  const wasUnread = unreadRole(row, role);
  nativeRenderChat(row);
  const noteInput = $("noteText");
  if (noteInput) noteInput.oninput = event => { noteDrafts[row.id] = event.target.value; };
  const key = chatKey(row, role);
  $("message")?.addEventListener("input", saveChatDrafts);
  const messages = chatMessages(row, role);
  const thread = $("thread");
  thread?.querySelectorAll(".msg").forEach((element, index) => {
    const message = messages[index];
    if (!message?.msgId) return;
    if (message.replyToMsgId) {
      const original = messages.find(item => item.msgId === message.replyToMsgId);
      const quote = document.createElement("blockquote");
      quote.className = "manager-chat-reply-quote";
      quote.textContent = original?.text || original?.file || "Вложение";
      element.prepend(quote);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "manager-chat-reply-button";
    button.textContent = "Ответить";
    button.onclick = () => {chatReplies[key] = message.msgId; renderChat(row); $("message")?.focus();};
    element.append(button);
  });
  const replyId = chatReplies[key];
  const composer = $("chatForm");
  if (replyId && composer) {
    const original = messages.find(item => item.msgId === replyId);
    const reply = document.createElement("div");
    reply.className = "manager-chat-reply";
    const label = document.createElement("span");
    label.textContent = `Ответ: ${original?.text || original?.file || "Вложение"}`;
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = "×";
    cancel.setAttribute("aria-label", "Отменить ответ");
    cancel.onclick = () => {delete chatReplies[key]; renderChat(row);};
    reply.append(label, cancel);
    composer.before(reply);
  }
  if (serverConnected && wasUnread) void runServerCommand(row, "conversation.read", { role });
};

async function sendIntegratedChat(row) {
  if (!row || requestBusy || !serverConnected) return false;
  const role = chatRole;
  const key = chatKey(row, role);
  const text = ($("message")?.value || "").trim();
  const localIds = attachments[key] || [];
  const files = localIds.map(id => fileRegistry.get(id)?.file).filter(Boolean);
  const replyToMsgId = chatReplies[key] || "";
  if (localIds.length !== files.length) {
    toast("Не удалось прочитать вложения. Выберите их снова.");
    return false;
  }
  if (!text && !files.length) return false;
  if (!files.length) {
    const ok = await runServerCommand(row, "message.send", {role, text, replyToMsgId});
    if (!ok) return false;
    delete drafts[key];
    saveChatDrafts();
    delete chatReplies[key];
    renderChat(row);
    return true;
  }
  requestBusy = true;
  document.body.classList.add("server-busy");
  try {
    if (files.length) {
      const appId = row.applicationId || row.id;
      if (role === "executor") {
        if (!row.orderId) throw new Error("Исполнитель ещё не назначен");
        const identity = JSON.stringify([text, replyToMsgId, ...files.map(file => [file.name, file.size, file.lastModified])]);
        const previousBatch = chatBatchIds[key];
        const batchId = previousBatch?.identity === identity ? previousBatch.id : crypto.randomUUID();
        chatBatchIds[key] = {identity, id:batchId};
        await serverApi.sendExecutorChat(row.orderId, { files, caption: text, replyToMsgId, batchId });
      } else {
        await serverApi.sendCustomerChat(appId, { files, caption: text, replyToMsgId });
      }
      const snapshot = await serverApi.bootstrap(true);
      applyServerSnapshot(snapshot, { renderPage: false });
    }
    delete drafts[key];
    saveChatDrafts();
    delete attachments[key];
    delete chatReplies[key];
    delete chatBatchIds[key];
    if ($("message")) $("message").value = "";
    renderChat(row);
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  } finally {
    requestBusy = false;
    document.body.classList.remove("server-busy");
  }
}

const SERVER_OFFICE_PREVIEW_RE =
  /\.(docx|doc|xlsx|xls|pptx|txt|csv|json|md|markdown|zip|rar|7z)$/i;
const SERVER_MEDIA_PREVIEW_RE = /\.(mp3|wav|ogg|m4a|mp4|webm)$/i;
const PDF_EMBED_MAX_BYTES = 25 * 1024 * 1024;
const MEDIA_EMBED_MAX_BYTES = 80 * 1024 * 1024;

function bindPreviewDownload(id, item) {
  const btn = $("filePreviewDownload");
  if (!btn) return;
  btn.href = "#";
  btn.onclick = async (event) => {
    event.preventDefault();
    try {
      if (!item.file && serverConnected) {
        const blob = await serverApi.file(id);
        item.file = new File([blob], item.name, { type: blob.type });
        item.blob = item.file;
        item.url = registerPreviewBlob(id, item.file);
      }
      if (item.url) {
        const anchor = document.createElement("a");
        anchor.href = item.url;
        anchor.download = item.name;
        anchor.click();
      } else {
        downloadBlob(await serverApi.file(id), item.name);
      }
    } catch (error) {
      toast(error.message);
    }
  };
}

async function ensurePreviewBlob(id, item) {
  if (item.blob && item.url) return item.blob;
  const blob = await serverApi.file(id);
  item.file = new File([blob], item.name, { type: blob.type || "application/octet-stream" });
  item.blob = item.file;
  item.url = registerPreviewBlob(id, item.file);
  item.type = item.file.type;
  return item.blob;
}

function renderPdfVisual(body, blobUrl, name) {
  body.replaceChildren();
  const frame = document.createElement("iframe");
  frame.title = "Просмотр PDF " + name;
  frame.setAttribute("sandbox", "");
  frame.setAttribute("referrerpolicy", "no-referrer");
  frame.src = blobUrl;
  const note = document.createElement("p");
  note.className = "preview-note227";
  note.textContent =
    "Встроенный просмотр зависит от WebView. Если экран пустой — «Текстовая версия» или скачайте оригинал.";
  body.append(frame, note);
}

async function showServerPdfPreview(id, item) {
  const dialog = $("filePreview");
  $("filePreviewTitle").textContent = item.name;
  $("filePreviewMeta").textContent = "Загрузка PDF…";
  $("filePreviewBody").replaceChildren();
  const wait = document.createElement("div");
  wait.className = "load227 preview-wait227";
  wait.setAttribute("role", "status");
  wait.textContent = "Загружаем PDF…";
  $("filePreviewBody").append(wait);
  bindPreviewDownload(id, item);
  dialog.showModal();
  try {
    const blob = await ensurePreviewBlob(id, item);
    const meta = await serverApi.preview(id).catch(() => null);
    const body = $("filePreviewBody");
    body.removeAttribute("aria-busy");
    const parts = [fileSize(item.size)];
    if (meta?.page_count) parts.push(`${meta.page_count} стр.`);
    $("filePreviewMeta").textContent = parts.join(" · ");
    const head = dialog.querySelector(".file-preview-head");
    head.querySelector(".preview-pdf-toggle")?.remove();
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "secondary preview-pdf-toggle";
    const canVisual =
      blob.size <= PDF_EMBED_MAX_BYTES &&
      (await blob.slice(0, 5).text()).startsWith("%PDF");
    const showVisual = () => {
      if (!canVisual) return toast("Визуальный просмотр недоступен для этого файла");
      renderPdfVisual(body, item.url, item.name);
      toggle.textContent = "Текстовая версия";
      toggle.onclick = () => void showText();
    };
    const showText = async () => {
      try {
        renderManagerPreviewBody(meta || (await serverApi.preview(id)), item);
        toggle.textContent = "Визуальный PDF";
        toggle.onclick = showVisual;
      } catch (error) {
        toast(error.message);
      }
    };
    head.append(toggle);
    if (canVisual) {
      toggle.textContent = "Текстовая версия";
      toggle.onclick = () => void showText();
      showVisual();
    } else if (meta) {
      toggle.textContent = "Обновить текст";
      toggle.onclick = () => void showText();
      await showText();
      toast("PDF слишком большой для визуального просмотра — показан текст");
    } else {
      throw new Error("Не удалось открыть PDF");
    }
    window.ManagerViewer?.decorate?.(id);
  } catch (error) {
    dialog.close();
    toast(error.message || "Не удалось открыть PDF");
  }
}

async function showServerMediaPreview(id, item) {
  const dialog = $("filePreview");
  if ((item.size || 0) > MEDIA_EMBED_MAX_BYTES) {
    return toast("Файл слишком большой для встроенного плеера. Скачайте оригинал.");
  }
  $("filePreviewTitle").textContent = item.name;
  $("filePreviewMeta").textContent = "Загрузка медиа…";
  $("filePreviewBody").innerHTML =
    '<div class="load227 preview-wait227" role="status">Подготовка воспроизведения…</div>';
  bindPreviewDownload(id, item);
  dialog.showModal();
  try {
    const meta = await serverApi.preview(id);
    const blob = await ensurePreviewBlob(id, item);
    const body = $("filePreviewBody");
    body.replaceChildren();
    const el = document.createElement(meta.media_type === "video" ? "video" : "audio");
    el.controls = true;
    el.playsInline = true;
    el.className = "preview-media227";
    el.src = item.url;
    el.setAttribute("aria-label", item.name);
    $("filePreviewMeta").textContent = `${fileSize(item.size)} · ${meta.mime || item.type || "медиа"}`;
    body.append(el);
    const note = document.createElement("p");
    note.className = "preview-note227";
    note.textContent =
      "Если плеер не стартует в Telegram — скачайте файл и откройте во внешнем приложении.";
    body.append(note);
    window.ManagerViewer?.decorate?.(id);
  } catch (error) {
    dialog.close();
    toast(error.message);
  }
}

function renderManagerPreviewBody(preview, item) {
  const body = $("filePreviewBody");
  body.replaceChildren();
  if (preview?.kind === "pending") {
    const wait = document.createElement("div");
    wait.className = "load227 preview-wait227";
    wait.setAttribute("role", "status");
    wait.textContent = "Предпросмотр готовится на файловом сервисе…";
    body.append(wait);
    $("filePreviewMeta").textContent = `${fileSize(item.size)} · ${preview.status || "queued"}`;
    return;
  }
  if (preview?.kind === "html" && preview.html) {
    const wrap = document.createElement("div");
    wrap.className = "manager-html-preview";
    wrap.innerHTML = preview.html;
    body.append(wrap);
    $("filePreviewMeta").textContent = fileSize(item.size);
    return;
  }
  if (preview?.kind === "pdf" && preview.url) {
    renderPdfVisual(body, preview.url, item.name);
    return;
  }
  const meta = [];
  if (preview.page_count) meta.push(`${preview.page_count} стр. PDF`);
  if (preview.sheet_name)
    meta.push(
      `Лист: ${preview.sheet_name}` +
        (preview.sheet_count > 1 ? ` (всего ${preview.sheet_count})` : ""),
    );
  if (preview.slide_count) meta.push(`Слайдов: ${preview.slide_count}`);
  if (preview.truncated) meta.push("Показана часть файла");
  if (preview.entry_count != null)
    meta.push(`Файлов в архиве: ${preview.entry_count}`);
  $("filePreviewMeta").textContent = [fileSize(item.size), ...meta].filter(Boolean).join(" · ");

  if (["zip", "rar", "7z"].includes(preview.kind)) {
    const note = document.createElement("p");
    note.className = "preview-note227";
    note.textContent = preview.note || "Только список содержимого.";
    const wrap = document.createElement("div");
    wrap.className = "manager-zip-preview";
    const rows = (preview.entries || [])
      .map(
        (e) =>
          `<tr><td>${esc(e.name)}</td><td>${fileSize(e.size)}</td><td>${fileSize(e.compressed)}</td></tr>`,
      )
      .join("");
    wrap.innerHTML = `<table class="manager-sheet-preview"><thead><tr><th>Имя</th><th>Размер</th><th>Сжато</th></tr></thead><tbody>${rows || '<tr><td colspan="3">Пустой архив</td></tr>'}</tbody></table>`;
    body.append(note, wrap);
    if (preview.truncated) {
      const more = document.createElement("p");
      more.className = "preview-note227";
      more.textContent = "Список обрезан по лимиту безопасности.";
      body.append(more);
    }
    return;
  }
  if (preview.kind === "xlsx" || preview.kind === "xls" || preview.kind === "csv") {
    const table = document.createElement("div");
    table.className = "manager-sheet-preview";
    table.innerHTML = preview.html;
    body.append(table);
    return;
  }
  if (preview.text != null) {
    const text = document.createElement("pre");
    text.textContent = preview.text;
    body.append(text);
    return;
  }
  const fallback = document.createElement("p");
  fallback.textContent = "Предпросмотр недоступен. Скачайте оригинал.";
  body.append(fallback);
}

const originalPreviewFile = previewFile;
previewFile = async function (id) {
  const item = fileRegistry.get(id);
  if (!item) return toast("Файл недоступен");
  const generation = ++uxPreviewGeneration;
  const stale = () => generation !== uxPreviewGeneration;
  if (serverConnected && /\.pdf$/i.test(item.name)) {
    return showServerPdfPreview(id, item);
  }
  if (serverConnected && SERVER_MEDIA_PREVIEW_RE.test(item.name)) {
    return showServerMediaPreview(id, item);
  }
  if (serverConnected && SERVER_OFFICE_PREVIEW_RE.test(item.name)) {
    const dialog = $("filePreview");
    $("filePreviewTitle").textContent = item.name;
    $("filePreviewMeta").textContent = "Загрузка предпросмотра…";
    $("filePreviewBody").replaceChildren();
    const wait = document.createElement("div");
    wait.className = "load227 preview-wait227";
    wait.setAttribute("role", "status");
    wait.textContent = "Читаем файл на сервере…";
    $("filePreviewBody").append(wait);
    bindPreviewDownload(id, item);
    dialog.showModal();
    try {
      const preview = await serverApi.preview(id);
      if (stale()) return;
      renderManagerPreviewBody(preview, item);
      window.ManagerViewer?.decorate?.(id);
      return;
    } catch (error) {
      dialog.close();
      return toast(error.message);
    }
  }
  if (!item.file) {
    try {
      const blob = await serverApi.file(id);
      item.file = new File([blob], item.name, { type: blob.type });
      item.blob = item.file;
      item.url = registerPreviewBlob(id, item.file);
      item.type = blob.type;
    } catch (error) {
      return toast(error.message);
    }
  }
  bindPreviewDownload(id, item);
  await originalPreviewFile(id);
};

function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
zip224 = async function (ids, name) {
  const row = resultDialog.open ? resRow : materialDialog.open ? matRow : pkgDialog.open ? pkgRow : get();
  try { downloadBlob(await serverApi.archive(row.id, ids), name || "materials.zip"); }
  catch (error) {toast(error.message);}
};

function stopLocal(event) {
  event.preventDefault();
  event.stopImmediatePropagation();
}

const SERVER_FORMS = new Set(["noteForm", "teamForm", "chatForm", "form", "stageChangeForm", "stagePayoutForm", "managerActionForm"]);

window.addEventListener("submit", async event => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || !SERVER_FORMS.has(form.id)) return;
  if (!serverConnected) {
    if (document.body.classList.contains("server-required")) {
      stopLocal(event);
      toast(productionMode ? "Нужен вход через Telegram Mini App." : "Нет связи с сервером. Нажмите «Обновить» или откройте панель из бота.");
    }
    return;
  }
  stopLocal(event);
  const row = get();
  if (form.id === "noteForm") {
    await runServerCommand(row, "note.create", {text:$("noteText").value.trim()}, () => {delete noteDrafts[row.id];});
  } else if (form.id === "teamForm") {
    await runServerCommand(teamTransfer.r, "request.transfer", {managerId:$("teamTo").value, reason:$("teamReason").value.trim()}, () => $("teamDialog").close());
  } else if (form.id === "chatForm") {
    await sendIntegratedChat(get());
  } else if (form.id === "form") {
    clearTimeout(quoteSaveTimer);
    if (action === "new") await runServerCommand(row, "request.claim", {}, () => $("modal").close());
    else if (action === "quote" && validateQuote()) {
      const files = [...$("orderFiles").files];
      if (files.length) {
        const ids = await uploadManagerFiles(row, files, "material");
        if (!ids.length) return;
        for (const fileId of ids) {
          if (!await runServerCommand(row, "material.update", {fileId, values:{status:"accepted", selected:true}})) return;
        }
      }
      await runServerCommand(row, quoteEdit ? "order.update_terms" : "order.create", {values:quoteValues()}, () => $("modal").close());
    }
    else if (action === "verify" && refreshVerify()) await runServerCommand(row, $("decision").value === "reject" ? "payment.reject" : "payment.verify", {receiptVersion:row.receiptVersion, reason:$("reason")?.value.trim(), actualAmount:$("actualAmount")?.value, bankConfirmed:!!$("verifyBank")?.checked}, () => $("modal").close());
    else if (action === "agree") await runServerCommand(row, "assignment.reject", {reason:$("reason").value.trim()}, () => $("modal").close());
    else await handleManagerSubmit(event);
  } else await handleManagerSubmit(event);
}, true);

window.addEventListener("click", async event => {
  const button = event.target.closest("button,a");
  if (!button) return;
  if (button.hasAttribute("data-mark-unread")) {
    stopLocal(event);
    await runServerCommand(get(), "conversation.mark_unread", {role:chatRole}, () => {tab="overview";mobileDetail=false;});
  } else if (button.matches("[data-mat-upload]")) {
    stopLocal(event);
    await uploadManagerFiles(matRow, [...$("matUpload").files], "material", $("matUploadNote").value.trim());
    matRender();
  } else if (button.dataset.matStatus) {
    stopLocal(event);
    await runServerCommand(matRow, "material.update", {fileId:button.dataset.mid, values:{status:button.dataset.matStatus, selected:button.dataset.matStatus === "accepted"}});
  } else if (button.hasAttribute("data-mat-download-all")) {
    stopLocal(event);
    const ids = matState(matRow).items.filter(item => item.selected).map(item => item.id);
    if (ids.length) await zip224(ids, `materials-${matRow.displayId}.zip`);
  } else if (button.id === "applyLive" && pendingSnapshot) {
    stopLocal(event);
    if ((pendingSnapshot.sequence || 0) >= appliedPanelSequence) applyServerSnapshot(pendingSnapshot);
    pendingSnapshot = null;
    $("liveBoard").hidden = true;
  }
}, true);

window.addEventListener("change", async event => {
  const element = event.target;
  if (element.dataset.matSelect) {
    stopLocal(event);
    await runServerCommand(matRow, "material.update", {fileId:element.dataset.matSelect, values:{selected:element.checked}});
  } else if (element.dataset.matField) {
    stopLocal(event);
    await runServerCommand(matRow, "material.update", {fileId:element.dataset.mid, values:{[element.dataset.matField]:element.value}});
  }
}, true);

$("reloadSnapshot").onclick = () => connectManagerFrontend();
render();
void connectManagerFrontend();
let pollFailures = 0;
let pollTimer = null;

async function pollPanelFeed() {
  if (document.hidden) {
    schedulePoll(5000);
    return;
  }
  try {
    if (!serverConnected) {
      await connectManagerFrontend({ background: true });
      pollFailures = 0;
      schedulePoll(5000);
      return;
    }
    const feed = await serverApi.events(appliedPanelSequence, panelEpoch);
    if (feed.epoch && feed.epoch !== panelEpoch) {
      await connectManagerFrontend({ background: true });
      pollFailures = 0;
      schedulePoll(5000);
      return;
    }
    if (feed.refresh) await connectManagerFrontend({ background: true });
    pollFailures = 0;
    schedulePoll(5000);
  } catch {
    pollFailures += 1;
    serverConnected = false;
    setConnection("Связь прервана. Повторное подключение…", true);
    const wait = Math.min(60000, 5000 * 2 ** Math.min(pollFailures, 4));
    schedulePoll(wait);
  }
}

function schedulePoll(ms) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => void pollPanelFeed(), ms);
}

schedulePoll(5000);
setInterval(() => { if (!document.hidden) refreshDeadlines(); }, 60000);

const cancelQuoteDialog = $("cancel").onclick;
$("cancel").onclick = async function (event) {
  if (action === "quote" && quoteRow && $("orderTitle")) {
    clearTimeout(quoteSaveTimer);
    if (requestBusy) return toast("Дождитесь сохранения изменений");
    const saved = await runServerCommand(quoteRow, "quote.save_draft", {values:quoteValues()});
    if (!saved) return;
  }
  cancelQuoteDialog.call(this, event);
};
