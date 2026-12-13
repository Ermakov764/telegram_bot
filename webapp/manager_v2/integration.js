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
const chatCursors = new Map();
const chatSyncJobs = new Map();
const chatNewCounts = new Map();

function chatThreadAtEnd(thread) {
  if (!thread) return true;
  return thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
}

function chatJumpKey(row, role) {
  return chatKey(row, role);
}

function updateChatNewJump(row, role) {
  const key = chatJumpKey(row, role);
  const count = chatNewCounts.get(key) || 0;
  const thread = $("thread");
  let jump = $("chatNewJump");
  if (!count || !thread) {
    jump?.remove();
    return;
  }
  if (!jump) {
    document.querySelector(".chat-compose")?.insertAdjacentHTML(
      "afterbegin",
      `<button id="chatNewJump" type="button" class="secondary live-jump">↓ Новые сообщения · ${count}</button>`,
    );
    jump = $("chatNewJump");
    if (!jump) return;
    jump.onclick = () => {
      thread.scrollTop = thread.scrollHeight;
      chatNewCounts.delete(key);
      jump.remove();
      if (scrollByChat) scrollByChat[key] = thread.scrollTop;
      if (serverConnected && unreadRole(row, role)) void runServerCommand(row, "conversation.read", { role });
    };
  } else {
    jump.textContent = `↓ Новые сообщения · ${count}`;
  }
}

function finishChatRender(row, role, { atEnd, scrollTop }) {
  const thread = $("thread");
  if (!thread) return;
  const key = chatJumpKey(row, role);
  if (atEnd) {
    thread.scrollTop = thread.scrollHeight;
    chatNewCounts.delete(key);
    $("chatNewJump")?.remove();
    if (scrollByChat) scrollByChat[key] = thread.scrollTop;
  } else if (typeof scrollTop === "number") {
    thread.scrollTop = scrollTop;
    if (scrollByChat) scrollByChat[key] = scrollTop;
    updateChatNewJump(row, role);
  }
}
let commandApplyGeneration = 0;
let chatRenderContext = null;
function invalidatePendingSnapshots() {
  // Navigation must not invalidate unrelated HTTP requests. A stale list/board
  // response is discarded by its own request token in navigation.js, while
  // connection polls, chat syncs and commands must be allowed to finish.
  chatSyncJobs.clear();
}
function chatOverlayActive() {
  const dialogs = window.ManagerDialogs;
  return Boolean(
    dialogs?.ux29Sheet?.open ||
    dialogs?.ux29Edit?.open ||
    document.getElementById("ux29ToolsDialog")?.open,
  );
}
function chatMessageHtml(message, who) {
  return `<div class="msg ${message.me ? "me" : ""}"><div>${esc((message.text || "").replace(/📎\s*/gu, ""))}</div>${message.fileIds?.length ? fileStack(message.fileIds, false, true) : message.file ? `<div class="file">▤ ${esc(message.file)} · содержимое не загружено</div>` : ""}<div class="msg-meta"><span>${message.me ? esc(message.manager || "Менеджер") : esc(who)}</span><span>${esc(message.time || "")}</span></div></div>`;
}
function appendChatMessages(row, role, fromIndex) {
  const thread = $("thread");
  if (!thread || fromIndex < 0) return 0;
  const msgs = chatMessages(row, role);
  const who = roleName(row, role);
  let added = 0;
  for (let index = fromIndex; index < msgs.length; index += 1) {
    thread.insertAdjacentHTML("beforeend", chatMessageHtml(msgs[index], who));
    added += 1;
  }
  return added;
}
function decorateChatThread(row, role, { fromIndex = 0 } = {}) {
  const key = chatKey(row, role);
  const messages = chatMessages(row, role);
  const thread = $("thread");
  thread?.querySelectorAll(".msg").forEach((element, index) => {
    if (index < fromIndex) return;
    const message = messages[index];
    if (!message?.msgId) return;
    if (element.querySelector(".manager-chat-reply-button")) return;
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
    button.onclick = () => { chatReplies[key] = message.msgId; renderChat(row); $("message")?.focus(); };
    element.append(button);
  });
}
function mergeConversationBundle(bundle, row) {
  if (!bundle || !row?.id) return;
  const role = bundle.role || "customer";
  const key = bundle.key || `${row.id}|${role}`;
  if (bundle.conversationId && row.conversationId && bundle.conversationId !== row.conversationId) {
    delete logs[key];
    chatCursors.delete(key);
  }
  const prior = logs[key] || [];
  const prevLen = prior.length;
  if (bundle.resync) logs[key] = bundle.messages || [];
  else if (bundle.messages?.length) {
    const seen = new Set(prior.map((item) => item.msgId).filter(Boolean));
    const merged = [...prior];
    for (const item of bundle.messages) {
      if (item.msgId && seen.has(item.msgId)) continue;
      if (item.msgId) seen.add(item.msgId);
      merged.push(item);
    }
    logs[key] = merged.slice(-150);
  }
  const added = (logs[key]?.length || 0) - prevLen;
  if (
    added > 0 &&
    selected === row.id &&
    tab === "chat" &&
    (roleName(row, chatRole) ? chatRole : "customer") === bundle.role
  ) {
    const thread = $("thread");
    if (!chatThreadAtEnd(thread)) {
      const jumpKey = chatJumpKey(row, bundle.role);
      chatNewCounts.set(jumpKey, (chatNewCounts.get(jumpKey) || 0) + added);
    }
  }
  if (bundle.cursor) chatCursors.set(key, bundle.cursor);
  else {
    const last = [...(logs[key] || [])].reverse().find((item) => item.msgId);
    if (last?.msgId) chatCursors.set(key, last.msgId);
  }
}
async function syncActiveConversation(row, role, { resync = false } = {}) {
  if (!serverConnected || !row?.id) return null;
  const key = chatKey(row, role);
  const after = resync ? "" : chatCursors.get(key) || "";
  const jobKey = `${row.id}:${role}:${resync ? "full" : after}`;
  if (chatSyncJobs.has(jobKey)) return chatSyncJobs.get(jobKey);
  const job = serverApi
    .conversation(row.id, { role, after: resync ? "" : after })
    .then((bundle) => {
      if (!bundle) return bundle;
      mergeConversationBundle(bundle, row);
      return bundle;
    })
    .finally(() => chatSyncJobs.delete(jobKey));
  chatSyncJobs.set(jobKey, job);
  return job;
}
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

