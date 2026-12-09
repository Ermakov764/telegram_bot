/* Server-backed behaviour for the supplied Manager Mini App layout. */
const serverApi = window.ManagerAPI;
const productionMode = document.querySelector('meta[name="webapp-production"]')?.content === "1";
let serverConnected = false;
document.body.classList.add("server-required");
let requestBusy = false;
let pendingSnapshot = null;
let panelSequence = 0;
const commandIds = new Map();
const uploadIds = new Map();
const nativeRenderChat = renderChat;
const chatReplies = {};
const chatBatchIds = {};
let loadedDraftManager = null;
let savedDraftAssignments = {};

function saveChatDrafts() {
  try {
    const assignments = Object.fromEntries(rows.map(row => [row.id, row.conversationId || ""]));
    localStorage.setItem(`manager-chat-drafts-${managerId}`, JSON.stringify({values:drafts, assignments}));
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

function applyServerSnapshot(snapshot, { renderPage = true } = {}) {
  if (!Array.isArray(snapshot.rows) || !snapshot.manager?.id) throw new Error("Некорректный ответ сервера");
  managerId = snapshot.manager.id;
  if (loadedDraftManager !== managerId) {
    for (const key of Object.keys(drafts)) delete drafts[key];
    try {
      const saved = JSON.parse(localStorage.getItem(`manager-chat-drafts-${managerId}`) || "{}");
      Object.assign(drafts, saved.values || {});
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
  replaceValues(logs, snapshot.messages);
  panelSequence = snapshot.sequence || panelSequence;
  replaceValues(notesByOrder, snapshot.notes);
  replaceValues(unreadByRole, snapshot.unreadByRole);
  replaceValues(quoteDrafts, snapshot.quoteDrafts);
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
  for (const [id, entry] of fileRegistry) {
    if (!snapshot.files?.[id] && !id.startsWith("file-")) {
      if (entry.url) URL.revokeObjectURL(entry.url);
      fileRegistry.delete(id);
    }
  }
  for (const [id, metadata] of Object.entries(snapshot.files || {})) {
    const previous = fileRegistry.get(id);
    fileRegistry.set(id, { ...metadata, type: metadata.mime || "application/octet-stream", url: previous?.url, file: previous?.file, blob: previous?.blob });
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

async function connectManagerFrontend({ background = false } = {}) {
  if (requestBusy) return;
  try {
    if (!serverApi.initData?.()) await waitForTelegramInitData();
    if (!serverApi.initData?.() && !document.querySelector('meta[name="dev-manager-id"]')?.content) {
      throw Object.assign(new Error("Telegram не передал данные входа. Закройте окно и нажмите «📱 Открыть панель» под сообщением бота (не ссылку в браузере и не закладку)."), { status: 401 });
    }
    const snapshot = await serverApi.bootstrap();
    serverConnected = true;
    document.body.classList.remove("server-offline");
    setConnection("");
    if (background && (document.querySelector("dialog[open]") || tab === "chat" || isBoard())) {
      const changed = JSON.stringify(snapshot.rows.map(row => [row.id, row.version, row.unread])) !== JSON.stringify(rows.map(row => [row.id, row.version, row.unread]));
      if (changed) {
        pendingSnapshot = snapshot;
        $("liveBoard").hidden = false;
        $("liveBoardText").textContent = "Есть обновления";
      }
      // Access revocation is immediate, even while reading a conversation.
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
      const snapshot = await serverApi.bootstrap().catch(() => null);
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
      const snapshot = await serverApi.bootstrap();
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

const originalPreviewFile = previewFile;
previewFile = async function (id) {
  const item = fileRegistry.get(id);
  if (!item) return toast("Файл недоступен");
  if (!item.file) {
    try {
      const blob = await serverApi.file(id);
      item.file = new File([blob], item.name, {type:blob.type});
      item.blob = item.file;
      item.url = URL.createObjectURL(item.file);
      item.type = blob.type;
    } catch (error) { return toast(error.message); }
  }
  if (/\.(docx|xlsx|pdf)$/i.test(item.name)) {
    try {
      const preview = await serverApi.preview(id);
      $("filePreviewTitle").textContent = item.name;
      $("filePreviewMeta").textContent = fileSize(item.size);
      $("filePreviewDownload").href = item.url;
      $("filePreviewDownload").download = item.name;
      const body = $("filePreviewBody");
      body.replaceChildren();
      if (preview.kind === "docx" || preview.kind === "pdf") {
        const text = document.createElement("pre");
        text.textContent = preview.text;
        body.append(text);
      } else {
        const table = document.createElement("div");
        table.className = "manager-sheet-preview";
        table.innerHTML = preview.html;
        body.append(table);
      }
      $("filePreview").showModal();
      return;
    } catch (error) { return toast(error.message); }
  }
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
    applyServerSnapshot(pendingSnapshot);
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
    const feed = await serverApi.events(panelSequence);
    panelSequence = feed.sequence ?? panelSequence;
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
