/* Server-backed behaviour for the supplied Manager Mini App layout. */
const serverApi = window.ManagerAPI;
let serverConnected = false;
let requestBusy = false;
let pendingSnapshot = null;
const commandIds = new Map();
const chatFrames = new Map();
const uploadIds = new Map();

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
  replaceValues(managers, Object.fromEntries([snapshot.manager, ...(snapshot.managers || [])].map(item => [item.id, item.name])));
  const existing = new Map(rows.map(row => [row.id, row]));
  rows = snapshot.rows.map(row => Object.assign(existing.get(row.id) || {}, row));
  replaceValues(logs, snapshot.messages);
  replaceValues(notesByOrder, snapshot.notes);
  replaceValues(unreadByRole, snapshot.unreadByRole);
  replaceValues(quoteDrafts, snapshot.quoteDrafts);
  reqMacros = snapshot.requisiteMacros || [];
  const accessibleIds = new Set(rows.filter(row => row.owner).map(row => row.id));
  for (const [key, frame] of chatFrames) {
    if (!accessibleIds.has(key.split("|")[0])) {
      frame.remove();
      chatFrames.delete(key);
    }
  }
  for (const [id, entry] of fileRegistry) {
    if (!snapshot.files?.[id]) {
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
  if (renderPage) render();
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

async function connectManagerFrontend({ background = false } = {}) {
  if (requestBusy) return;
  try {
    const snapshot = await serverApi.bootstrap();
    serverConnected = true;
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
  } catch (error) {
    setConnection(error.message, true);
    if ([401,403].includes(error.status)) {
      rows = [];
      for (const frame of chatFrames.values()) frame.remove();
      chatFrames.clear();
      render();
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
  quoteSaveTimer = setTimeout(async () => {
    if (!$("modal").open) return;
    if (requestBusy) {
      quoteSaveTimer = setTimeout(() => saveQuoteDraft(announce), 500);
      return;
    }
    const saved = await runServerCommand(row, "quote.save_draft", {values});
    if (saved && $("quoteDraftState")) $("quoteDraftState").textContent = "Черновик сохранён";
    if (saved && announce) toast("Черновик сохранён");
  }, announce ? 0 : 1200);
};

// Reuse the existing chat engine, including attachments, replies, previews and drafts.
renderChat = function (row) {
  $("main").classList.add("chat-mode", "mobile-detail");
  if (!roleName(row, chatRole)) chatRole = "customer";
  lastRole[row.id] = chatRole;
  const key = `${row.id}|${chatRole}|${row.conversationId || "customer"}`;
  const currentFrame = chatFrames.get(key);
  if (currentFrame && document.querySelector(".manager-chat-frame") === currentFrame) return;
  $("detail").innerHTML = `<div class="chat-shell"><header class="chat-top"><button class="secondary" id="chatBack" aria-label="Назад к списку">←</button><div class="chat-top-info"><b>${esc(row.displayId)} · ${esc(row.title)}</b><small>${info[row.status][0]} · ${esc(row.due)}</small></div><button class="secondary" id="chatCard">Карточка ↗</button></header><aside class="chat-switch" aria-label="Переписки по заказу"><div class="chat-people">${["customer","executor"].map(role => roleButton(row, role)).join("")}</div>${toolsHTML(row)}</aside><section class="manager-chat-host" aria-label="Переписка"></section></div>`;
  let frame = currentFrame;
  if (!frame) {
    frame = document.createElement("iframe");
    frame.className = "manager-chat-frame";
    frame.title = `Переписка с ${chatRole === "executor" ? "исполнителем" : "заказчиком"}`;
    const id = chatRole === "executor" ? row.orderId : row.applicationId;
    frame.src = `/manager/chat?embedded=1&role=${chatRole}&id=${encodeURIComponent(id)}&assignment=${encodeURIComponent(row.conversationId || "customer")}`;
    chatFrames.set(key, frame);
  }
  document.querySelector(".manager-chat-host").append(frame);
  const noteInput = $("noteText");
  if (noteInput) noteInput.oninput = event => {noteDrafts[row.id] = event.target.value;};
  if (unreadRole(row, chatRole)) void runServerCommand(row, "conversation.read", {role:chatRole});
};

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
  if (/\.(docx|xlsx)$/i.test(item.name)) {
    try {
      const preview = await serverApi.preview(id);
      $("filePreviewTitle").textContent = item.name;
      $("filePreviewMeta").textContent = fileSize(item.size);
      $("filePreviewDownload").href = item.url;
      $("filePreviewDownload").download = item.name;
      const body = $("filePreviewBody");
      body.replaceChildren();
      if (preview.kind === "docx") {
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

window.addEventListener("submit", async event => {
  stopLocal(event);
  const row = get();
  if (event.target.id === "noteForm") {
    await runServerCommand(row, "note.create", {text:$("noteText").value.trim()}, () => {delete noteDrafts[row.id];});
  } else if (event.target.id === "teamForm") {
    await runServerCommand(teamTransfer.r, "request.transfer", {managerId:$("teamTo").value, reason:$("teamReason").value.trim()}, () => $("teamDialog").close());
  } else if (event.target.id === "form") {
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
setInterval(() => {if (!document.hidden) void connectManagerFrontend({background:true});}, 10000);
setInterval(() => {if (!document.hidden) refreshDeadlines();}, 60000);

window.addEventListener("message", event => {
  if (event.origin !== location.origin || event.data?.type !== "manager-chat-read") return;
  const frame = document.querySelector(".manager-chat-frame");
  const row = get();
  if (!frame || event.source !== frame.contentWindow || !row || tab !== "chat") return;
  const expectedId = event.data.role === "executor" ? row.orderId : row.applicationId;
  if (event.data.id === expectedId && unreadRole(row, event.data.role)) {
    void runServerCommand(row, "conversation.read", {role:event.data.role});
  }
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