let connectInFlight = null;
let healthProbeInFlight = null;

function setServerOnline() {
  serverConnected = true;
  document.body.classList.remove("server-offline");
  setConnection("");
}

function setServerOffline(message) {
  serverConnected = false;
  document.body.classList.add("server-offline");
  setConnection(message || "Связь прервана. Повторное подключение…", true);
}

async function probeServerReachable(timeoutMs = 5000) {
  if (healthProbeInFlight) return healthProbeInFlight;
  healthProbeInFlight = (async () => {
    try {
      await Promise.race([
        serverApi.request("/api/health"),
        new Promise((_, reject) => setTimeout(() => reject(new Error("health timeout")), timeoutMs)),
      ]);
      return true;
    } catch {
      return false;
    } finally {
      healthProbeInFlight = null;
    }
  })();
  return healthProbeInFlight;
}

async function ensureServerConnection(timeoutMs = 15000) {
  if (serverConnected) return true;
  const job = connectInFlight || connectManagerFrontend({ background: true });
  if (!job) return serverConnected;
  const result = await Promise.race([
    Promise.resolve(job).catch(() => false),
    new Promise((resolve) => setTimeout(() => resolve(false), timeoutMs)),
  ]);
  return Boolean(result && serverConnected);
}

async function waitForRequestIdle(timeoutMs = 8000) {
  const deadline = Date.now() + timeoutMs;
  while (requestBusy && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return !requestBusy;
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
  overlayMaterialSelections(rows.find(row => row.id === id));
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
    const updated = Object.assign(previous || {}, row);
    overlayMaterialSelections(updated);
    return updated;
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
    if (snapshot.messages && Object.keys(snapshot.messages).length) {
      Object.assign(logs, snapshot.messages);
    }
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
  window.managerCloseReasons = snapshot.closeReasons || [];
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

async function waitForTelegramInitData(maxMs = 1200) {
  const deadline = Date.now() + maxMs;
  while (Date.now() < deadline) {
    if (serverApi.initData?.()) return true;
    await new Promise(resolve => setTimeout(resolve, 80));
  }
  return Boolean(serverApi.initData?.());
}

async function mergeLiveChatUpdates(snapshot) {
  if (!selected) return false;
  const incoming = snapshot.rows.find(row => row.id === selected);
  if (!incoming) return false;
  const idx = rows.findIndex(row => row.id === selected);
  if (idx < 0) return false;
  rows[idx] = Object.assign(rows[idx], incoming);
  if (snapshot.unreadByRole?.[selected]) unreadByRole[selected] = snapshot.unreadByRole[selected];
  const row = rows[idx];
  const role = roleName(row, chatRole) ? chatRole : "customer";
  const bundle = await syncActiveConversation(row, role, { resync: false });
  if (bundle?.resync) await syncActiveConversation(row, role, { resync: true });
  renderChat(row);
  panelSequence = snapshot.sequence ?? panelSequence;
  panelEpoch = snapshot.epoch || panelEpoch;
  appliedPanelSequence = panelSequence;
  return true;
}

async function connectManagerFrontend({ background = false } = {}) {
  if (requestBusy) return false;
  if (connectInFlight) return connectInFlight;
  const job = (async () => {
    try {
      const devManagerId = document.querySelector('meta[name="dev-manager-id"]')?.content;
      if (!serverApi.initData?.() && !devManagerId) await waitForTelegramInitData();
      if (!serverApi.initData?.() && !devManagerId) {
        throw Object.assign(new Error("Telegram не передал данные входа. Закройте окно и нажмите «📱 Открыть панель» под сообщением бота (не ссылку в браузере и не закладку)."), { status: 401 });
      }
      const snapshot = await serverApi.bootstrap(true);
      setServerOnline();
      if (background && tab === "chat" && selected && snapshot.rows.some(row => row.id === selected)) {
        await mergeLiveChatUpdates(snapshot);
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
      return true;
    } catch (error) {
      // A superseded response says nothing about network health. Only a real
      // transport/auth error should switch the panel into the offline state.
      if (error?.stale) {
        schedulePoll(1000);
        return serverConnected;
      }
      const text = productionMode ? "Откройте панель из бота (📱 Панель). Прямой вход по ссылке без Telegram недоступен." : error.message;
      setServerOffline(text);
      finishBoot(text);
      if ([401,403].includes(error.status)) {
        rows = [];
        try { render(); } catch { /* ignore */ }
      }
      return false;
    }
  })();
  connectInFlight = job;
  try {
    return await job;
  } finally {
    if (connectInFlight === job) connectInFlight = null;
  }
}

async function runServerCommand(row, command, payload = {}, after) {
  if (!row) return false;
  if (requestBusy && !(await waitForRequestIdle())) return false;
  if (!serverConnected && !(await ensureServerConnection())) return false;
  if (requestBusy) return false;
  const applyGeneration = commandApplyGeneration;
  const identity = JSON.stringify([row.id, command, payload]);
  const requestId = commandIds.get(identity) || crypto.randomUUID();
  commandIds.set(identity, requestId);
  requestBusy = true;
  document.body.classList.add("server-busy");
  try {
    const snapshot = await serverApi.command(row.id, command, payload, row.version, requestId);
    commandIds.delete(identity);
    if (applyGeneration !== commandApplyGeneration) return false;
    if (after) after(snapshot);
    applyServerSnapshot(snapshot, {renderPage:!document.querySelector("dialog[open]")});
    refreshOpenDialogs();
    return true;
  } catch (error) {
    if (error.stale) return false;
    toast(error.message);
    if (error.status === 502) {
      try {
        const status = await serverApi.commandStatus(row.id, requestId);
        if (status.completed) {
          commandIds.delete(identity);
          toast("Операция уже выполнена на сервере");
          const snapshot = await serverApi.bootstrap(true);
          applyServerSnapshot(snapshot, { renderPage: !document.querySelector("dialog[open]") });
          refreshOpenDialogs();
          return true;
        }
      } catch { /* Fall through to bootstrap refresh. */ }
      if (
        typeof window.v230AddReconcile === "function" &&
        ["payout.confirm", "refund.confirm", "payment.resend"].includes(command)
      )
        window.v230AddReconcile(row.id);
    }
    if ([403,409,502].includes(error.status)) {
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
  if (!serverConnected && !(await ensureServerConnection())) return [];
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
let quoteSaveChain = Promise.resolve();
function enqueueQuoteSave(task) {
  quoteSaveChain = quoteSaveChain.then(task).catch(() => {});
  return quoteSaveChain;
}
saveQuoteDraft = function (announce = false) {
  saveLocalQuoteDraft(false);
  if (!quoteRow || !$("orderTitle")) return;
  clearTimeout(quoteSaveTimer);
  const row = quoteRow;
  const values = quoteValues();
  const state = $("quoteDraftState");
  quoteSaveTimer = setTimeout(() => {
    void enqueueQuoteSave(async () => {
      if (!$("modal").open) return;
      if (!serverConnected) {
        if (state) state.textContent = "Офлайн · черновик только в этом сеансе";
        return;
      }
      if (requestBusy) {
        await new Promise((resolve) => setTimeout(resolve, 400));
        if ($("modal").open) saveQuoteDraft(announce);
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
    });
  }, announce ? 0 : 1200);
};

renderChat = function (row) {
  const role = roleName(row, chatRole) ? chatRole : "customer";
  const wasUnread = unreadRole(row, role);
  const threadBefore = $("thread");
  const atEndBefore = chatThreadAtEnd(threadBefore);
  const anchorScroll = atEndBefore ? null : scrollByChat?.[chatJumpKey(row, role)] ?? threadBefore?.scrollTop ?? 0;
  const messageFocused = document.activeElement?.id === "message";
  const caret = messageFocused ? $("message")?.selectionStart : null;
  const key = chatKey(row, role);
  const msgs = chatMessages(row, role);
  const canPatch =
    chatRenderContext?.rowId === row.id &&
    chatRenderContext?.role === role &&
    chatRenderContext?.conversationId === (row.conversationId || "") &&
    (chatOverlayActive() || messageFocused) &&
    msgs.length > (chatRenderContext?.msgCount || 0);
  let patchFrom = 0;
  if (canPatch) {
    patchFrom = chatRenderContext.msgCount;
    appendChatMessages(row, role, patchFrom);
    chatRenderContext.msgCount = msgs.length;
  } else {
    nativeRenderChat(row);
    chatRenderContext = {
      rowId: row.id,
      role,
      conversationId: row.conversationId || "",
      msgCount: msgs.length,
    };
  }
  if (serverConnected && row?._lite) {
    void ensureManagerRowHydrated(row.id).then(() => syncActiveConversation(row, role, { resync: true }).then(() => nativeRenderChat(rows.find((r) => r.id === row.id) || row)));
  } else if (serverConnected) {
    void syncActiveConversation(row, role, { resync: !logs[chatKey(row, role)]?.length }).then((bundle) => {
      if (bundle?.messages?.length || bundle?.resync) nativeRenderChat(rows.find((item) => item.id === row.id) || row);
    });
  }
  if (!canPatch && messageFocused) {
    const input = $("message");
    if (input) {
      input.focus();
      if (typeof caret === "number") input.setSelectionRange(caret, caret);
    }
  }
  const noteInput = $("noteText");
  if (noteInput) noteInput.oninput = event => { noteDrafts[row.id] = event.target.value; };
  $("message")?.addEventListener("input", saveChatDrafts);
  decorateChatThread(row, role, { fromIndex: canPatch ? patchFrom : 0 });
  const messages = chatMessages(row, role);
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
  finishChatRender(row, role, {
    atEnd: atEndBefore && !chatNewCounts.get(chatJumpKey(row, role)),
    scrollTop: anchorScroll,
  });
  if (serverConnected && wasUnread && chatThreadAtEnd($("thread"))) {
    void runServerCommand(row, "conversation.read", { role });
  }
};

async function sendIntegratedChat(row) {
  if (!row) return false;
  if (requestBusy && !(await waitForRequestIdle())) return false;
  if (!serverConnected && !(await ensureServerConnection())) {
    toast("Нет связи с сервером. Проверьте интернет и повторите отправку.");
    return false;
  }
  if (requestBusy && !(await waitForRequestIdle())) return false;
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

/** S05: UFS `build_preview_from_ufs` → kind pdf + `derivative=office_pdf` on download URL. */
const SERVER_OFFICE_PREVIEW_RE =
  /\.(docx|doc|odt|pptx|ppt|odp|xlsx|xls|ods|txt|csv|json|md|markdown|zip|rar|7z|tar|gz)$/i;
const SERVER_IMAGE_PREVIEW_RE = /\.(png|jpe?g|webp|gif|heic|heif)$/i;
const SERVER_MEDIA_PREVIEW_RE = /\.(mp3|wav|ogg|m4a|mp4|webm|mov)$/i;

function tagPreviewScreen(screenId) {
  const dialog = $("filePreview");
  if (dialog) dialog.dataset.screenMap = screenId;
}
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

async function downloadRegistryFile(id) {
  const item = fileRegistry.get(id);
  if (!item) return toast("Файл недоступен");
  try {
    if (item.file) return downloadBlob(item.file, item.name);
    if (item.url) {
      const anchor = document.createElement("a");
      anchor.href = item.url;
      anchor.download = item.name;
      anchor.click();
      return;
    }
    if (serverConnected) return downloadBlob(await serverApi.file(id), item.name);
    toast("Файл недоступен без связи с сервером");
  } catch (error) {
    toast(error.message);
  }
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

function renderPdfPageThumbs(body, thumbs, name) {
  body.replaceChildren();
  const grid = document.createElement("div");
  grid.className = "preview-pdf-thumbs227";
  for (const t of thumbs || []) {
    const fig = document.createElement("figure");
    const img = document.createElement("img");
    img.loading = "lazy";
    img.alt = `${name} стр. ${t.page}`;
    img.src = t.url;
    const cap = document.createElement("figcaption");
    cap.textContent = `стр. ${t.page}`;
    fig.append(img, cap);
    grid.append(fig);
  }
  const note = document.createElement("p");
  note.className = "preview-note227";
  note.textContent = "Миниатюры страниц (UFS). Для полного файла — скачайте оригинал.";
  body.append(grid, note);
}

async function renderPdfJs(body, blob, name, pageCount) {
  if (!window.ManagerPdfViewer?.renderPdfCanvas) {
    throw new Error("PDF.js недоступен");
  }
  const maxPages = pageCount > 100 ? 100 : Math.min(pageCount || 100, 100);
  await window.ManagerPdfViewer.renderPdfCanvas(body, blob, { maxPages, fileName: name });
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
  tagPreviewScreen("S04");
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
    const showPdfJs = async () => {
      try {
        body.setAttribute("aria-busy", "true");
        const b = await ensurePreviewBlob(id, item);
        await renderPdfJs(body, b, item.name, meta?.page_count || 0);
        toggle.textContent = "Текстовая версия";
        toggle.onclick = () => void showText();
      } catch (error) {
        toast(error.message || "PDF.js не удался");
      } finally {
        body.removeAttribute("aria-busy");
      }
    };
    const showText = async () => {
      try {
        renderManagerPreviewBody(meta || (await serverApi.preview(id)), item, id);
        toggle.textContent = "Визуальный PDF";
        toggle.onclick = showVisual;
      } catch (error) {
        toast(error.message);
      }
    };
    head.append(toggle);
    const previewMeta = meta || (await serverApi.preview(id).catch(() => null));
    const thumbs = previewMeta?.page_thumbs;
    const largePdf = (previewMeta?.page_count || 0) > 35 || blob.size > PDF_EMBED_MAX_BYTES;
    if (canVisual && !largePdf) {
      toggle.textContent = "Текстовая версия";
      toggle.onclick = () => void showText();
      showVisual();
    } else if (largePdf || !canVisual) {
      toggle.textContent = "Текстовая версия";
      toggle.onclick = () => void showText();
      await showPdfJs();
    } else if (thumbs?.length) {
      renderPdfPageThumbs(body, thumbs, item.name);
      toggle.textContent = "PDF.js";
      toggle.onclick = () => void showPdfJs();
      if ((previewMeta?.page_count || 0) > 100) {
        toast("Большой PDF — миниатюры или PDF.js");
      }
    } else if (meta) {
      toggle.textContent = "Обновить текст";
      toggle.onclick = () => void showText();
      await showText();
      toast("PDF слишком большой для визуального просмотра — показан текст");
    } else {
      throw new Error("Не удалось открыть PDF");
    }
    window.ManagerViewer?.decorate?.(id);
    window.ManagerUfs?.mountPreviewTools?.(id, item);
  } catch (error) {
    dialog.close();
    toast(error.message || "Не удалось открыть PDF");
  }
}

async function showServerMediaPreview(id, item) {
  tagPreviewScreen("S10");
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
    if (meta?.kind === "media" && meta.url) {
      renderManagerPreviewBody(meta, item, id);
      window.ManagerViewer?.decorate?.(id);
      return;
    }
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
    window.ManagerUfs?.mountPreviewTools?.(id, item);
  } catch (error) {
    dialog.close();
    toast(error.message);
  }
}

function spreadsheetCellsRows(cells) {
  if (!cells?.length) return '<tr><td colspan="8">Пусто</td></tr>';
  let maxCol = 0;
  let minRow = Infinity;
  let maxRow = 0;
  const map = new Map();
  for (const c of cells) {
    map.set(`${c.row}:${c.col}`, c.value);
    maxCol = Math.max(maxCol, c.col);
    minRow = Math.min(minRow, c.row);
    maxRow = Math.max(maxRow, c.row);
  }
  let rows = "";
  for (let r = minRow; r <= maxRow; r += 1) {
    rows += "<tr>";
    for (let col = 0; col <= maxCol; col += 1) {
      rows += `<td>${esc(String(map.get(`${r}:${col}`) ?? ""))}</td>`;
    }
    rows += "</tr>";
  }
  return rows;
}

async function mountSpreadsheetPreview(body, fileId, preview) {
  tagPreviewScreen("S06");
  body.replaceChildren();
  let sheets = preview.sheets || [];
  if (!sheets.length && serverConnected) {
    try {
      const idx = await serverApi.ufsSheets(fileId);
      sheets = idx.items || [];
    } catch {
      /* fallback below */
    }
  }
  if (!sheets.length && preview.html) {
    const table = document.createElement("div");
    table.className = "manager-sheet-preview";
    table.innerHTML = preview.html;
    body.append(table);
    return;
  }
  const state = { sheetId: String(sheets[0]?.sheet_id ?? "0"), nextCursor: null };
  const tabs = document.createElement("div");
  tabs.className = "ufs-sheet-tabs";
  const tableWrap = document.createElement("div");
  tableWrap.className = "manager-sheet-preview ufs-sheet-grid";
  const status = document.createElement("p");
  status.className = "preview-note227";
  const more = document.createElement("button");
  more.type = "button";
  more.className = "secondary";
  more.textContent = "Следующие строки";
  more.hidden = true;

  const paintTabs = () => {
    tabs.replaceChildren();
    for (const s of sheets) {
      const sid = String(s.sheet_id);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = sid === state.sheetId ? "primary" : "secondary";
      btn.textContent = s.name || `Лист ${sid}`;
      btn.onclick = () => {
        state.sheetId = sid;
        void loadCells(false);
      };
      tabs.append(btn);
    }
  };

  async function loadCells(append) {
    const data = await serverApi.ufsSheetCells(fileId, state.sheetId, {
      row: append ? state.nextCursor || 0 : 0,
      rows: 50,
    });
    const chunk = spreadsheetCellsRows(data.cells);
    if (!append) {
      tableWrap.innerHTML = `<table><tbody>${chunk}</tbody></table>`;
    } else {
      tableWrap.querySelector("tbody")?.insertAdjacentHTML("beforeend", chunk);
    }
    state.nextCursor = data.next_cursor ?? null;
    more.hidden = state.nextCursor == null;
    const shown = data.next_cursor != null ? data.next_cursor : data.total_rows;
    status.textContent = `Лист ${state.sheetId} · строки 1–${shown} из ${data.total_rows || "?"}`;
  }

  more.onclick = () => {
    if (state.nextCursor == null) return;
    void loadCells(true);
  };

  paintTabs();
  body.append(tabs, tableWrap, status, more);
  try {
    await loadCells(false);
  } catch (error) {
    status.textContent = error.message;
  }
}

function renderManagerPreviewBody(preview, item, fileId) {
  tagPreviewScreen("S03");
  const body = $("filePreviewBody");
  body.replaceChildren();
  if (preview?.ufs_version_id) item.ufs_version_id = preview.ufs_version_id;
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
    tagPreviewScreen("S04");
    if (preview.page_thumbs?.length && preview.pdf_mode === "thumbs") {
      renderPdfPageThumbs(body, preview.page_thumbs, item.name);
    } else if ((preview.page_count || 0) > 35) {
      void (async () => {
        try {
          const b = await ensurePreviewBlob(fileId, item);
          await renderPdfJs(body, b, item.name, preview.page_count || 0);
        } catch {
          renderPdfVisual(body, preview.url, item.name);
        }
      })();
    } else {
      renderPdfVisual(body, preview.url, item.name);
    }
    return;
  }
  if (preview?.kind === "image" && preview.url) {
    tagPreviewScreen("S07");
    const img = document.createElement("img");
    img.src = preview.url;
    img.alt = item.name;
    img.className = "preview-image227";
    img.loading = "lazy";
    body.append(img);
    if (preview.ocr_text) {
      const det = document.createElement("details");
      det.className = "preview-ocr227";
      const sum = document.createElement("summary");
      sum.textContent = "OCR (справочно, без автоматических решений)";
      const pre = document.createElement("pre");
      pre.textContent = preview.ocr_text;
      det.append(sum, pre);
      if (preview.ocr_blocks?.length) {
        const hint = document.createElement("small");
        hint.textContent = `${preview.ocr_blocks.length} фрагментов с координатами`;
        det.append(hint);
      }
      body.append(det);
    }
    return;
  }
  if (preview?.kind === "media" && preview.url) {
    tagPreviewScreen("S10");
    const el = document.createElement(preview.media_type === "video" ? "video" : "audio");
    el.controls = true;
    el.playsInline = true;
    el.className = "preview-media227";
    el.src = preview.url;
    el.setAttribute("aria-label", item.name);
    body.append(el);
    const note = document.createElement("p");
    note.className = "preview-note227";
    note.textContent = preview.mime
      ? `Поток с UFS · ${preview.mime}`
      : "Поток с UFS. При сбое — скачайте оригинал.";
    body.append(note);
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

  if (["zip", "rar", "7z", "tar"].includes(preview.kind)) {
    tagPreviewScreen("S08");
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
    if ((preview.paged || preview.sheets) && fileId && serverConnected) {
      void mountSpreadsheetPreview(body, fileId, preview);
      window.ManagerUfs?.mountPreviewTools?.(fileId, item);
      return;
    }
    tagPreviewScreen("S06");
    const table = document.createElement("div");
    table.className = "manager-sheet-preview";
    table.innerHTML = preview.html || "<p>Предпросмотр таблицы недоступен.</p>";
    body.append(table);
    window.ManagerUfs?.mountPreviewTools?.(fileId, item);
    return;
  }
  if (preview.text != null) {
    tagPreviewScreen("S09");
    const text = document.createElement("pre");
    text.textContent = preview.text;
    body.append(text);
    return;
  }
  const fallback = document.createElement("p");
  fallback.textContent = "Предпросмотр недоступен. Скачайте оригинал.";
  body.append(fallback);
  window.ManagerUfs?.mountPreviewTools?.(fileId, item);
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
  if (
    serverConnected &&
    (SERVER_OFFICE_PREVIEW_RE.test(item.name) || SERVER_IMAGE_PREVIEW_RE.test(item.name))
  ) {
    const dialog = $("filePreview");
    tagPreviewScreen(SERVER_IMAGE_PREVIEW_RE.test(item.name) ? "S07" : "S05");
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
      renderManagerPreviewBody(preview, item, id);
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
    stopLocal(event);
    if (!(await ensureServerConnection())) {
      toast(
        productionMode
          ? "Нет связи с сервером. Проверьте интернет и откройте панель из бота ещё раз."
          : "Нет связи с сервером. Нажмите «Обновить» или откройте панель из бота.",
      );
      return;
    }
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
    await materialSelectionQueue;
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
  if (button.id === "sendRequisites") {
    stopLocal(event);
    await runServerCommand(get(), "order.send_requisites", {});
  } else if (button.hasAttribute("data-mark-unread")) {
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

// Persist rapid material choices in order while keeping pending choices visible.
const pendingMaterialSelections = new Map();
let materialSelectionQueue = Promise.resolve();

const renderMaterialsBeforeQueue = matRender;
matRender = function () {
  if (matRow) overlayMaterialSelections(matRow);
  renderMaterialsBeforeQueue();
  refreshMatEntry();
  const pending = [...pendingMaterialSelections.values()].filter(item => item.rowId === matRow?.id).length;
  if (pending) {
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    status.textContent = `Сохраняем выбор файлов · ${pending}`;
    materialDialog.querySelector(".mat-footer")?.prepend(status);
  }
};

function overlayMaterialSelections(row) {
  for (const pending of pendingMaterialSelections.values()) {
    if (pending.rowId !== row.id) continue;
    const item = row.materialSpace?.items.find(item => item.id === pending.fileId);
    if (item) Object.assign(item, pending.values);
  }
}

function queueMaterialSelection(row, fileId, checked) {
  const item = matState(row).items.find(item => item.id === fileId);
  if (!item) return Promise.resolve(false);
  const values = {selected:checked};
  if (checked && item.status === "new") values.status = "accepted";
  const key = `${row.id}|${fileId}`;
  const pending = {rowId:row.id, fileId, values, previous:{selected:item.selected, status:item.status}};
  pendingMaterialSelections.set(key, pending);
  Object.assign(item, values);
  matRender();
  materialSelectionQueue = materialSelectionQueue.then(async () => {
    // Every click keeps its own desired value, including rapid deselection.
    let saved = false;
    try {
      saved = await runServerCommand(row, "material.update", {fileId, values});
      if (!saved && serverConnected) {
        // Refresh the version before retrying an idempotent material update.
        mergeRequestDetail(await serverApi.requestDetail(row.id));
        saved = await runServerCommand(row, "material.update", {fileId, values});
      }
    } catch (error) {
      toast(error.message);
    } finally {
      if (pendingMaterialSelections.get(key) === pending) {
        pendingMaterialSelections.delete(key);
        const current = matState(row).items.find(item => item.id === fileId);
        if (current) Object.assign(current, saved ? values : pending.previous);
        if (!saved) toast("Выбор файла не сохранён. Повторите попытку.");
      }
      overlayMaterialSelections(row);
      refreshMatEntry();
      if (materialDialog.open && matRow?.id === row.id) matRender();
    }
    return saved;
  });
  return materialSelectionQueue;
}

window.addEventListener("input", event => {
  if (event.target.id === "orderFiles") stopLocal(event);
}, true);

window.addEventListener("change", event => {
  if (event.target.id !== "orderFiles" || !quoteRow) return;
  stopLocal(event);
  const input = event.target;
  const files = [...input.files];
  input.value = "";
  if (!files.length) return;
  const row = quoteRow;
  const button = document.querySelector("[data-quote-upload]");
  const status = $("quoteUploadStatus");
  button.disabled = true;
  status.textContent = "Загружаем файлы…";
  materialSelectionQueue = materialSelectionQueue.then(async () => {
    try {
      await quoteSaveChain;
      for (let attempt = 0; requestBusy && attempt < 80; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      if (requestBusy) throw new Error("Сервер занят. Повторите загрузку.");
      const ids = await uploadManagerFiles(row, files, "material");
      if (!ids.length) throw new Error("Загрузка не завершена. Выберите файлы ещё раз.");
      input.value = "";
      for (const fileId of ids) {
        const saved = await runServerCommand(row, "material.update", {
          fileId, values: {status: "accepted", selected: true},
        });
        if (!saved) throw new Error("Файлы загружены в хранилище. Проверьте их выбор в комплекте.");
      }
      mergeRequestDetail(await serverApi.requestDetail(row.id));
      status.textContent = `Загружено файлов · ${ids.length}`;
    } catch (error) {
      input.value = "";
      status.textContent = error.message;
      toast(error.message);
    } finally {
      button.disabled = false;
      refreshMatEntry();
    }
  });
}, true);

window.addEventListener("change", async event => {
  const element = event.target;
  if (element.dataset.matSelect) {
    stopLocal(event);
    await queueMaterialSelection(matRow, element.dataset.matSelect, element.checked);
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

function pollBackoff() {
  return Math.min(60000, 2000 * 2 ** Math.min(pollFailures, 4));
}

async function pollPanelFeed() {
  if (document.hidden) {
    schedulePoll(5000);
    return;
  }
  try {
    if (!serverConnected) {
      const connected = await connectManagerFrontend({ background: true });
      pollFailures = connected ? 0 : pollFailures + 1;
      schedulePoll(connected ? 5000 : pollBackoff());
      return;
    }
    const feed = await serverApi.events(appliedPanelSequence, panelEpoch);
    if (feed.epoch && feed.epoch !== panelEpoch) {
      const connected = await connectManagerFrontend({ background: true });
      pollFailures = connected ? 0 : pollFailures + 1;
      schedulePoll(connected ? 5000 : pollBackoff());
      return;
    }
    if (feed.refresh) {
      if (tab === "chat" && selected) {
        const row = rows.find((item) => item.id === selected);
        if (row) {
          const role = roleName(row, chatRole) ? chatRole : "customer";
          const bundle = await syncActiveConversation(row, role, { resync: false });
          if (bundle?.resync) await syncActiveConversation(row, role, { resync: true });
          renderChat(row);
        }
      }
      await connectManagerFrontend({ background: true });
    }
    pollFailures = 0;
    schedulePoll(5000);
  } catch (error) {
    pollFailures += 1;
    // A request superseded by navigation is not a connection failure.
    if (error?.stale) {
      schedulePoll(1000);
      return;
    }
    // One failed events poll must not block the whole panel. If health is
    // reachable, keep actions enabled and retry the feed in the background.
    if (await probeServerReachable()) {
      setConnection("Связь нестабильна. Повторное подключение…", false);
      schedulePoll(pollBackoff());
      return;
    }
    setServerOffline("Связь прервана. Повторное подключение…");
    schedulePoll(pollBackoff());
  }
}

function schedulePoll(ms) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => void pollPanelFeed(), ms);
}

schedulePoll(5000);
setInterval(() => { if (!document.hidden) refreshDeadlines(); }, 60000);
window.addEventListener("manager:resume", () => {
  if (tab === "chat" && selected) {
    const row = rows.find((item) => item.id === selected);
    if (row) void syncActiveConversation(row, chatRole, { resync: false }).then(() => renderChat(row));
  }
});
document.addEventListener(
  "click",
  (event) => {
    if (event.target.closest("[data-row],[data-next-row],[data-quick-row],#back,#chatBack")) invalidatePendingSnapshots();
  },
  true,
);
window.addEventListener("pagehide", () => {
  if (!serverConnected || !quoteRow || !$("modal")?.open || action !== "quote" || !$("orderTitle")) return;
  try {
    const values = quoteValues();
    void serverApi.saveQuoteDraftKeepalive(quoteRow.id, values, quoteRow.version);
  } catch { /* Best-effort flush when the page closes. */ }
});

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
