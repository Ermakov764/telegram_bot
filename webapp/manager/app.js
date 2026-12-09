const tg = window.Telegram?.WebApp;

const $ = (sel) => document.querySelector(sel);
const appRoot = $("#app");
const loader = $("#loader");
const errorBox = $("#error");
const appList = $("#appList");
const chatEmpty = $("#chatEmpty");
const chatActive = $("#chatActive");
const thread = $("#thread");
const chatTitle = $("#chatTitle");
const chatSub = $("#chatSub");
const chatActHint = $("#chatActHint");
const receiptBar = $("#receiptBar");
const appDetailsBody = $("#appDetailsBody");
const composer = document.querySelector(".chat__composer");
const input = $("#input");
window.addEventListener("message", (event) => {
  if (event.origin !== location.origin || event.source !== window.parent) return;
  if (event.data?.type !== "manager-chat-draft" || typeof event.data.text !== "string") return;
  input.value = [input.value.trim(), event.data.text].filter(Boolean).join("\n\n");
  input.dispatchEvent(new Event("input", {bubbles: true}));
  input.focus();
});
const priceDialog = $("#priceDialog");
const rejectDialog = $("#rejectDialog");
const toastEl = $("#toast");

function initTelegramViewport() {
  if (!tg) return;
  document.body.classList.add("tg-webapp");
  tg.ready();
  tg.expand();
  const inset = tg.safeAreaInset || tg.contentSafeAreaInset;
  if (inset && typeof inset === "object") {
    document.documentElement.style.setProperty(
      "--tg-safe-right",
      `${Number(inset.right) || 0}px`
    );
    document.documentElement.style.setProperty(
      "--tg-safe-top",
      `${Number(inset.top) || 0}px`
    );
  }
  if (typeof tg.disableVerticalSwipes === "function") {
    try {
      tg.disableVerticalSwipes();
    } catch {
      /* older clients */
    }
  }
  if (tg.colorScheme === "light") {
    document.documentElement.style.setProperty("--bg", "#f4f4f8");
    document.documentElement.style.setProperty("--panel", "#ffffff");
    document.documentElement.style.setProperty("--panel2", "#f0f0f5");
    document.documentElement.style.setProperty("--text", "#111");
    document.documentElement.style.setProperty("--border", "#ddd");
    document.documentElement.style.setProperty("--muted", "#666");
  }
  const themeBg = (tg.themeParams?.bg_color || "").trim();
  const opaqueBg =
    themeBg && !/^#([0-9a-f]{6})00$/i.test(themeBg) && !/^#([0-9a-f]{3})0$/i.test(themeBg)
      ? themeBg
      : getComputedStyle(document.documentElement).getPropertyValue("--bg").trim() ||
        "#0f0f14";
  document.documentElement.style.background = opaqueBg;
  document.body.style.background = opaqueBg;
  try {
    tg.setBackgroundColor?.(opaqueBg);
    tg.setHeaderColor?.(opaqueBg);
  } catch {
    /* older clients */
  }
}

initTelegramViewport();

function anyDialogOpen() {
  return !!document.querySelector("dialog[open]");
}

function focusDialogField(selector) {
  const el = $(selector);
  if (!el) return;
  const focus = () => {
    try {
      el.focus({ preventScroll: true });
    } catch {
      el.focus();
    }
  };
  requestAnimationFrame(() => {
    focus();
    requestAnimationFrame(focus);
  });
}

function initModalDialogInputs() {
  for (const dlg of document.querySelectorAll("dialog")) {
    dlg.addEventListener(
      "pointerdown",
      (e) => {
        if (!dlg.open) return;
        const field = e.target.closest(
          "input:not([type=hidden]):not([disabled]), textarea:not([disabled]), select:not([disabled])"
        );
        if (field && dlg.contains(field)) field.focus();
      },
      true
    );
  }
}

function insertTextAtCursor(field, text) {
  if (!field || text == null) return;
  const val = field.value || "";
  const start = typeof field.selectionStart === "number" ? field.selectionStart : val.length;
  const end = typeof field.selectionEnd === "number" ? field.selectionEnd : val.length;
  field.value = val.slice(0, start) + text + val.slice(end);
  const pos = start + text.length;
  try {
    field.setSelectionRange(pos, pos);
  } catch {
    /* ignore */
  }
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

function initDialogPasteTextFirst() {
  document.addEventListener(
    "paste",
    (e) => {
      if (!anyDialogOpen()) return;
      const field = e.target.closest(
        "dialog[open] textarea, dialog[open] input:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio])"
      );
      if (!field) return;
      const text = (e.clipboardData?.getData("text/plain") || "").replace(/\r\n/g, "\n");
      if (!text) return;
      e.preventDefault();
      e.stopPropagation();
      insertTextAtCursor(field, text);
    },
    true
  );
}

function loadComposerDrafts() {
  try {
    const raw = localStorage.getItem(DRAFTS_KEY);
    composerDrafts = raw ? JSON.parse(raw) : {};
  } catch {
    composerDrafts = {};
  }
}

function saveComposerDrafts() {
  try {
    localStorage.setItem(DRAFTS_KEY, JSON.stringify(composerDrafts));
  } catch {
    /* ignore */
  }
}

function composerDraftKey(appId) {
  if (!document.body.classList.contains("embedded-chat")) {
    return isExecutorPanel() ? `executor:${appId}` : appId;
  }
  const assignment = new URLSearchParams(location.search).get("assignment") || "customer";
  return `${managerId || devManagerId}:${isExecutorPanel() ? "executor" : "customer"}:${appId}:${assignment}`;
}

function persistComposerDraft() {
  if (!selectedId || !input) return;
  const text = input.value;
  const key = composerDraftKey(selectedId);
  if (!text.trim()) {
    delete composerDrafts[key];
  } else {
    composerDrafts[key] = text;
  }
  saveComposerDrafts();
}

function scheduleComposerDraftSave() {
  if (draftSaveTimer) clearTimeout(draftSaveTimer);
  draftSaveTimer = setTimeout(() => {
    draftSaveTimer = null;
    persistComposerDraft();
  }, 250);
}

function restoreComposerDraft(appId) {
  if (!input) return;
  const draft = appId ? composerDrafts[composerDraftKey(appId)] : "";
  input.value = typeof draft === "string" ? draft : "";
  syncComposer();
}

function clearComposerDraft(appId) {
  if (!appId) return;
  delete composerDrafts[composerDraftKey(appId)];
  saveComposerDrafts();
}

function clientMessageStats(msgs) {
  let count = 0;
  let lastAt = "";
  for (const m of msgs || []) {
    if (m.who !== "client" || m.is_system) continue;
    count += 1;
    if (m.at) lastAt = m.at;
  }
  return { count, lastAt };
}

function onIncomingClientMessages(appId, stats, { isInitial } = {}) {
  const prev = clientMsgStats[appId];
  clientMsgStats[appId] = stats;
  if (isInitial || !prev || (prev.count === 0 && !prev.lastAt)) return;
  const grew =
    stats.count > prev.count || (stats.lastAt && prev.lastAt && stats.lastAt > prev.lastAt);
  if (!grew) return;
  void loadApps({ force: true });
  const app = applications.find((x) => x.id === appId);
  const short = (app?.id_short || appId || "").slice(0, 8);
  if (appId !== selectedId) {
    toast(`Новое от клиента · ${short}`, 3200);
  } else {
    toast("Новое сообщение клиента", 1800);
  }
  if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
}

let applications = [];
let counts = { new: 0, mine: 0, attention: 0 };
let panelEntity = "application";
let listScope = "new";
let managerId = null;
let readMap = {};
let pollFailStreak = 0;
const PREFS_KEY = "mgr_panel_prefs_v1";
const DRAFTS_KEY = "mgr_composer_drafts_v1";
let composerDrafts = {};
let clientMsgStats = {};
let threadMessagesCache = [];
let threadSearchQuery = "";
let draftSaveTimer = null;
let selectedId = null;
let pollTimer = null;
let devManagerId = null;
let toastTimer = null;
let listQuery = "";
let listFilter = "all";
let paymentRequisitesTemplate = "";
let requisitesTemplates = [];
let editingReqTemplateId = null;
let lastInsertedTemplateId = null;
let messageTemplates = [];
let lastMessageTemplateId = null;
let editingMessageTemplateId = null;
let crossScopeSearch = false;
let loadAppsInFlight = null;
let loadAppsQueued = false;
let loadAppsChainDepth = 0;
let lastMessagesKey = "";
let messagesInFlight = null;
let lastMessagesFetchAt = 0;
let lastLoadAppsAt = 0;
const LOAD_APPS_MIN_MS = 1200;
const MSG_FETCH_MIN_MS = 4500;
const POLL_CHAT_MS = 8000;
const fileObjectUrls = new Map();
const MAX_ATTACH_FILES = 10;
const MAX_ATTACH_BYTES = 20 * 1024 * 1024;
let pendingAttachments = [];
let executorBatchAttempt = null;

function stopChatPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

function scheduleChatPoll() {
  stopChatPoll();
  if (!selectedId || document.hidden) return;
  pollTimer = setTimeout(async () => {
    pollTimer = null;
    if (!selectedId) return;
    try {
      await loadMessages(selectedId, { scrollToEnd: false });
    } catch {
      /* ignore */
    }
    scheduleChatPoll();
  }, POLL_CHAT_MS);
}

const SCOPE_EMPTY = {
  attention: "Нет срочных задач — отлично.",
  new: "Нет новых заявок в общем пуле.",
  mine: "Нет заявок в работе. Возьмите заявку во вкладке «Новые».",
};
const SCOPE_EMPTY_ORDERS = {
  attention: "Нет срочных заказов — отлично.",
  new: "Общего пула заказов нет — только ваши закреплённые.",
  mine: "Нет заказов в работе. Они появятся после подтверждения оплаты по вашим заявкам.",
  archive: "Архив пуст — нет закрытых и отменённых заказов.",
};

function apiEntityBase() {
  return isOrderPanel() ? "/api/manager/orders" : "/api/manager/applications";
}

function isOrderPanel() {
  return panelEntity === "order" || panelEntity === "executor";
}

function isExecutorPanel() { return panelEntity === "executor"; }

function chatAppId(app) {
  if (!app) return selectedId;
  return app.application_id || app.id;
}

function syncEntityChrome() {
  const title = $("#sidebarTitle");
  const sw = $("#btnEntitySwitch");
  const empty = $("#chatEmpty");
  if (title) title.textContent = isExecutorPanel() ? "Работа с исполнителями" : isOrderPanel() ? "Заказы" : "Заявки";
  if (sw) sw.textContent = isOrderPanel() ? "Заявки" : "Заказы";
  $("#btnExecutorSection")?.classList.toggle("active", isExecutorPanel());
  if (empty) {
    const ps = empty.querySelectorAll("p");
    if (ps[0]) ps[0].textContent = isOrderPanel() ? "Выберите заказ слева" : "Выберите заявку слева";
    if (ps[1]) {
      ps[1].textContent = isExecutorPanel() ? "Переписка с назначенным исполнителем" : isOrderPanel()
        ? "Переписка привязана к заявке клиента"
        : "Переписка только по выбранной заявке";
    }
  }
  const arch = isOrderPanel() && listScope === "archive";
  ["pay_verify", "pay_wait", "pay_setup"].forEach((f) => {
    const c = document.querySelector(`.chip[data-filter="${f}"]`);
    if (!c) return;
    if (isOrderPanel()) {
      c.classList.add("hidden");
    } else {
      c.classList.remove("hidden");
    }
  });
  const payoutChip = document.querySelector('.chip[data-filter="payout"]');
  if (payoutChip) payoutChip.classList.toggle("hidden", !isOrderPanel() || arch);
  const tabArch = $("#tabArchive");
  if (tabArch) tabArch.classList.toggle("hidden", !isOrderPanel());
  const tabNew = $("#tabNew");
  if (tabNew) tabNew.classList.toggle("hidden", isOrderPanel());
  const chipFree = document.querySelector('.chip[data-filter="unclaimed"]');
  if (chipFree) chipFree.classList.toggle("hidden", isOrderPanel());
}

function scopeEmptyText(scope) {
  const map = isOrderPanel() ? SCOPE_EMPTY_ORDERS : SCOPE_EMPTY;
  return map[scope] || map.new;
}

function readStorageKey() {
  return `mgr_panel_read_v1_${managerId || devManagerId || "0"}`;
}

function loadPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) return;
    const p = JSON.parse(raw);
    if (p.scope && ["new", "mine", "attention", "archive"].includes(p.scope)) {
      listScope = p.scope;
    }
    if (!["order", "executor"].includes(p.entity) && listScope === "archive") listScope = "new";
    if (typeof p.query === "string") listQuery = p.query;
    if (p.filter) listFilter = p.filter;
    if (["order", "application", "executor"].includes(p.entity)) panelEntity = p.entity;
    if (isOrderPanel() && listScope === "new") listScope = "mine";
    const searchEl = $("#appSearch");
    if (searchEl && listQuery) searchEl.value = listQuery;
    document.querySelectorAll(".chip[data-filter]").forEach((c) => {
      c.classList.toggle("active", c.dataset.filter === listFilter);
    });
  } catch {
    /* ignore */
  }
}

function savePrefs() {
  try {
    localStorage.setItem(
      PREFS_KEY,
      JSON.stringify({
        scope: listScope,
        query: listQuery,
        filter: listFilter,
        entity: panelEntity,
      })
    );
  } catch {
    /* ignore */
  }
}

function loadReadMap() {
  try {
    const raw = localStorage.getItem(readStorageKey());
    readMap = raw ? JSON.parse(raw) : {};
  } catch {
    readMap = {};
  }
}

function saveReadMap() {
  try {
    localStorage.setItem(readStorageKey(), JSON.stringify(readMap));
  } catch {
    /* ignore */
  }
}

function markAppRead(app) {
  if (isExecutorPanel()) return;
  if (!app?.id) return;
  readMap[app.id] = {
    count: app.client_message_count || 0,
    at: app.last_client_at || "",
  };
  saveReadMap();
}

function isAppUnread(app) {
  if (isExecutorPanel()) return !!app?.executor_unread;
  if (!app) return false;
  const st = readMap[app.id];
  if (!st) return (app.client_message_count || 0) > 0;
  if ((app.client_message_count || 0) > (st.count || 0)) return true;
  if (app.last_client_at && st.at && app.last_client_at > st.at) return true;
  return false;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Скопировано");
  } catch {
    toast("Не удалось скопировать");
  }
}

function threadNearBottom() {
  if (!thread) return true;
  return thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
}

function clientWaitLabel(iso) {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return "";
  const min = Math.floor((Date.now() - t) / 60000);
  if (min < 1) return "только что";
  if (min < 60) return `ждёт ${min} мин`;
  const h = Math.floor(min / 60);
  if (h < 48) return `ждёт ${h} ч`;
  return `ждёт ${Math.floor(h / 24)} д`;
}

function cardNextAction(a) {
  if (a.status === "quality_accepted") return a.work_delivered_count ? "Запросить приёмку заказчика" : "Передать файлы заказчику";
  if (a.attention_label) return a.attention_label;
  if (a.order_next_label) return a.order_next_label;
  if (a.needs_payment_verify) return "Проверить оплату";
  if (a.needs_price) return "Согласовать цену";
  if (a.needs_payment_form) return "Выставить оплату";
  if (a.action_hint) return a.action_hint;
  if (isAppUnread(a)) return "Новое от клиента";
  if (a.is_unclaimed && listScope === "new") return "Взять в работу";
  return "";
}

function dayLabel(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const today = new Date();
  const yest = new Date(today);
  yest.setDate(yest.getDate() - 1);
  const sameDay = (a, b) =>
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate();
  if (sameDay(d, today)) return "Сегодня";
  if (sameDay(d, yest)) return "Вчера";
  return d.toLocaleDateString("ru-RU", {
    day: "2-digit",
    month: "long",
    year: d.getFullYear() !== today.getFullYear() ? "numeric" : undefined,
  });
}

function setConnBar(ok) {
  const bar = $("#connBar");
  if (!bar) return;
  bar.classList.toggle("hidden", ok);
}

function noteApiSuccess() {
  pollFailStreak = 0;
  setConnBar(true);
}

function noteApiFailure() {
  pollFailStreak += 1;
  if (pollFailStreak >= 2) setConnBar(false);
}

function initData() {
  if (window.parent !== window && window.parent.ManagerAPI) {
    return window.parent.ManagerAPI.initData();
  }
  if (tg?.initData) return tg.initData;
  try {
    const hash = window.location.hash.replace(/^#/, "");
    const fromHash = new URLSearchParams(hash).get("tgWebAppData");
    if (fromHash) return fromHash;
  } catch {
    /* ignore */
  }
  return "";
}

function apiUrl(path) {
  const base = window.location.origin;
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

function authenticatedFileUrl(contentPath, { download = false } = {}) {
  const url = new URL(apiUrl(contentPath));
  const id = initData();
  if (id) url.searchParams.set("tgWebAppData", id);
  if (download) url.searchParams.set("download", "1");
  return url.toString();
}

function withNgrokBrowserBypass(url) {
  if (!window.location.hostname.includes("ngrok")) return url;
  const u = new URL(url);
  u.searchParams.set("ngrok-skip-browser-warning", "1");
  return u.toString();
}

/** Короткие ссылки для скачивания (без initData в адресе). */
async function fetchDownloadLinkPaths(contentPath) {
  const apiPath = String(contentPath || "").replace(/\/content\/?$/, "/download-url");
  const res = await fetch(apiUrl(apiPath), { headers: buildAuthHeaders() });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(parseApiError(data, "Не удалось подготовить ссылку для скачивания"));
  }
  if (!data?.url) {
    throw new Error("Сервер не вернул ссылку на файл");
  }
  const content = withNgrokBrowserBypass(apiUrl(data.url));
  const browser = withNgrokBrowserBypass(
    apiUrl(data.browser_url || data.url)
  );
  return { content, browser, filename: data.filename || "" };
}

function hostIsNgrok() {
  return window.location.hostname.includes("ngrok");
}

function safeDownloadFilename(name, fallback = "file") {
  const base = (name || fallback).trim().slice(0, 180) || fallback;
  return base.replace(/[/\\:*?"<>|]+/g, "_");
}

function normalizePickedFile(file) {
  if (!file) return file;
  const hasName = file.name && !/^image\d*\.(png|jpe?g)$/i.test(file.name);
  if (hasName && file.name !== "blob") return file;
  const ext =
    file.type === "image/jpeg"
      ? "jpg"
      : file.type === "image/webp"
        ? "webp"
        : file.type === "image/gif"
          ? "gif"
          : "png";
  const stamped = `clipboard_${Date.now()}.${ext}`;
  return new File([file], stamped, { type: file.type || "image/png" });
}

function parseApiError(data, fallback) {
  const d = data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return d.map((x) => x.msg || x).join("; ");
  return fallback;
}

function buildAuthHeaders(extra = {}) {
  const headers = { ...extra };
  if (window.location.hostname.includes("ngrok")) {
    headers["ngrok-skip-browser-warning"] = "1";
  }
  const id = initData();
  if (id) {
    headers["X-Telegram-Init-Data"] = id;
    headers["Authorization"] = `tma ${id}`;
  } else if (devManagerId) {
    headers["X-Dev-Manager-Id"] = devManagerId;
  }
  return headers;
}

function clearFileCache() {
  for (const url of fileObjectUrls.values()) {
    URL.revokeObjectURL(url);
  }
  fileObjectUrls.clear();
}

async function fetchFileBlob(contentPath) {
  const headers = buildAuthHeaders();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 120000);
  let res;
  try {
    res = await fetch(apiUrl(contentPath), { headers, signal: ctrl.signal });
  } catch (e) {
    if (e.name === "AbortError") {
      throw new Error("Таймаут загрузки файла");
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(parseApiError(data, "Не удалось загрузить файл"));
  }
  return res.blob();
}

function normalizeAttachmentDisplayName(raw) {
  let s = (raw || "").trim();
  if (!s) return "";
  if (s.includes("📎")) {
    const lines = s.split(/\r?\n/);
    for (const line of lines) {
      const t = line.trim();
      if (t.includes("📎")) {
        s = t.split("📎").pop().trim();
        break;
      }
    }
    if (s.includes("📎")) s = s.split("📎").pop().trim();
  }
  s = s
    .replace(/\s*[·•\-–—]\s*[\d.,]+\s*(?:KB|КБ|MB|МБ|GB|ГБ|B|байт)?\s*$/iu, "")
    .trim();
  return s.replace(/^["']|["']$/g, "").trim();
}

function attachmentDisplayName(msgText, fileName) {
  const fromApi = normalizeAttachmentDisplayName(fileName);
  if (fromApi && fromApi !== "файл" && fromApi !== "скриншот") return fromApi;
  const t = (msgText || "").trim();
  const clip = t.match(/📎\s*(.+)$/m);
  if (clip) return normalizeAttachmentDisplayName(clip[1]) || "файл";
  if (/^Прикреплен файл/i.test(t)) {
    const rest = t.replace(/^Прикреплен файл\s*📎?\s*/im, "").trim();
    return normalizeAttachmentDisplayName(rest) || "файл";
  }
  return normalizeAttachmentDisplayName(fileName || t) || "файл";
}

function triggerBlobDownload(objectUrl, filename) {
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = safeDownloadFilename(filename);
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 200);
}

function filesFromClipboard(dataTransfer) {
  if (!dataTransfer) return [];
  const direct = [...(dataTransfer.files || [])].filter((f) => f && f.size >= 0);
  if (direct.length) return direct;
  const out = [];
  for (const item of dataTransfer.items || []) {
    if (item.kind !== "file") continue;
    const f = item.getAsFile();
    if (f) out.push(f);
  }
  return out;
}

function shortFilenameLabel(filename) {
  const name = filename || "файл";
  return name.length > 42 ? `${name.slice(0, 39)}…` : name;
}

/** Подсказка после сохранения (путь задаёт ОС / Telegram, не панель). */
function showDownloadHint(filename, mode = "default") {
  const short = shortFilenameLabel(filename);
  const messages = {
    telegram:
      `«${short}» — сохранено через Telegram. Обычно «Загрузки» (Downloads); не папка tdata/temp_data.`,
    browser:
      `«${short}» — откроется вкладка, затем файл в «Загрузки» (имя с .pdf и т.д.).`,
    default: `«${short}» — смотрите «Загрузки» (Downloads) на этом устройстве.`,
  };
  toast(messages[mode] || messages.default, mode === "telegram" ? 5200 : 4200);
}

function telegramDesktopLike() {
  const p = String(tg?.platform || "").toLowerCase();
  return (
    p === "tdesktop" ||
    p === "web" ||
    p === "weba" ||
    p === "macos" ||
    p === "unigram" ||
    p === "unknown"
  );
}

function isTelegramMobile() {
  const p = String(tg?.platform || "").toLowerCase();
  return (
    p === "android" ||
    p === "ios" ||
    p === "android_x" ||
    p.startsWith("android") ||
    p === "iphone" ||
    p === "ipad"
  );
}

async function downloadViaExternalBrowser(fileMeta) {
  if (typeof tg?.openLink !== "function") return false;
  const { browser } = await fetchDownloadLinkPaths(fileMeta.content_url);
  tg.openLink(browser, { try_instant_view: false });
  return true;
}

function savePickerTypes(filename, mime) {
  const ext = (filename.split(".").pop() || "").toLowerCase();
  const type = mime || "application/octet-stream";
  if (type.startsWith("image/")) {
    const extList = ext ? [`.${ext}`] : [".png", ".jpg", ".webp"];
    return [{ description: "Изображение", accept: { [type]: extList } }];
  }
  if (type.startsWith("video/")) {
    return [{ description: "Видео", accept: { [type]: ext ? [`.${ext}`] : [".mp4"] } }];
  }
  return [
    {
      description: "Файл",
      accept: { [type]: ext ? [`.${ext}`] : [".bin"] },
    },
  ];
}

async function saveBlobWithFilePicker(blob, filename) {
  const handle = await window.showSaveFilePicker({
    suggestedName: filename,
    types: savePickerTypes(filename, blob.type),
  });
  const writable = await handle.createWritable();
  await writable.write(blob);
  await writable.close();
  toast(`Сохранено: ${handle.name}`, 3200);
}

async function saveBlobAsDownload(blob, filename) {
  const objectUrl = URL.createObjectURL(blob);
  triggerBlobDownload(objectUrl, filename);
  setTimeout(() => URL.revokeObjectURL(objectUrl), 120000);
}

/** Запасной путь: нативный диалог Telegram «Скачать / Отмена» (отключить нельзя). */
async function downloadViaTelegramNativeDialog(fileMeta, filename) {
  if (!tg?.downloadFile) {
    throw new Error("downloadFile недоступен");
  }
  const { content: url } = await fetchDownloadLinkPaths(fileMeta.content_url);
  const accepted = await new Promise((resolve) => {
    try {
      tg.downloadFile({ url, file_name: filename }, (ok) => resolve(!!ok));
    } catch {
      resolve(false);
    }
  });
  if (!accepted) {
    throw new Error("Скачивание отменено");
  }
}

function looksLikeLocalPath(text) {
  const t = (text || "").trim();
  if (!t || t.length > 600) return false;
  if (t.includes("\n")) return false;
  if (/^file:\/\//i.test(t)) return true;
  if (/^[A-Za-z]:\\/.test(t)) return true;
  return /^\/[^\0]+\.(png|jpe?g|gif|webp|bmp|pdf|zip|rar|7z|docx?|xlsx?|mp4|mov|webm)$/iu.test(
    t
  );
}

function notifyLocalPathInsteadOfFile() {
  const message =
    "В буфере путь к файлу на диске, а не сам файл — вставить его в чат нельзя.\n\n" +
    "Как правильно:\n" +
    "• в файловом менеджере ПКМ по файлу → «Копировать» (не «Копировать местоположение»);\n" +
    "• перетащите файл в окно чата;\n" +
    "• или нажмите 📎 и выберите файл.";
  toast("Это путь к файлу — используйте 📎 или перетаскивание", 4500);
  if (tg?.showPopup) {
    tg.showPopup({
      title: "Нельзя вставить путь",
      message,
      buttons: [{ type: "ok", text: "Понятно" }],
    });
  }
}

function interceptLocalPathPaste(e) {
  if (!e?.clipboardData) return false;
  if (filesFromClipboard(e.clipboardData).length) return false;
  const text = (e.clipboardData.getData("text/plain") || "").trim();
  if (!looksLikeLocalPath(text)) return false;
  e.preventDefault();
  e.stopPropagation();
  notifyLocalPathInsteadOfFile();
  return true;
}

async function downloadFileMeta(fileMeta) {
  if (!fileMeta?.content_url) return;
  const filename = safeDownloadFilename(fileMeta.name, "file");
  if (fileMeta.content_url.includes("/executor-chat/files/")) {
    try { await downloadFileMetaBlob(fileMeta, filename); } catch (e) { toast(e.message || "Не удалось скачать файл"); }
    return;
  }

  if (tg && hostIsNgrok()) {
    try {
      if (await downloadViaExternalBrowser(fileMeta)) {
        showDownloadHint(filename, "browser");
        return;
      }
    } catch (e) {
      toast(e.message || "Не удалось открыть страницу скачивания", 4500);
    }
  }

  if (tg && isTelegramMobile()) {
    if (tg.downloadFile && !hostIsNgrok()) {
      try {
        await downloadViaTelegramNativeDialog(fileMeta, filename);
        showDownloadHint(filename, "telegram");
        return;
      } catch (e) {
        if ((e?.message || "").includes("отменено")) return;
      }
    }
    let blob;
    try {
      blob = await fetchFileBlob(fileMeta.content_url);
    } catch (e) {
      toast(e.message || "Не удалось загрузить файл", 3500);
      return;
    }
    try {
      await saveBlobAsDownload(blob, filename);
      showDownloadHint(filename, "default");
      return;
    } catch {
      /* webview blocked */
    }
    toast(
      "Не удалось сохранить файл. Повторите или скачайте с Telegram Desktop.",
      4800
    );
    return;
  }

  if (tg) {
    if (telegramDesktopLike() && !hostIsNgrok()) {
      try {
        if (await downloadViaExternalBrowser(fileMeta)) {
          showDownloadHint(filename, "browser");
          return;
        }
      } catch (e) {
        toast(e.message || "Не удалось открыть ссылку в браузере", 4000);
      }
    }

    if (tg.downloadFile && !hostIsNgrok()) {
      try {
        await downloadViaTelegramNativeDialog(fileMeta, filename);
        showDownloadHint(filename, "telegram");
        return;
      } catch (e) {
        if ((e?.message || "").includes("отменено")) return;
      }
    }
  }

  let blob;
  try {
    blob = await fetchFileBlob(fileMeta.content_url);
  } catch (e) {
    toast(e.message || "Не удалось загрузить файл", 3500);
    return;
  }

  if (!tg && typeof window.showSaveFilePicker === "function") {
    try {
      await saveBlobWithFilePicker(blob, filename);
      return;
    } catch (e) {
      if (e?.name === "AbortError") return;
    }
  }

  try {
    await saveBlobAsDownload(blob, filename);
    showDownloadHint(filename, tg ? "telegram" : "default");
    if (tg) {
      toast(
        "Если файла нет в «Загрузках» — нажмите «Скачать» ещё раз (откроется браузер).",
        4800
      );
    }
    return;
  } catch {
    /* anchor click blocked */
  }

  toast(
    "Не удалось скачать. Закройте панель и откройте снова; на ПК «Скачать» откроет браузер.",
    4500
  );
}

let mediaCtxMeta = null;
let mediaCtxMessage = null;
let pendingReply = null;

function replySnippetText(m) {
  let text = (m?.text || "").trim();
  if (m?.file_id && (!text || mediaCaptionOnly(text))) {
    return m.file_name || "📎 вложение";
  }
  if (text.length > 120) return `${text.slice(0, 117)}…`;
  return text || "сообщение";
}

function startReplyToMessage(m) {
  if (!m?.msg_id) {
    toast("На это сообщение нельзя ответить (старая переписка)");
    return;
  }
  if (m.is_system) return;
  pendingReply = m;
  renderReplyBar();
  input?.focus();
}

function clearPendingReply() {
  pendingReply = null;
  renderReplyBar();
}

function renderReplyBar() {
  const bar = $("#replyBar");
  const preview = $("#replyBarPreview");
  if (!bar) return;
  if (!pendingReply) {
    bar.classList.add("hidden");
    if (preview) preview.textContent = "";
    return;
  }
  bar.classList.remove("hidden");
  if (preview) {
    const who = pendingReply.who === "client" ? "Клиент" : "Менеджер";
    preview.textContent = `${who}: ${replySnippetText(pendingReply)}`;
  }
}

function replyQuoteHtml(m) {
  const ref = m?.reply_to;
  if (!ref) return "";
  const who = ref.who === "client" ? (isExecutorPanel() ? "Исполнитель" : "Клиент") : "Менеджер";
  let text = (ref.text || "").trim();
  if (ref.file_id && !text) text = "📎 вложение";
  if (text.length > 160) text = `${text.slice(0, 157)}…`;
  return `<div class="msg__reply"><span class="msg__reply-who">${escapeHtml(who)}</span><span class="msg__reply-text">${escapeHtml(text)}</span></div>`;
}

let clientMsgCtxMessage = null;

function messageCopyText(m) {
  let text = (m?.text || "").trim();
  if (m?.file_id && (!text || mediaCaptionOnly(text))) {
    text = (m.file_name || text || "").trim();
  }
  return text;
}

async function copyClientMessageText(m) {
  const text = messageCopyText(m);
  if (!text) {
    toast("В сообщении нет текста");
    return;
  }
  await copyText(text);
  toast("Текст скопирован", 2200);
}

function positionContextMenu(menu, clientX, clientY) {
  const pad = 8;
  let x = clientX;
  let y = clientY;
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  requestAnimationFrame(() => {
    const r = menu.getBoundingClientRect();
    if (r.right > window.innerWidth - pad) {
      x -= r.right - window.innerWidth + pad;
    }
    if (r.bottom > window.innerHeight - pad) {
      y -= r.bottom - window.innerHeight + pad;
    }
    menu.style.left = `${Math.max(pad, x)}px`;
    menu.style.top = `${Math.max(pad, y)}px`;
  });
}

function closeClientMsgContextMenu() {
  $("#clientMsgCtxMenu")?.classList.add("hidden");
  clientMsgCtxMessage = null;
}

function openClientMsgContextMenu(e, m) {
  closeMediaContextMenu();
  const menu = $("#clientMsgCtxMenu");
  if (!menu || !m || m.who !== "client" || m.is_system) return;
  e.preventDefault();
  e.stopPropagation();
  clientMsgCtxMessage = m;
  menu.classList.remove("hidden");
  positionContextMenu(menu, e.clientX, e.clientY);
}

function bindClientMessageMenu(el, m) {
  if (!el || m.who !== "client" || m.is_system) return;
  el.addEventListener("contextmenu", (e) => openClientMsgContextMenu(e, m));
  el.addEventListener("dblclick", (e) => {
    if (e.target.closest("button")) return;
    startReplyToMessage(m);
  });
}

function bindManagerMessageQuickReply(el, m) {
  if (!el || m.who === "client" || m.is_system || !m.msg_id) return;
  el.addEventListener("dblclick", (e) => {
    if (e.target.closest(".msg__thumb, .msg-file, img, video, button")) return;
    startReplyToMessage(m);
  });
}

function closeMediaContextMenu() {
  $("#mediaCtxMenu")?.classList.add("hidden");
  mediaCtxMeta = null;
  mediaCtxMessage = null;
}

function isImageFileMeta(meta) {
  if (!meta) return false;
  if (meta.kind === "photo") return true;
  const n = (meta.name || "").toLowerCase();
  return /\.(jpe?g|png|gif|webp|bmp)$/i.test(n);
}

function bindFileContextMenu(el, meta, chatMsg = null) {
  if (!el || !meta) return;
  if (chatMsg?.who === "client") return;
  el.addEventListener("contextmenu", (e) => openMediaContextMenu(e, meta, chatMsg));
}

function openMediaContextMenu(e, meta, chatMsg = null) {
  e.preventDefault();
  e.stopPropagation();
  closeClientMsgContextMenu();
  const menu = $("#mediaCtxMenu");
  if (!menu || !meta?.content_url) return;
  mediaCtxMeta = meta;
  mediaCtxMessage = chatMsg;
  const copyImg = menu.querySelector('[data-action="copy"]');
  const copyName = menu.querySelector('[data-action="copy-name"]');
  const replyBtn = menu.querySelector('[data-action="reply"]');
  const showImg = isImageFileMeta(meta);
  copyImg?.classList.toggle("hidden", !showImg);
  copyName?.classList.toggle("hidden", showImg);
  replyBtn?.classList.toggle(
    "hidden",
    !mediaCtxMessage || mediaCtxMessage.who === "client"
  );
  const openBtn = menu.querySelector('[data-action="open"]');
  if (openBtn) {
    openBtn.textContent = showImg ? "Открыть" : "Скачать";
  }
  menu.classList.remove("hidden");
  positionContextMenu(menu, e.clientX, e.clientY);
}

function bindChatImage(img, meta, chatMsg = null) {
  if (!img || !meta) return;
  img.draggable = false;
  bindFileContextMenu(img, meta, chatMsg);
}

async function copyAttachmentName(meta) {
  const name = attachmentDisplayName("", meta?.name);
  if (!name) return;
  await copyText(name);
  toast("Название скопировано", 2200);
}

async function blobToPngBlob(blob) {
  if (blob.type === "image/png") return blob;
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("Не удалось прочитать изображение"));
      el.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth || img.width;
    canvas.height = img.naturalHeight || img.height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas недоступен");
    ctx.drawImage(img, 0, 0);
    return await new Promise((resolve, reject) => {
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("Конвертация в PNG"))),
        "image/png"
      );
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function writeImageToClipboard(pngBlob) {
  if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    return false;
  }
  try {
    await navigator.clipboard.write([
      new ClipboardItem({
        "image/png": pngBlob,
      }),
    ]);
    return true;
  } catch {
    return false;
  }
}

async function copyImageFallbackToComposer(pngBlob, name) {
  if (!canAcceptDroppedFiles()) return false;
  const file = new File(
    [pngBlob],
    safeDownloadFilename(name, "image.png").replace(/\.[^.]+$/, "") + ".png",
    { type: "image/png" }
  );
  addPendingFiles([file]);
  toast(
    "В Telegram буфер часто недоступен — фото добавлено к сообщению (отправьте ➤)",
    4500
  );
  return true;
}

async function copyImageMeta(meta) {
  if (!meta?.content_url) return;
  try {
    const blob = await fetchFileBlob(meta.content_url);
    const png = await blobToPngBlob(blob);
    if (await writeImageToClipboard(png)) {
      toast("Скопировано. Вставьте Ctrl+V в нужное место.", 3200);
      return;
    }
    if (await copyImageFallbackToComposer(png, meta.name)) return;
    const message =
      "В окне Telegram нельзя скопировать картинку в буфер.\n\n" +
      "• «Скачать» — файл в «Загрузки»;\n" +
      "• или добавьте фото к ответу через 📎.";
    if (tg?.showPopup) {
      tg.showPopup({
        title: "Копирование",
        message,
        buttons: [{ type: "ok", text: "Понятно" }],
      });
    } else {
      toast("Используйте «Скачать» или 📎", 4000);
    }
  } catch (e) {
    toast(e.message || "Не удалось скопировать", 3000);
  }
}

function initClientMsgContextMenu() {
  const menu = $("#clientMsgCtxMenu");
  if (!menu) return;
  menu.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn || !clientMsgCtxMessage) return;
    e.stopPropagation();
    const action = btn.dataset.action;
    const msg = clientMsgCtxMessage;
    closeClientMsgContextMenu();
    if (action === "reply") startReplyToMessage(msg);
    else if (action === "copy-text") copyClientMessageText(msg);
  });
  document.addEventListener(
    "click",
    (e) => {
      if (e.target.closest("#clientMsgCtxMenu")) return;
      closeClientMsgContextMenu();
    },
    true
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeClientMsgContextMenu();
  });
  thread?.addEventListener(
    "scroll",
    () => {
      closeClientMsgContextMenu();
    },
    true
  );
}

function initMediaContextMenu() {
  const menu = $("#mediaCtxMenu");
  if (!menu) return;
  menu.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn || !mediaCtxMeta) return;
    e.stopPropagation();
    const action = btn.dataset.action;
    const meta = mediaCtxMeta;
    closeMediaContextMenu();
    if (action === "reply" && mediaCtxMessage) startReplyToMessage(mediaCtxMessage);
    else if (action === "copy") copyImageMeta(meta);
    else if (action === "copy-name") copyAttachmentName(meta);
    else if (action === "download") downloadFileMeta(meta);
    else if (action === "open") {
      if (canPreviewFileMeta(meta) || isImageFileMeta(meta)) openFileViewer(meta);
      else downloadFileMeta(meta);
    }
  });
  document.addEventListener(
    "click",
    (e) => {
      if (e.target.closest("#mediaCtxMenu")) return;
      closeMediaContextMenu();
    },
    true
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeMediaContextMenu();
  });
  thread?.addEventListener(
    "scroll",
    () => {
      closeMediaContextMenu();
    },
    true
  );
}

async function downloadFileMetaBlob(fileMeta, filename) {
  const blob = await fetchFileBlob(fileMeta.content_url);
  const objectUrl = URL.createObjectURL(blob);
  triggerBlobDownload(objectUrl, filename);
  setTimeout(() => URL.revokeObjectURL(objectUrl), 120000);
}

async function getFileObjectUrl(contentPath) {
  if (fileObjectUrls.has(contentPath)) {
    return fileObjectUrls.get(contentPath);
  }
  const blob = await fetchFileBlob(contentPath);
  const url = URL.createObjectURL(blob);
  fileObjectUrls.set(contentPath, url);
  return url;
}

async function api(path, options = {}) {
  const headers = buildAuthHeaders({
    "Content-Type": "application/json",
    ...(options.headers || {}),
  });
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 20000);
  let res;
  try {
    res = await fetch(apiUrl(path), { ...options, headers, signal: ctrl.signal });
  } catch (e) {
    if (e.name === "AbortError") {
      throw new Error("Таймаут API — проверьте туннель и бота.");
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json")
    ? await res.json().catch(() => ({}))
    : {};
  if (!res.ok) {
    noteApiFailure();
    if (!Object.keys(data).length && ct.includes("text/html")) {
      throw new Error(
        "Сервер вернул HTML вместо JSON (туннель 1033/502). Обновите туннель."
      );
    }
    throw new Error(parseApiError(data, res.statusText || "Ошибка API"));
  }
  if (!ct.includes("application/json")) {
    noteApiFailure();
    throw new Error("Некорректный ответ API (не JSON).");
  }
  noteApiSuccess();
  return data;
}

function formatTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return d.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/** В Mini App внутренние переходы ломают webview — только внешний браузер. */
function openExternalUrl(rawUrl) {
  const url = (rawUrl || "").trim();
  if (!/^https?:\/\//i.test(url)) {
    toast("Откроются только ссылки http/https", 3200);
    return;
  }
  const openUrl = withNgrokBrowserBypass(url);
  if (typeof tg?.openLink === "function") {
    try {
      tg.openLink(openUrl, { try_instant_view: false });
      return;
    } catch {
      /* fall through */
    }
  }
  try {
    window.open(openUrl, "_blank", "noopener,noreferrer");
  } catch {
    toast("Не удалось открыть ссылку", 3000);
  }
}

function bindExternalLinks(root) {
  if (!root) return;
  root.querySelectorAll("a[href]").forEach((a) => {
    if (a.dataset.externalBound === "1") return;
    const href = (a.getAttribute("href") || "").trim();
    if (!href || href.startsWith("#") || /^javascript:/i.test(href)) return;
    a.dataset.externalBound = "1";
    a.classList.add("chat-link");
    a.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openExternalUrl(href);
    });
  });
}

function linkifyPlainTextToHtml(text) {
  const escaped = escapeHtml(text);
  return escaped.replace(
    /(https?:\/\/[^\s<]+[^\s<.,;:!?'")\]\u00AB\u00BB])/gi,
    (url) => {
      const safe = escapeHtml(url);
      return `<a href="${safe}" class="chat-link" rel="noopener noreferrer">${safe}</a>`;
    }
  );
}

function toast(msg, ms = 2800) {
  if (!toastEl) return;
  toastEl.textContent = msg;
  toastEl.classList.remove("hidden", "toast--wait");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.add("hidden"), ms);
}

function toastWait(msg) {
  if (!toastEl) return;
  toastEl.textContent = msg;
  toastEl.classList.remove("hidden");
  toastEl.classList.add("toast--wait");
  if (toastTimer) clearTimeout(toastTimer);
}

function isImageFile(file) {
  const t = (file?.type || "").toLowerCase();
  if (t.startsWith("image/")) return true;
  const n = (file?.name || "").toLowerCase();
  return /\.(png|jpe?g|webp|gif|bmp|heic|heif|avif|tiff?)$/.test(n);
}

function isImageMedia(m) {
  if (m.content_kind === "photo") return true;
  const n = (m.file_name || attachmentDisplayName(m.text, m.file_name) || "").toLowerCase();
  return /\.(png|jpe?g|webp|gif|bmp|heic|heif|avif)$/.test(n);
}

function isVideoMedia(m) {
  if (m.content_kind === "video") return true;
  const n = (m.file_name || attachmentDisplayName(m.text, m.file_name) || "").toLowerCase();
  return /\.(mp4|mov|webm|mkv|avi|m4v|mpeg)$/.test(n);
}

function mediaCaptionOnly(text) {
  const t = (text || "").trim();
  if (!t) return true;
  if (t.startsWith("📎")) return true;
  return /^Pasted Image/i.test(t);
}

function isSystemMessage(m) {
  if (m.is_system) return true;
  if (isExecutorPanel()) return false;
  return (
    m.is_system ||
    m.content_kind === "payment_reject" ||
    (m.who === "manager" &&
      m.label === "цена") ||
    (m.who === "manager" &&
      /оплата подтверждена|оплата не подтверждена|согласована цена/i.test(m.text || ""))
  );
}

function highlightSearchInHtml(html, query) {
  const q = (query || "").trim();
  if (!q || q.length < 2) return html;
  const low = q.toLowerCase();
  const root = document.createElement("div");
  root.innerHTML = html;
  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.textContent || "";
      const idx = text.toLowerCase().indexOf(low);
      if (idx === -1) return;
      const before = text.slice(0, idx);
      const hit = text.slice(idx, idx + q.length);
      const after = text.slice(idx + q.length);
      const frag = document.createDocumentFragment();
      if (before) frag.appendChild(document.createTextNode(before));
      const mark = document.createElement("mark");
      mark.textContent = hit;
      frag.appendChild(mark);
      if (after) frag.appendChild(document.createTextNode(after));
      node.parentNode?.replaceChild(frag, node);
      return;
    }
    const kids = [...node.childNodes];
    for (const ch of kids) walk(ch);
  };
  walk(root);
  return root.innerHTML;
}

function applyThreadSearchFilter() {
  const q = (threadSearchQuery || "").trim().toLowerCase();
  const meta = $("#chatThreadSearchMeta");
  if (!q || q.length < 2) {
    thread?.querySelectorAll(".msg, .msg-event, .msg-day, .msg-album").forEach((el) => {
      el.classList.remove("msg--search-hide");
    });
    if (meta) meta.textContent = "";
    return;
  }
  let hits = 0;
  thread?.querySelectorAll(".msg, .msg-event, .msg-album").forEach((el) => {
    const text = (el.textContent || "").toLowerCase();
    const ok = text.includes(q);
    el.classList.toggle("msg--search-hide", !ok);
    if (ok) hits += 1;
  });
  thread?.querySelectorAll(".msg-day").forEach((el) => {
    let sib = el.nextElementSibling;
    let any = false;
    while (sib && !sib.classList.contains("msg-day")) {
      if (
        sib.classList.contains("msg") ||
        sib.classList.contains("msg-event") ||
        sib.classList.contains("msg-album")
      ) {
        if (!sib.classList.contains("msg--search-hide")) any = true;
      }
      sib = sib.nextElementSibling;
    }
    el.classList.toggle("msg--search-hide", !any);
  });
  if (meta) meta.textContent = hits ? `Найдено: ${hits}` : "Ничего не найдено";
}

function renderPaymentRejectJournal(app) {
  const box = $("#paymentRejectJournal");
  if (!box) return;
  const hist = app?.payment_reject_history || [];
  if (!hist.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  const rows = [...hist]
    .reverse()
    .map((h) => {
      const when = formatTime(h.at) || "—";
      const client = (h.customer_text || h.note || "").trim();
      const note = (h.note || client).trim();
      return `<li><b>${escapeHtml(when)}</b> — клиенту: «${escapeHtml(client.slice(0, 200))}»${
        note && note !== client
          ? `<br><span class="muted">Заметка: ${escapeHtml(note.slice(0, 200))}</span>`
          : ""
      }</li>`;
    })
    .join("");
  box.innerHTML = `<h3>Отклонения оплаты</h3><ul>${rows}</ul>`;
}

function fileMetaFromMessage(m) {
  return {
    file_id: m.file_id,
    content_url: m.content_url,
    kind: m.content_kind || "file",
    name: attachmentDisplayName(m.text, m.file_name),
    source: "message",
  };
}

/** Расширения документов в Telegram (бейдж = суффикс имени, цвет ≈ категория). */
const FILE_ARCHIVE_EXT_RE =
  /\.(zip|rar|7z|7zip|tar|gz|tgz|tbz2|bz2|xz|lzma|zst|lz|cab|jar|war|ear)$/i;
const FILE_ARCHIVE_COMPOUND_RE = /\.tar\.(gz|bz2|xz|zst)$/i;
const FILE_VIDEO_DOC_RE =
  /\.(mp4|mov|webm|mkv|avi|m4v|mpeg|mpg|wmv|flv|3gp|3g2|ts|mts|ogv|vob)$/i;
const FILE_AUDIO_DOC_RE =
  /\.(mp3|ogg|oga|opus|wav|flac|aac|m4a|wma|mid|midi|aiff?|ape|wv)$/i;
const FILE_INSTALLER_RE =
  /\.(exe|msi|msp|deb|rpm|apk|aab|ipa|appimage|pkg|dmg|run|snap)$/i;
const FILE_DISK_RE = /\.(iso|img|vhd|vmdk|toast|cue|bin)$/i;
const FILE_EBOOK_RE = /\.(epub|mobi|azw3?|fb2|djvu|cbr|cbz|prc)$/i;
const FILE_IMAGE_DOC_RE =
  /\.(png|jpe?g|gif|webp|bmp|tif|tiff|svg|psd|ai|heic|heif|avif|ico|icns)$/i;
const FILE_FONT_RE = /\.(ttf|otf|woff2?|eot)$/i;
const FILE_WORD_RE = /\.(docx?|dotx?|rtf|odt|ott|pages)$/i;
const FILE_SHEET_RE = /\.(xlsx?|xlsm|ods|csv|tsv|numbers)$/i;
const FILE_SLIDES_RE = /\.(pptx?|pptm|odp|otp|key)$/i;
const FILE_CODE_RE =
  /\.(json|xml|ya?ml|html?|xhtml|css|jsx?|tsx?|mjs|cjs|py|pyw|java|kt|kts|scala|swift|go|rs|rb|php|pl|sh|bash|zsh|fish|ps1|bat|cmd|sql|sqlite|lua|dart|vue|svelte|cs|cpp|cxx|c|h|hpp|m|mm|gradle|cmake|toml|proto|graphql|gql|tex|rst|wasm)$/i;
const FILE_TEXT_DOC_RE = /\.(txt|md|markdown|log|ini|cfg|conf|env|properties)$/i;

function fileExtLabel(name) {
  const base = (name || "file").trim();
  if (!base) return "FILE";
  const lower = base.toLowerCase();
  if (FILE_ARCHIVE_COMPOUND_RE.test(lower)) {
    const m = lower.match(/\.tar\.([a-z0-9]+)$/i);
    if (m) {
      const tail = m[1].toUpperCase();
      return tail.length <= 4 ? tail : tail.slice(0, 4);
    }
  }
  if (/\.tgz$/i.test(lower)) return "TGZ";
  if (/\.tbz2$/i.test(lower)) return "BZ2";
  const m = base.match(/\.([a-z0-9]{1,12})$/i);
  if (!m) return "FILE";
  let ext = m[1].toUpperCase();
  if (ext === "7ZIP") ext = "7Z";
  if (ext.length > 5) ext = ext.slice(0, 5);
  return ext;
}

function fileAttachmentVisual(name, contentKind) {
  const n = name || "";
  const lower = n.toLowerCase();
  let type = "document";
  if (contentKind === "video" || FILE_VIDEO_DOC_RE.test(lower)) {
    type = "video";
  } else if (FILE_AUDIO_DOC_RE.test(lower)) {
    type = "audio";
  } else if (
    FILE_ARCHIVE_EXT_RE.test(lower) ||
    FILE_ARCHIVE_COMPOUND_RE.test(lower) ||
    /\.torrent$/i.test(lower)
  ) {
    type = "archive";
  } else if (FILE_INSTALLER_RE.test(lower)) {
    type = "installer";
  } else if (FILE_DISK_RE.test(lower)) {
    type = "disk";
  } else if (FILE_EBOOK_RE.test(lower)) {
    type = "ebook";
  } else if (/\.pdf$/i.test(lower)) {
    type = "pdf";
  } else if (FILE_IMAGE_DOC_RE.test(lower)) {
    type = "image";
  } else if (FILE_FONT_RE.test(lower)) {
    type = "font";
  } else if (FILE_SHEET_RE.test(lower)) {
    type = "sheet";
  } else if (FILE_SLIDES_RE.test(lower)) {
    type = "slides";
  } else if (FILE_WORD_RE.test(lower)) {
    type = "word";
  } else if (FILE_CODE_RE.test(lower)) {
    type = "code";
  } else if (FILE_TEXT_DOC_RE.test(lower)) {
    type = "text";
  }

  const hints = {
    video: "Видео",
    audio: "Аудио",
    archive: "Архив",
    installer: "Программа",
    disk: "Образ диска",
    ebook: "Книга",
    pdf: "PDF",
    image: "Изображение",
    font: "Шрифт",
    word: "Документ",
    sheet: "Таблица",
    slides: "Презентация",
    code: "Файл",
    text: "Текст",
    document: "Документ",
  };
  return {
    ext: fileExtLabel(n),
    hint: hints[type] || "Документ",
    thumbMod: `msg-file__thumb--${type}`,
    cardMod: `msg-file--${type}`,
  };
}

function parseAttachmentSizeLabel(text) {
  const t = text || "";
  const m = t.match(/·\s*([\d.,]+\s*(?:KB|КБ|MB|МБ|GB|ГБ|B|байт)?)/i);
  return m ? m[1].replace(/\s+/g, " ").trim() : "";
}

function createTelegramStyleFileCard(meta, m) {
  const card = document.createElement("button");
  card.type = "button";
  const displayName = meta.name || "файл";
  const vis = fileAttachmentVisual(displayName, meta.kind);
  card.className = `msg-file ${vis.cardMod}`;
  const ext = vis.ext;
  const extLong = ext.length >= 4 ? " msg-file__ext--long" : "";
  const size = parseAttachmentSizeLabel(m?.text);
  const sizeLine = size ? `${vis.hint} · ${size}` : vis.hint;
  card.innerHTML = `
    <span class="msg-file__thumb ${vis.thumbMod}" aria-hidden="true">
      <span class="msg-file__ext${extLong}">${escapeHtml(ext)}</span>
    </span>
    <span class="msg-file__body">
      <span class="msg-file__name">${escapeHtml(displayName)}</span>
      <span class="msg-file__size">${escapeHtml(sizeLine)}</span>
      <span class="msg-file__actions">
        ${
          canPreviewFileMeta(meta)
            ? '<span class="msg-file__action msg-file__action--view">Просмотр</span>'
            : ""
        }
        <span class="msg-file__action msg-file__action--dl">Скачать</span>
      </span>
    </span>`;
  const previewable = canPreviewFileMeta(meta);
  card.title = previewable
    ? `${displayName} — просмотр или скачивание`
    : `${displayName} — скачать`;
  card.addEventListener("click", (e) => {
    e.stopPropagation();
    if (e.target.closest(".msg-file__action--view")) {
      if (previewable) openFileViewer(meta);
      return;
    }
    if (e.target.closest(".msg-file__action--dl")) {
      downloadFileMeta(meta);
      return;
    }
    if (previewable) openFileViewer(meta);
    else downloadFileMeta(meta);
  });
  bindFileContextMenu(card, meta, m);
  return card;
}

function buildChatBlocks(messages) {
  const blocks = [];
  let i = 0;
  while (i < messages.length) {
    const m = messages[i];
    if (isSystemMessage(m)) {
      blocks.push({ type: "system", m });
      i += 1;
      continue;
    }
    if (m.file_id && m.content_url && isImageMedia(m) && (m.media_group_id || mediaCaptionOnly(m.text))) {
      const group = [m];
      let j = i + 1;
      while (j < messages.length) {
        const nxt = messages[j];
        if (isSystemMessage(nxt) || nxt.who !== m.who) break;
        if (!nxt.file_id || !nxt.content_url || !isImageMedia(nxt) || (m.media_group_id ? nxt.media_group_id !== m.media_group_id : (nxt.media_group_id || !mediaCaptionOnly(nxt.text)))) {
          break;
        }
        const t0 = new Date(m.at).getTime();
        const t1 = new Date(nxt.at).getTime();
        if (Number.isFinite(t0) && Number.isFinite(t1) && Math.abs(t1 - t0) > 180000) break;
        group.push(nxt);
        j += 1;
      }
      if (group.length >= 2) {
        blocks.push({ type: "album", who: m.who, at: m.at, items: group });
        i = j;
        continue;
      }
    }
    blocks.push({ type: "msg", m });
    i += 1;
  }
  return blocks;
}

async function loadMessageThumb(img, meta, chatMsg) {
  try {
    const url = await getFileObjectUrl(meta.content_url);
    img.src = url;
    img.classList.remove("msg__thumb-skel");
    img.onclick = () => openFileViewer(meta);
    img.title = "Открыть · ПКМ — меню";
    bindChatImage(img, meta, chatMsg);
  } catch {
    img.alt = "Не удалось загрузить";
  }
}

async function loadMessageVideo(video, meta) {
  try {
    const url = await getFileObjectUrl(meta.content_url);
    video.src = url;
    video.addEventListener("click", () => openFileViewer(meta));
  } catch {
    /* keep empty */
  }
}

function appendMediaToMessage(el, m) {
  const meta = fileMetaFromMessage(m);
  el._fileMeta = meta;
  el._chatMsg = m;
  if (isImageMedia(m)) {
    el.classList.add("msg--has-media");
    const wrap = document.createElement("div");
    wrap.className = "msg__thumb-wrap";
    const img = document.createElement("img");
    img.className = "msg__thumb msg__thumb-skel";
    img.alt = meta.name || "фото";
    wrap.appendChild(img);
    el.appendChild(wrap);
    loadMessageThumb(img, meta, m);
    return;
  }
  if (isVideoMedia(m)) {
    el.classList.add("msg--has-media");
    const video = document.createElement("video");
    video.className = "msg__video";
    video.controls = true;
    video.playsInline = true;
    video.preload = "metadata";
    el.appendChild(video);
    loadMessageVideo(video, meta);
    return;
  }
  el.classList.add("msg--has-media");
  el.appendChild(createTelegramStyleFileCard(meta, m));
}

function renderAlbumBlock(block) {
  const el = document.createElement("div");
  const isClient = block.who === "client";
  el.className = `msg-album ${isClient ? "msg-album--client" : "msg-album--manager"}`;
  const who = isClient ? (isExecutorPanel() ? "Исполнитель" : "Клиент") : "Менеджер";
  const items = block.items;
  const gridCls =
    items.length === 2
      ? "msg-album__grid msg-album__grid--2"
      : items.length === 3
        ? "msg-album__grid msg-album__grid--3"
        : items.length === 4
          ? "msg-album__grid msg-album__grid--4"
          : "msg-album__grid msg-album__grid--n";
  const show = items.length > 4 ? items.slice(0, 4) : items;
  const extra = items.length > 4 ? items.length - 3 : 0;
  const metaEl = document.createElement("div");
  metaEl.className = "msg__meta";
  metaEl.textContent = `${who} · ${formatTime(block.at)}`;
  el.appendChild(metaEl);
  const caption = items.map(m => (m.text || "").trim()).filter(t => t && !mediaCaptionOnly(t)).join("\n");
  if (caption) { const body = document.createElement("div"); body.className = "msg__body-text"; body.textContent = caption; el.appendChild(body); }
  const grid = document.createElement("div");
  grid.className = gridCls;
  show.forEach((m, idx) => {
    const cell = document.createElement("div");
    cell.className = "msg-album__cell";
    const img = document.createElement("img");
    img.className = "msg__thumb-skel";
    img.alt = attachmentDisplayName(m.text, m.file_name) || "фото";
    cell.appendChild(img);
    if (extra > 0 && idx === show.length - 1) {
      const more = document.createElement("span");
      more.className = "msg-album__more";
      more.textContent = `+${extra}`;
      cell.appendChild(more);
    }
    grid.appendChild(cell);
    const meta = fileMetaFromMessage(m);
    loadMessageThumb(img, meta, m);
  });
  el.appendChild(grid);
  if (isClient && items[0]) bindClientMessageMenu(el, items[0]);
  return el;
}

function sentAttachmentsMessage(files, { grouped }) {
  const n = files.length;
  if (n === 1) {
    return isImageFile(files[0])
      ? "Фото отправлено"
      : "Файл отправлен клиенту";
  }
  const allPhotos = files.every(isImageFile);
  if (allPhotos) {
    return grouped ? `Альбом: ${n} фото` : `Отправлено ${n} фото`;
  }
  const mod10 = n % 10;
  const mod100 = n % 100;
  let word = "файлов";
  if (mod10 === 1 && mod100 !== 11) word = "файл";
  else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) word = "файла";
  return grouped
    ? `Альбом: ${n} ${word}`
    : `Отправлено ${n} ${word}`;
}

function confirmAction(message) {
  return new Promise((resolve) => {
    if (tg?.showConfirm) {
      tg.showConfirm(message, (ok) => resolve(!!ok));
    } else {
      resolve(window.confirm(message));
    }
  });
}

function setBusy(on) {
  document.body.classList.toggle("is-busy", !!on);
}

function attachmentFileKey(file) {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

function formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function renderAttachTray() {
  const tray = $("#attachTray");
  const list = $("#attachTrayList");
  const title = $("#attachTrayTitle");
  const groupBox = $("#attachGroup");
  if (!tray || !list) return;
  const n = pendingAttachments.length;
  if (!n) {
    tray.classList.add("hidden");
    list.innerHTML = "";
    if (title) title.textContent = "Выбрано 0 файлов";
    syncComposer();
    return;
  }
  tray.classList.remove("hidden");
  const word =
    n % 10 === 1 && n % 100 !== 11
      ? "файл"
      : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20)
        ? "файла"
        : "файлов";
  if (title) title.textContent = `Выбрано ${n} ${word}`;
  if (groupBox) {
    const wasDisabled = groupBox.disabled;
    groupBox.disabled = n < 2;
    if (n < 2) {
      groupBox.checked = false;
    } else if (wasDisabled) {
      groupBox.checked = true;
    }
  }
  list.innerHTML = pendingAttachments
    .map((item) => {
      const name = escapeHtml(item.file.name || "файл");
      const size = escapeHtml(formatFileSize(item.file.size));
      const n = (item.file.name || "").toLowerCase();
      let icon = "📎";
      if (isImageFile(item.file)) icon = "🖼";
      else if ((item.file.type || "").startsWith("video/") || /\.(mp4|mov|webm)$/i.test(n)) icon = "🎬";
      else if (/\.(zip|rar|7z)$/i.test(n)) icon = "📦";
      return `<li class="attach-tray__item">
        <span class="attach-tray__icon">${icon}</span>
        <span class="attach-tray__meta">
          <span class="attach-tray__name">${name}</span>
          <span class="attach-tray__size">${size}</span>
        </span>
        <button type="button" class="attach-tray__remove" data-attach-id="${escapeHtml(item.id)}" aria-label="Убрать">×</button>
      </li>`;
    })
    .join("");
  syncComposer();
}

function clearPendingAttachment() {
  pendingAttachments = [];
  const fi = $("#fileInput");
  if (fi) fi.value = "";
  renderAttachTray();
}

function removePendingAttachment(id) {
  pendingAttachments = pendingAttachments.filter((x) => x.id !== id);
  if (!pendingAttachments.length) {
    const fi = $("#fileInput");
    if (fi) fi.value = "";
  }
  renderAttachTray();
}

let fileDragDepth = 0;

function dataTransferHasFiles(dt) {
  if (!dt) return false;
  const types = [...(dt.types || [])];
  if (types.includes("Files") || types.includes("application/x-moz-file")) {
    return true;
  }
  if (dt.items?.length) {
    return [...dt.items].some((it) => it.kind === "file");
  }
  return !!(dt.files && dt.files.length);
}

function filesFromDataTransfer(dt) {
  const direct = [...(dt?.files || [])].filter(
    (f) => f && f.name && (f.size > 0 || /\.\w{1,12}$/i.test(f.name))
  );
  if (direct.length) return direct;
  const out = [];
  for (const item of dt?.items || []) {
    if (item.kind !== "file") continue;
    const f = item.getAsFile();
    if (f?.name) out.push(f);
  }
  return out;
}

function canAcceptDroppedFiles() {
  const app = selectedApp();
  return (
    selectedId &&
    app?.can_act &&
    chatActive &&
    !chatActive.classList.contains("hidden")
  );
}

let lastClipboardPasteAt = 0;

async function pasteFromSystemClipboard() {
  const now = Date.now();
  if (now - lastClipboardPasteAt < 350) return false;
  if (anyDialogOpen()) return false;
  if (!document.body.classList.contains("chat-open")) return false;
  if (!canAcceptDroppedFiles()) {
    toast("Возьмите заявку в работу, чтобы вставлять файлы", 2800);
    return false;
  }
  if (!navigator.clipboard?.read) return false;
  try {
    const items = await navigator.clipboard.read();
    const files = [];
    for (const item of items) {
      const type =
        item.types.find((t) => t.startsWith("image/")) ||
        (item.types.includes("image/png") ? "image/png" : null);
      if (!type) continue;
      const blob = await item.getType(type);
      const ext =
        type === "image/jpeg" ? "jpg" : type.split("/")[1]?.slice(0, 5) || "png";
      files.push(
        normalizePickedFile(
          new File([blob], `paste_${Date.now()}.${ext}`, {
            type: blob.type || type,
          })
        )
      );
    }
    if (!files.length) {
      for (const item of items) {
        if (!item.types.includes("text/plain")) continue;
        const blob = await item.getType("text/plain");
        const text = (await blob.text()).trim();
        if (looksLikeLocalPath(text)) {
          notifyLocalPathInsteadOfFile();
          return true;
        }
      }
      return false;
    }
    lastClipboardPasteAt = now;
    addPendingFiles(files);
    toast(
      files.length === 1 ? "Фото вставлено из буфера" : `Вставлено файлов: ${files.length}`,
      2200
    );
    return true;
  } catch (e) {
    if (e?.name === "NotAllowedError") {
      toast("Нет доступа к буферу — используйте 📎", 3500);
    }
    return false;
  }
}

function initComposerPaste() {
  const onPaste = async (e) => {
    if (anyDialogOpen()) return;
    if (!document.body.classList.contains("chat-open")) return;
    if (interceptLocalPathPaste(e)) return;
    if (!canAcceptDroppedFiles()) return;
    let files = filesFromClipboard(e.clipboardData).map(normalizePickedFile);
    if (files.length) {
      e.preventDefault();
      e.stopPropagation();
      addPendingFiles(files);
      toast(
        files.length === 1 ? "Фото из буфера добавлено" : `Из буфера: ${files.length} файла`,
        1800
      );
      return;
    }
    const handled = await pasteFromSystemClipboard();
    if (handled) {
      e.preventDefault();
      e.stopPropagation();
    }
  };
  for (const el of [input, composer, chatActive, thread, document]) {
    el?.addEventListener("paste", onPaste, true);
  }
}

function initChatFileDrop() {
  const zone = chatActive;
  if (!zone) return;

  const resetDrag = () => {
    fileDragDepth = 0;
    zone.classList.remove("is-file-drag", "is-file-drag--deny");
  };

  const showDragState = () => {
    if (!document.body.classList.contains("chat-open")) return;
    if (canAcceptDroppedFiles()) {
      zone.classList.add("is-file-drag");
      zone.classList.remove("is-file-drag--deny");
    } else {
      zone.classList.add("is-file-drag", "is-file-drag--deny");
    }
  };

  const onDragEnter = (e) => {
    if (!dataTransferHasFiles(e.dataTransfer)) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    fileDragDepth += 1;
    if (fileDragDepth === 1) showDragState();
  };

  const onDragOver = (e) => {
    if (!dataTransferHasFiles(e.dataTransfer)) return;
    e.preventDefault();
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = canAcceptDroppedFiles() ? "copy" : "none";
    }
  };

  const onDragLeave = (e) => {
    if (!dataTransferHasFiles(e.dataTransfer)) return;
    fileDragDepth = Math.max(0, fileDragDepth - 1);
    if (fileDragDepth === 0) resetDrag();
  };

  const onDrop = (e) => {
    if (!dataTransferHasFiles(e.dataTransfer)) return;
    e.preventDefault();
    e.stopPropagation();
    resetDrag();
    if (!document.body.classList.contains("chat-open")) return;
    if (!canAcceptDroppedFiles()) {
      toast(selectedApp()?.act_tip || "Сначала возьмите заявку в работу");
      return;
    }
    const files = filesFromDataTransfer(e.dataTransfer);
    if (!files.length) {
      toast("Не удалось прочитать файлы");
      return;
    }
    addPendingFiles(files);
  };

  for (const target of [document, zone, composer, thread].filter(Boolean)) {
    target.addEventListener("dragenter", onDragEnter, true);
    target.addEventListener("dragover", onDragOver, true);
    target.addEventListener("dragleave", onDragLeave, true);
    target.addEventListener("drop", onDrop, true);
  }

  window.addEventListener("dragend", resetDrag, false);
}

function addPendingFiles(fileList) {
  if (!fileList?.length) return;
  const seen = new Set(pendingAttachments.map((x) => attachmentFileKey(x.file)));
  let added = 0;
  for (let file of fileList) {
    file = normalizePickedFile(file);
    if (pendingAttachments.length >= MAX_ATTACH_FILES) {
      toast(`Не больше ${MAX_ATTACH_FILES} файлов за раз`);
      break;
    }
    const key = attachmentFileKey(file);
    if (seen.has(key)) continue;
    if (file.size > MAX_ATTACH_BYTES) {
      toast(`${file.name || "Файл"}: больше 20 МБ`);
      continue;
    }
    seen.add(key);
    pendingAttachments.push({
      id:
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      file,
    });
    added += 1;
  }
  if (!added && fileList.length) {
    toast("Файлы уже в списке или лимит достигнут");
  }
  renderAttachTray();
  if (input && !input.disabled) input.focus();
}

let composerSending = false;
function syncComposer() {
  const app = selectedApp();
  const canChat = !!(selectedId && app?.can_act && !(isExecutorPanel() && app?.is_archived));
  const hasText = !!(input?.value.trim());
  const hasFile = pendingAttachments.length > 0;
  if (btnSend) btnSend.disabled = composerSending || !canChat || (!hasText && !hasFile);
}

function hookMainButton() {
  tg?.MainButton?.hide?.();
}

function syncMainButton() {
  tg?.MainButton?.hide?.();
}

async function apiForm(path, formData, { timeoutMs = 120000 } = {}) {
  const headers = buildAuthHeaders();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res;
  try {
    res = await fetch(apiUrl(path), {
      method: "POST",
      headers,
      body: formData,
      signal: ctrl.signal,
    });
  } catch (e) {
    if (e.name === "AbortError") {
      throw new Error("Таймаут отправки файла");
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json")
    ? await res.json().catch(() => ({}))
    : {};
  if (!res.ok) {
    noteApiFailure();
    throw new Error(parseApiError(data, res.statusText || "Ошибка отправки файла"));
  }
  noteApiSuccess();
  return data;
}

function selectedApp() {
  return applications.find((x) => x.id === selectedId);
}

function sortedApplications() {
  const list = [...applications];
  list.sort((a, b) => {
    if (isOrderPanel() && (a.status === "quality_review") !== (b.status === "quality_review")) return a.status === "quality_review" ? -1 : 1;
    if (isOrderPanel() && !!a.executor_acceptance_unread !== !!b.executor_acceptance_unread) return a.executor_acceptance_unread ? -1 : 1;
    if (isOrderPanel() && !!a.executor_unread !== !!b.executor_unread) return a.executor_unread ? -1 : 1;
    const au = a.needs_payment_verify ? 1 : 0;
    const bu = b.needs_payment_verify ? 1 : 0;
    if (bu !== au) return bu - au;
    const as = a.is_unclaimed ? 1 : 0;
    const bs = b.is_unclaimed ? 1 : 0;
    if (listScope === "new" && bs !== as) return bs - as;
    return 0;
  });
  return list;
}

function appMatchesFilter(a) {
  if (isOrderPanel() && listScope === "archive") {
    if (listFilter === "pay_verify") return a.archive_outcome === "success";
    if (listFilter === "pay_setup") return a.archive_outcome === "refused";
    return true;
  }
  if (listFilter === "payout") return a.status === "payout_pending";
  if (listFilter === "pay_verify") return a.needs_payment_verify;
  if (listFilter === "pay_wait") return a.needs_awaiting_transfer;
  if (listFilter === "pay_setup") return a.needs_payment_setup;
  if (listFilter === "unclaimed") return a.is_unclaimed;
  return true;
}

function appMatchesQuery(a, q) {
  if (!q) return true;
  const hay = [
    a.id,
    a.id_short,
    a.topic,
    a.work_type,
    a.status,
    a.status_label,
    a.last_preview,
    a.description,
    a.customer_telegram_id,
    ...(a.queue_badges || []),
  ]
    .filter((x) => x != null && x !== "")
    .join(" ")
    .toLowerCase();
  return q.split(/\s+/).every((token) => hay.includes(token));
}

function filteredApplications() {
  const q = listQuery.trim().toLowerCase();
  return sortedApplications().filter(
    (a) => appMatchesFilter(a) && appMatchesQuery(a, q)
  );
}

function updateSearchMeta(shown, total) {
  const el = $("#searchMeta");
  if (!el) return;
  const hasFilter = listFilter !== "all" || listQuery.trim();
  if (!hasFilter && !crossScopeSearch) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  let text = `Показано ${shown} из ${total}`;
  if (crossScopeSearch) text += " · поиск по всем вкладкам";
  el.textContent = text;
  el.classList.remove("hidden");
}

function goBackToAppList() {
  persistComposerDraft();
  setChatSearchOpen(false);
  document.body.classList.remove("chat-open");
  selectedId = null;
  clearPendingAttachment();
  stopChatPoll();
  closeFileLightbox();
  chatActive.classList.add("hidden");
  chatEmpty.classList.remove("hidden");
  chatActHint?.classList.add("hidden");
  receiptBar?.classList.add("hidden");
  clearFileCache();
  tg?.MainButton?.hide();
  renderOrderStrip(null);
  renderAppList();
}

function updateScopeTabs() {
  const payoutChip = document.querySelector('.chip[data-filter="payout"]');
  if (payoutChip) payoutChip.textContent = `Выплаты${counts.payout ? ` (${counts.payout})` : ""}`;
  const map = {
    attention: "#countAttention",
    new: "#countNew",
    mine: "#countMine",
    archive: "#countArchive",
  };
  for (const [k, sel] of Object.entries(map)) {
    const el = $(sel);
    if (!el) continue;
    const n = counts[k];
    el.textContent = n ? `(${n})` : "";
  }
  document.querySelectorAll(".tab[data-scope]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.scope === listScope);
  });
}

function renderAppList() {
  appList.innerHTML = "";
  const filtered = filteredApplications();
  if (!applications.length) {
    appList.innerHTML = `<p class="muted" style="padding:0.5rem">${scopeEmptyText(listScope)}</p>`;
    updateSearchMeta(0, 0);
    return;
  }
  if (!filtered.length) {
    appList.innerHTML =
      `<p class="muted" style="padding:0.5rem">Нет ${isOrderPanel() ? "заказов" : "заявок"} по фильтру. Сбросьте поиск или смените вкладку.</p>`;
    updateSearchMeta(0, applications.length);
    return;
  }
  updateSearchMeta(filtered.length, applications.length);
  for (const a of filtered) {
    const btn = document.createElement("button");
    btn.type = "button";
    let cls = "app-card" + (a.id === selectedId ? " active" : "");
    if (a.needs_payment_verify || (a.entity === "order" && a.status === "quality_review")) cls += " app-card--urgent";
    if (a.claimed_by_other) cls += " app-card--locked";
    btn.className = cls;
    const action = cardNextAction(a);
    const waitAt = isExecutorPanel() ? a.executor_last_message_at : a.last_client_at;
    const wait = clientWaitLabel(waitAt);
    const waitMin = waitAt
      ? Math.floor((Date.now() - new Date(waitAt).getTime()) / 60000)
      : 0;
    const waitHot = waitMin >= 30 || !!a.needs_payment_verify;
    const foot = [];
    if (a.entity === "order" && a.status === "quality_review") foot.push('<span class="badge badge--unread">Работа ждёт проверки</span>');
    if (a.entity === "order" && a.executor_acceptance_unread) foot.push('<span class="badge badge--unread">Исполнитель принял заказ</span>');
    if (a.entity === "order" && a.executor_unread) foot.push(`<span class="badge badge--unread">Исполнитель: ${Number(a.executor_unread)} новых</span>`);
    if (action && !(a.executor_acceptance_unread && action === "Исполнитель принял заказ") && !(a.status === "quality_review" && action === "Проверить работу")) {
      foot.push(`<span class="badge badge--action">${escapeHtml(action)}</span>`);
    }
    if (wait) {
      foot.push(
        `<span class="app-card__wait${waitHot ? " app-card__wait--hot" : ""}">${escapeHtml(wait)}</span>`
      );
    }
    if (isAppUnread(a) && !action) {
      foot.push('<span class="badge badge--unread">новое</span>');
    }
    if (isOrderPanel() && a.claimed_by_me) {
      cls += " app-card--mine";
    }
    btn.innerHTML = `
      <div class="app-card__head">
        <code class="app-card__id">${a.id_short}</code>
        <span class="app-card__status">${escapeHtml(a.status_label)}</span>
      </div>
      <div class="app-card__title">${escapeHtml(a.work_type)} — ${escapeHtml(a.topic)}</div>
      ${foot.length ? `<div class="app-card__foot">${foot.join("")}</div>` : ""}
    `;
    btn.addEventListener("click", () => selectApp(a.id));
    appList.appendChild(btn);
  }
}

function renderOrderStrip(app) {
  const strip = $("#orderStrip");
  if (!strip) return;
  if (!app) {
    strip.classList.add("hidden");
    strip.innerHTML = "";
    return;
  }
  strip.classList.remove("hidden");
  const desc = (app.description || "").trim();
  const filesLine =
    app.attachments_count > 0
      ? `<span class="order-strip__item"><b>В ТЗ</b> ${app.attachments_count} файл(ов)</span>`
      : "";
  const parts =
    app.payment_stages?.length
      ? `<span class="order-strip__item"><b>Этап</b> ${app.current_stage + 1} из ${app.payment_stages.length} · ${escapeHtml(app.payment_stages[app.current_stage].description)}</span>`
      : app.parts_count > 1
      ? `<span class="order-strip__item"><b>Частей</b> ${app.parts_count}</span>`
      : "";
  const wait = clientWaitLabel(app.last_client_at);
  const price =
    app.price_rub != null && app.price_rub > 0
      ? `<span class="order-strip__item"><b>К оплате</b> ${Number(app.price_rub).toLocaleString("ru-RU")} ₽</span>`
      : "";
  const reqShort = (app.payment_requisites || "").trim();
  const reqBlock = reqShort
    ? `<p class="order-strip__desc muted">${escapeHtml(reqShort.length > 120 ? `${reqShort.slice(0, 120)}…` : reqShort)}</p>`
    : "";
  const payout = app.can_act && app.entity === "order" ? app.payout : null;
  const payoutLabels = {pending: "Ожидаем реквизиты", amount_pending: "Нужно уточнить сумму", requisites_review: "Исполнитель проверяет реквизиты", requisites_confirmed: "Можно переводить", paid: "Выплата отмечена"};
  const payoutAmount = payout?.amount_kopecks != null ? `${(payout.amount_kopecks / 100).toLocaleString("ru-RU")} ₽` : "не указана";
  const payoutBlock = payout ? `<div class="executor-accepted-banner payout-banner"><div class="payout-details"><b>💳 Выплата исполнителю: ${escapeHtml(payoutAmount)}</b><br>${escapeHtml(payoutLabels[payout.status] || payout.status)}${payout.paid_at ? ` · ${escapeHtml(formatTime(payout.paid_at))}` : ""}${payout.receipt_pending ? " · чек ожидает отправки" : ""}${payout.requisites ? `<br>Реквизиты: ${escapeHtml(payout.requisites)}` : ""}</div><div class="payout-actions">${payout.status === "requisites_confirmed" ? `<label class="pill-btn">📎 ${payout.has_draft ? "Заменить чек" : "Приложить чек"}<input id="payoutReceiptInput" type="file" accept="image/*,.pdf" hidden></label>` : ""}${payout.has_draft ? `<button type="button" class="pill-btn" id="payoutViewDraft">Просмотреть чек</button><button type="button" class="pill-btn" id="payoutConfirm">Подтвердить перевод</button><button type="button" class="pill-btn" id="payoutDiscard">Удалить черновик</button>` : ""}${payout.has_receipt ? `<button type="button" class="pill-btn" id="payoutViewPaid">Чек выплаты</button>` : ""}</div><div id="payoutConfirmInline" class="payout-confirm hidden"><b>Подтвердите выполненный перевод ${escapeHtml(payoutAmount)}</b><span>Заказ перейдёт в архив, а чек будет отправлен исполнителю.</span><div class="payout-actions"><button type="button" class="pill-btn pill-btn--accent" id="payoutConfirmYes">Перевод выполнен</button><button type="button" class="pill-btn" id="payoutConfirmCancel">Назад</button></div></div></div>` : "";
  const openDispute = app.can_act && (app.disputes || []).find(d => d.status === "open");
  const disputeBlock = openDispute ? `<div class="executor-accepted-banner"><div><b>⚠️ Открыт спор заказчика</b><br>${escapeHtml(openDispute.reason || "")}<br><small>Выдача и выплата приостановлены.</small><br><textarea id="disputeDecision" rows="2" maxlength="2000" placeholder="Решение для заказчика"></textarea><button type="button" class="pill-btn" id="resolveDispute">Сохранить решение и закрыть спор</button></div></div>` : "";
  const reassignmentBlock = app.can_act && app.status === "reassignment_pending" ? `<div class="executor-accepted-banner"><div><b>⚠️ Исполнитель не может выполнить заказ</b><br>${escapeHtml(app.reassignment_reason || "")}<br><button type="button" class="pill-btn" id="reassignExecutor">Переназначить исполнителя</button><button type="button" class="pill-btn" id="resumeExecutor">Оставить исполнителя</button></div></div>` : "";
  const reviewBlock = app.entity === "order" && app.can_act && app.status === "quality_review" && app.work_submissions_count ? `<div class="executor-accepted-banner work-attention"><div><b>📥 Исполнитель сдал работу на проверку</b><br>Проверьте файлы последней версии и примите работу или верните на доработку.</div><button type="button" class="pill-btn" id="openWorkReviewBanner">Проверить работу</button></div>` : "";
  const deliveredCount = Number(app.work_delivered_count || 0), totalWorkFiles = Number(app.work_file_count || 0);
  const deliveryBlock = app.entity === "order" && app.can_act && app.status === "quality_accepted" ? (deliveredCount ? `<div class="executor-accepted-banner"><div><b>📦 ${deliveredCount === totalWorkFiles ? "Файлы переданы заказчику" : "Часть файлов передана заказчику"} · ${deliveredCount} из ${totalWorkFiles}</b><br>${deliveredCount < totalWorkFiles ? "Можно передать остальные файлы или запросить приёмку переданных." : "Теперь запросите приёмку заказчика."}</div><button type="button" class="pill-btn" id="openWorkReviewBanner">Файлы работы</button></div>` : `<div class="executor-accepted-banner"><div><b>✅ Работа принята менеджером</b><br>Выберите файлы и передайте их заказчику. Затем запросите приёмку.</div><button type="button" class="pill-btn" id="openWorkReviewBanner">Передать файлы</button></div>`) : "";
  strip.innerHTML = `
    ${reassignmentBlock}
    ${disputeBlock}
    ${payoutBlock}
    ${reviewBlock}
    ${deliveryBlock}
    ${app.entity === "order" && app.executor_acceptance_unread && app.can_act ? `<div class="executor-accepted-banner"><span>✅ Исполнитель принял заказ${app.executor_accepted_at ? ` · ${escapeHtml(formatTime(app.executor_accepted_at))}` : ""}. Работа началась.</span><button type="button" class="pill-btn" id="ackExecutorAcceptance">Понятно</button></div>` : ""}
    <div class="order-strip__grid">
      <span class="order-strip__item"><b>Статус</b> ${escapeHtml(app.status_label)}</span>
      ${price}
      ${filesLine}
      <span class="order-strip__item"><b>Создана</b> ${escapeHtml(formatTime(app.created_at) || "—")}</span>
      ${wait && !isExecutorPanel() ? `<span class="order-strip__item order-strip__item--wait"><b>Клиент</b> ${escapeHtml(wait)}</span>` : ""}
      ${parts}
      ${app.entity === "order" ? `<span class="order-strip__item"><b>Срок</b> ${escapeHtml(app.deadline_at ? formatMoscowDeadline(app.deadline_at) : "не установлен")}</span>` : ""}
      ${app.entity === "order" && app.executor_last_message_at ? `<span class="order-strip__item"><b>Чат исполнителя</b> ${escapeHtml(formatTime(app.executor_last_message_at))}</span>` : ""}
    </div>
    ${
      desc
        ? `<p class="order-strip__desc">${escapeHtml(desc.length > 160 ? `${desc.slice(0, 160)}…` : desc)}</p>`
        : '<p class="order-strip__desc muted">Описание не указано.</p>'
    }
    ${reqBlock}
  `;
  $("#openWorkReviewBanner")?.addEventListener("click", () => $("#btnWorkReview")?.click());
  $("#resumeExecutor")?.addEventListener("click", async () => {
    if (!(await confirmAction("Оставить исполнителя и возобновить работу? Предварительно согласуйте это в переписке."))) return;
    try { await api(`/api/manager/orders/${app.id}/resume-executor`, {method: "POST", body: "{}"}); toast("Работа возобновлена"); await loadApps({force: true}); } catch (e) { showActionError(e); }
  });
  $("#reassignExecutor")?.addEventListener("click", async () => {
    if (!(await confirmAction("Снять текущего исполнителя и отправить предложения другим?"))) return;
    try { await api(`/api/manager/orders/${app.id}/reassign`, {method: "POST", body: "{}"}); toast("Ищем нового исполнителя"); await loadApps({force: true}); } catch (e) { showActionError(e); }
  });
  $("#resolveDispute")?.addEventListener("click", async () => {
    const decision = $("#disputeDecision").value.trim();
    if (decision.length < 5) { toast("Опишите решение: не менее 5 символов"); return; }
    if (!(await confirmAction("Закрыть спор? Выдача и выплата снова станут доступны."))) return;
    try { await api(`/api/manager/orders/${app.id}/disputes/${openDispute.id}/resolve`, {method: "POST", body: JSON.stringify({decision})}); toast("Спор закрыт"); await loadApps({force: true}); } catch (e) { showActionError(e); }
  });
  const payoutBase = `/api/manager/orders/${app.id}/payout`;
  const refreshPayout = async () => { const updated = await api(`/api/manager/orders/${app.id}`); Object.assign(app, updated); renderOrderStrip(app); renderAppList(); };
  $("#payoutReceiptInput")?.addEventListener("change", async (event) => {
    const file = event.target.files?.[0]; if (!file) return;
    try { const form = new FormData(); form.append("file", file); await apiForm(`${payoutBase}/receipt`, form); await refreshPayout(); toast("Чек сохранён как черновик. Проверьте и подтвердите перевод."); } catch (e) { showActionError(e); }
  });
  const openPayoutReceipt = async (kind) => { try { const blob = await fetchFileBlob(`${payoutBase}/receipt/${kind}`); const url = URL.createObjectURL(blob), a = document.createElement("a"); a.href = url; a.download = "receipt"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 60000); } catch (e) { showActionError(e); } };
  $("#payoutViewDraft")?.addEventListener("click", () => openPayoutReceipt("draft"));
  $("#payoutViewPaid")?.addEventListener("click", () => openPayoutReceipt("paid"));
  $("#payoutDiscard")?.addEventListener("click", async () => { try { await api(`${payoutBase}/discard`, {method: "POST", body: "{}"}); await refreshPayout(); } catch (e) { showActionError(e); } });
  $("#payoutConfirm")?.addEventListener("click", () => { $("#payoutConfirmInline").classList.remove("hidden"); });
  $("#payoutConfirmCancel")?.addEventListener("click", () => $("#payoutConfirmInline").classList.add("hidden"));
  $("#payoutConfirmYes")?.addEventListener("click", async (event) => { event.currentTarget.disabled = true; try { const result = await api(`${payoutBase}/confirm`, {method: "POST", body: JSON.stringify({version: payout.draft_version})}); toast(result.receipt_pending ? "Выплата сохранена, чек будет отправлен повторно" : "Выплата сохранена, чек отправлен"); await loadApps({force: true}); } catch (e) { event.currentTarget.disabled = false; showActionError(e); } });
  $("#ackExecutorAcceptance")?.addEventListener("click", async () => {
    const btn = $("#ackExecutorAcceptance"); btn.disabled = true;
    try { await api(`/api/manager/orders/${app.id}/executor-acceptance/seen`, {method: "POST", body: "{}"});
      app.executor_acceptance_unread = false; renderOrderStrip(app); renderAppList(); await loadApps();
    } catch (e) { btn.disabled = false; showActionError(e); }
  });
}

function renderAppDetails(app) {
  if (!appDetailsBody) return;
  if (!app) {
    appDetailsBody.innerHTML = "";
    return;
  }
  const payPrice =
    app.price_rub != null && app.price_rub > 0
      ? `<dt>К оплате</dt><dd>${Number(app.price_rub).toLocaleString("ru-RU")} ₽</dd>`
      : "";
  const payReq = (app.payment_requisites || "").trim()
    ? `<dt>Реквизиты</dt><dd>${escapeHtml(app.payment_requisites)}</dd>`
    : "";
  const parts =
    app.parts_count > 1 ? `<dt>Частей</dt><dd>${app.parts_count}</dd>` : "";
  const disputeHistory = (app.disputes || []).filter(d => d.status === "resolved").map(d => `<li>${escapeHtml(d.reason || "")} — решение: ${escapeHtml(d.decision || "")}</li>`).join("");
  const desc = (app.description || "").trim();
  const descBlock = desc
    ? `<dt>Описание</dt><dd>${escapeHtml(desc)}</dd>`
    : "<dd class='muted'>Описание не указано.</dd>";
  const rejectHist = (app.payment_reject_history || [])
    .slice(-5)
    .reverse()
  .map(
      (h) =>
        `<li>${formatTime(h.at) || "—"}: «${escapeHtml((h.customer_text || h.note || "").slice(0, 160))}»</li>`
    )
    .join("");
  const rejectBlock = rejectHist
    ? `<dt>Отклонения оплаты</dt><dd><ul class="muted">${rejectHist}</ul></dd>`
    : "";
  const fullId = app.id || app.id_short;
  appDetailsBody.innerHTML = `
    <dl>
      <dt>ID</dt><dd><code>${escapeHtml(app.id_short)}</code></dd>
      <dt>Клиент</dt><dd>tg:<code>${app.customer_telegram_id ?? "—"}</code></dd>
      <dt>Создана</dt><dd>${formatTime(app.created_at) || "—"}</dd>
      ${payPrice}
      ${payReq}
      ${parts}
      ${app.discipline ? `<dt>Дисциплина</dt><dd>${escapeHtml(app.discipline)}</dd>` : ""}
      ${app.customer_deadline_at ? `<dt>Срок заказчика</dt><dd>${escapeHtml(formatMoscowDeadline(app.customer_deadline_at))}</dd>` : ""}
      ${app.work_details?.complexity ? `<dt>Сложность</dt><dd>${escapeHtml(app.work_details.complexity)}</dd>` : ""}
      ${app.work_details?.page_count ? `<dt>Страниц</dt><dd>${Number(app.work_details.page_count)}</dd>` : ""}
      ${app.work_details?.journal_target ? `<dt>Журнал</dt><dd>${escapeHtml(app.work_details.journal_target)}</dd>` : ""}
      ${app.work_details?.positions?.length ? `<dt>Позиции</dt><dd>${app.work_details.positions.map(p => `${escapeHtml(p.topic)} — ${escapeHtml(p.discipline)}`).join("<br>")}</dd>` : ""}
      ${app.work_details?.parts?.length ? `<dt>Части</dt><dd>${app.work_details.parts.map(p => escapeHtml(p)).join("<br>")}</dd>` : ""}
      ${descBlock}
      ${disputeHistory ? `<dt>Рассмотренные споры</dt><dd><ul>${disputeHistory}</ul></dd>` : ""}
      ${rejectBlock}
    </dl>
    <div class="copy-row">
      <button type="button" class="link-btn" data-copy="${escapeHtml(fullId)}">ID</button>
      <button type="button" class="link-btn" data-copy="${app.customer_telegram_id ?? ""}">Клиент</button>
      ${
        app.forum_link
          ? `<button type="button" class="link-btn" data-copy="${escapeHtml(app.forum_link)}">Тема</button>`
          : ""
      }
    </div>
  `;
  appDetailsBody.querySelectorAll("[data-copy]").forEach((b) => {
    b.addEventListener("click", () => copyText(b.getAttribute("data-copy") || ""));
  });
}

const previewScriptLoads = new Map();

function loadPreviewScriptOnce(src, globalCheck) {
  if (globalCheck()) return Promise.resolve();
  if (previewScriptLoads.has(src)) return previewScriptLoads.get(src);
  const p = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("Не удалось загрузить модуль просмотра"));
    document.head.appendChild(s);
  });
  previewScriptLoads.set(src, p);
  return p;
}

function filePreviewKind(name, kind) {
  const lower = (name || "").toLowerCase();
  if (kind === "photo" || /\.(jpe?g|png|webp|gif|bmp|heic|heif)$/i.test(lower)) {
    return "image";
  }
  if (/\.pdf(\b|$)/i.test(lower) || lower.includes(".pdf")) return "pdf";
  if (/\.docx$/i.test(lower)) return "docx";
  if (/\.xlsx$/i.test(lower)) return "xlsx";
  if (/\.pptx$/i.test(lower)) return "pptx";
  if (/\.(md|markdown)$/i.test(lower)) return "markdown";
  if (/\.(txt|log|csv)$/i.test(lower)) return "text";
  return null;
}

function appendPreviewHint(body, text) {
  const hint = document.createElement("p");
  hint.className = "file-lightbox__hint muted";
  hint.textContent = text;
  body.appendChild(hint);
}

function canPreviewFileMeta(meta) {
  return !!filePreviewKind(meta?.name, meta?.kind);
}

function setFileLightboxFooter(fileMeta) {
  const foot = $("#fileLightboxFoot");
  if (!foot) return;
  foot.classList.remove("hidden");
  foot.innerHTML = "";
  const dl = document.createElement("button");
  dl.type = "button";
  dl.className = "ghost-btn";
  dl.textContent = "Скачать";
  dl.addEventListener("click", () => downloadFileMeta(fileMeta));
  foot.appendChild(dl);
}

function closeFileLightbox() {
  const lb = $("#fileLightbox");
  lb?.classList.add("hidden");
  lb?.querySelector(".file-lightbox__inner")?.classList.remove("file-lightbox__inner--wide");
  const body = $("#fileLightboxBody");
  if (body) body.innerHTML = "";
  const foot = $("#fileLightboxFoot");
  foot?.classList.add("hidden");
  if (foot) foot.innerHTML = "";
}

const PDFJS_VER = "3.11.174";

async function renderPdfPreview(blob, body) {
  body.innerHTML = '<p class="muted">Подключение просмотрщика PDF…</p>';
  await loadPreviewScriptOnce(
    `https://cdn.jsdelivr.net/npm/pdfjs-dist@${PDFJS_VER}/build/pdf.min.js`,
    () => typeof pdfjsLib !== "undefined"
  );
  pdfjsLib.GlobalWorkerOptions.workerSrc = `https://cdn.jsdelivr.net/npm/pdfjs-dist@${PDFJS_VER}/build/pdf.worker.min.js`;

  const buf = await blob.arrayBuffer();
  body.innerHTML = '<p class="muted">Разбор PDF…</p>';
  const pdf = await pdfjsLib.getDocument({ data: buf }).promise;

  body.innerHTML = "";
  const wrap = document.createElement("div");
  wrap.className = "file-lightbox__pdf-pages";
  body.appendChild(wrap);

  const status = document.createElement("p");
  status.className = "file-lightbox__hint muted";
  status.textContent = `0 / ${pdf.numPages} стр.`;
  body.insertBefore(status, wrap);

  const scale =
    (window.innerWidth < 400 ? 0.95 : window.innerWidth < 720 ? 1.15 : 1.35) *
    Math.min(window.devicePixelRatio || 1, 2);
  const maxPages = Math.min(pdf.numPages, 35);

  for (let pageNum = 1; pageNum <= maxPages; pageNum++) {
    status.textContent = `Страница ${pageNum} из ${pdf.numPages}…`;
    const page = await pdf.getPage(pageNum);
    const viewport = page.getViewport({ scale });
    const canvas = document.createElement("canvas");
    canvas.className = "file-lightbox__pdf-page";
    const ctx = canvas.getContext("2d");
    canvas.width = viewport.width;
    canvas.height = viewport.height;
    await page.render({ canvasContext: ctx, viewport }).promise;
    wrap.appendChild(canvas);
  }

  if (pdf.numPages > maxPages) {
    status.textContent = `Показаны первые ${maxPages} из ${pdf.numPages} стр.`;
    const more = document.createElement("p");
    more.className = "file-lightbox__hint muted";
    more.textContent = "Остальное — кнопка «Скачать» внизу.";
    wrap.appendChild(more);
  } else {
    status.textContent = `${pdf.numPages} стр.`;
  }
}

async function renderDocxPreview(blob, body) {
  await loadPreviewScriptOnce(
    "https://cdn.jsdelivr.net/npm/mammoth@1.8.0/mammoth.browser.min.js",
    () => typeof mammoth !== "undefined"
  );
  const buf = await blob.arrayBuffer();
  const result = await mammoth.convertToHtml({ arrayBuffer: buf });
  const box = document.createElement("div");
  box.className = "file-lightbox__doc file-lightbox__doc--paper";
  box.innerHTML = result.value || "<p>Пустой документ</p>";
  body.appendChild(box);
  bindExternalLinks(box);
  appendPreviewHint(
    body,
    "Просмотр Word на белом листе (упрощённо). Точная вёрстка — «Скачать»."
  );
}

function excelArgbToCss(argb) {
  if (argb == null || argb === "") return null;
  let s = String(argb).replace(/^#/, "").toUpperCase();
  if (s.length === 8) return `#${s.slice(2)}`;
  if (s.length === 6) return `#${s}`;
  return null;
}

function excelColLetter1(col) {
  let s = "";
  let n = col;
  while (n > 0) {
    const r = (n - 1) % 26;
    s = String.fromCharCode(65 + r) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

const OFFICE_THEME_RGB = [
  "#000000",
  "#FFFFFF",
  "#1F497D",
  "#EEECE1",
  "#4F81BD",
  "#C0504D",
  "#9BBB59",
  "#8064A2",
  "#4BACC6",
  "#F79646",
];

const EXCEL_INDEXED_RGB = {
  8: "#000000",
  9: "#FFFFFF",
  10: "#FF0000",
  11: "#00FF00",
  12: "#0000FF",
  13: "#FFFF00",
  14: "#FF00FF",
  15: "#00FFFF",
  16: "#800000",
  17: "#008000",
  18: "#000080",
  19: "#808000",
  20: "#800080",
  21: "#008080",
  22: "#C0C0C0",
  23: "#808080",
};

function excelJsColorToCss(color) {
  if (!color || typeof color !== "object") return null;
  const fromArgb = excelArgbToCss(color.argb);
  if (fromArgb) return fromArgb;
  const rgb = xlsxStyleRgbToCss(color.rgb);
  if (rgb) return rgb;
  if (color.indexed != null) {
    const hex = EXCEL_INDEXED_RGB[color.indexed];
    if (hex) return hex;
  }
  if (color.theme != null) {
    const base = OFFICE_THEME_RGB[color.theme] || "#000000";
    const tint = Number(color.tint);
    if (Number.isFinite(tint) && tint !== 0) {
      return blendHexTowardWhite(
        base,
        tint > 0 ? Math.min(1, tint) : 0,
        tint < 0 ? Math.min(1, -tint) : 0
      );
    }
    return base;
  }
  return null;
}

function formatExcelJsCellText(cell) {
  if (!cell) return "";
  if (cell.text != null && String(cell.text) !== "") return String(cell.text);
  if (cell.value == null || cell.value === "") return "";
  const val = cell.value;
  if (typeof val === "object") {
    if (Array.isArray(val.richText)) {
      return val.richText.map((p) => p.text || "").join("");
    }
    if (val.formula || val.sharedFormula) {
      if (cell.text != null && cell.text !== "") return String(cell.text);
      if (val.result != null) return String(val.result);
    }
    if (val.hyperlink) {
      return val.text != null ? String(val.text) : cell.text != null ? String(cell.text) : "";
    }
    if (val instanceof Date) {
      return cell.text != null ? String(cell.text) : val.toISOString().slice(0, 10);
    }
  }
  if (cell.text != null && cell.text !== "") return String(cell.text);
  return String(val);
}

function applyExcelJsCellStyle(td, cell) {
  if (!cell) return;
  const fill = cell.fill;
  if (fill && typeof fill === "object") {
    const pat = String(fill.pattern || "solid").toLowerCase();
    if (pat !== "none" && pat !== "gray125") {
      const bg =
        excelJsColorToCss(fill.fgColor) || excelJsColorToCss(fill.bgColor);
      if (bg) td.style.backgroundColor = bg;
    }
  }
  const font = cell.font;
  if (font) {
    if (font.bold) td.style.fontWeight = "700";
    if (font.italic) td.style.fontStyle = "italic";
    if (font.underline) td.style.textDecoration = "underline";
    const col = excelJsColorToCss(font.color);
    if (col) td.style.color = col;
    if (font.size) td.style.fontSize = `${Math.max(8, Math.round(font.size))}pt`;
  }
  const align = cell.alignment?.horizontal;
  if (align) td.style.textAlign = align;
}

function mergeXlsxSheetStylesOntoTable(table, sheet) {
  if (!table || !sheet) return;
  table.querySelectorAll("tbody td[data-cell-addr]").forEach((td) => {
    const addr = td.getAttribute("data-cell-addr");
    const cell = addr ? sheet[addr] : null;
    if (cell?.s) applyXlsxJsStyleCell(td, cell.s);
  });
}

function enrichExcelPreviewTableFromWorksheet(table, ws) {
  if (!table || !ws) return;
  table.querySelectorAll("tbody td[data-row][data-col]").forEach((td) => {
    const row = Number.parseInt(td.getAttribute("data-row") || "", 10);
    const col = Number.parseInt(td.getAttribute("data-col") || "", 10);
    if (!Number.isFinite(row) || !Number.isFinite(col)) return;
    applyExcelJsCellStyle(td, ws.getCell(row, col));
  });
}

function buildExcelPreviewTableFromWorksheet(ws) {
  if (!ws?.dimensions) return null;
  const dim = ws.dimensions;
  const top = Math.max(1, dim.top);
  const left = Math.max(1, dim.left);
  const bottom = Math.min(dim.bottom, top + 199);
  const right = Math.min(dim.right, left + 39);

  const table = document.createElement("table");
  table.className = "file-lightbox__sheet file-lightbox__sheet--excel";

  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  const corner = document.createElement("th");
  corner.className = "file-lightbox__sheet-corner";
  headRow.appendChild(corner);
  for (let c = left; c <= right; c++) {
    const th = document.createElement("th");
    th.className = "file-lightbox__sheet-col-h";
    th.textContent = excelColLetter1(c);
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (let r = top; r <= bottom; r++) {
    const tr = document.createElement("tr");
    const rowHead = document.createElement("th");
    rowHead.className = "file-lightbox__sheet-row-h";
    rowHead.textContent = String(r);
    tr.appendChild(rowHead);
    for (let c = left; c <= right; c++) {
      const td = document.createElement("td");
      td.setAttribute("data-row", String(r));
      td.setAttribute("data-col", String(c));
      td.setAttribute("data-cell-addr", `${excelColLetter1(c)}${r}`);
      const cell = ws.getCell(r, c);
      td.textContent = formatExcelJsCellText(cell);
      applyExcelJsCellStyle(td, cell);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

function xlsxStyleRgbToCss(rgb) {
  if (rgb == null || rgb === "") return null;
  let s = String(rgb).replace(/^#/, "").toUpperCase();
  if (s.length === 8) s = s.slice(2);
  if (s.length === 6) return `#${s}`;
  return null;
}

const EXCEL_THEME_RGB = [
  "#000000",
  "#FFFFFF",
  "#44546A",
  "#E7E6E6",
  "#4472C4",
  "#ED7D31",
  "#A5A5A5",
  "#FFC000",
  "#5B9BD5",
  "#70AD47",
];

function xlsxStyleColorToCss(color) {
  if (!color || typeof color !== "object") return null;
  const rgb = xlsxStyleRgbToCss(color.rgb);
  if (rgb) return rgb;
  if (color.theme != null) {
    let base = EXCEL_THEME_RGB[color.theme] || "#000000";
    const tint = Number(color.tint);
    if (Number.isFinite(tint) && tint !== 0) {
      return blendHexTowardWhite(base, tint > 0 ? Math.min(1, tint) : 0, tint < 0 ? Math.min(1, -tint) : 0);
    }
    return base;
  }
  return null;
}

function blendHexTowardWhite(hex, lighten, darken) {
  const m = /^#?([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})$/i.exec(hex);
  if (!m) return hex;
  let r = parseInt(m[1], 16);
  let g = parseInt(m[2], 16);
  let b = parseInt(m[3], 16);
  const mix = (c, toward, amt) => Math.round(c + (toward - c) * amt);
  if (lighten > 0) {
    r = mix(r, 255, lighten);
    g = mix(g, 255, lighten);
    b = mix(b, 255, lighten);
  }
  if (darken > 0) {
    r = mix(r, 0, darken);
    g = mix(g, 0, darken);
    b = mix(b, 0, darken);
  }
  const h = (n) => n.toString(16).padStart(2, "0");
  return `#${h(r)}${h(g)}${h(b)}`;
}

function applyXlsxJsStyleCell(td, style) {
  if (!style || typeof style !== "object") return;
  const font = style.font;
  if (font) {
    if (font.bold) td.style.fontWeight = "700";
    if (font.italic) td.style.fontStyle = "italic";
    if (font.underline) td.style.textDecoration = "underline";
    if (font.sz != null && font.sz !== "") {
      const pt = Number(font.sz);
      if (Number.isFinite(pt)) td.style.fontSize = `${pt}pt`;
    }
    const col = xlsxStyleColorToCss(font.color);
    if (col) td.style.color = col;
  }
  const fill = style.fill;
  let bgColor = fill?.fgColor || fill?.bgColor;
  if (!bgColor && (style.fgColor || style.bgColor)) {
    bgColor = style.fgColor || style.bgColor;
  }
  const pat = String(fill?.patternType ?? style.patternType ?? "solid").toLowerCase();
  if (bgColor && pat !== "none") {
    const bg = xlsxStyleColorToCss(bgColor);
    if (bg) td.style.backgroundColor = bg;
  }
  const align = style.alignment?.horizontal;
  if (align) td.style.textAlign = align;
}

function buildExcelPreviewTable(sheet) {
  const ref = sheet["!ref"];
  if (!ref) return null;
  const range = XLSX.utils.decode_range(ref);
  const maxRow = Math.min(range.e.r, 199);
  const maxCol = Math.min(range.e.c, 39);

  const table = document.createElement("table");
  table.className = "file-lightbox__sheet file-lightbox__sheet--excel";

  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  const corner = document.createElement("th");
  corner.className = "file-lightbox__sheet-corner";
  headRow.appendChild(corner);
  for (let c = range.s.c; c <= maxCol; c++) {
    const th = document.createElement("th");
    th.className = "file-lightbox__sheet-col-h";
    th.textContent = XLSX.utils.encode_col(c);
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (let r = range.s.r; r <= maxRow; r++) {
    const tr = document.createElement("tr");
    const rowHead = document.createElement("th");
    rowHead.className = "file-lightbox__sheet-row-h";
    rowHead.textContent = String(r + 1);
    tr.appendChild(rowHead);
    for (let c = range.s.c; c <= maxCol; c++) {
      const td = document.createElement("td");
      const addr = XLSX.utils.encode_cell({ r, c });
      const cell = sheet[addr];
      td.setAttribute("data-row", String(r + 1));
      td.setAttribute("data-col", String(c + 1));
      td.setAttribute("data-cell-addr", addr);
      td.textContent = cell
        ? (cell.w != null && cell.w !== ""
            ? String(cell.w)
            : XLSX.utils.format_cell(cell))
        : "";
      if (cell?.s) applyXlsxJsStyleCell(td, cell.s);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

const XLSX_STYLE_URL = "/static/vendor/xlsx.bundle.js";
const XLSX_STYLE_CDN =
  "https://cdn.jsdelivr.net/npm/xlsx-js-style@1.2.0/dist/xlsx.bundle.js";
const EXCELJS_URL = "/static/vendor/exceljs.min.js";
const EXCELJS_CDN =
  "https://cdn.jsdelivr.net/npm/exceljs@4.4.0/dist/exceljs.min.js";

async function loadPreviewScriptFirstLocal(localUrl, cdnUrl, globalCheck) {
  if (globalCheck()) return;
  try {
    await loadPreviewScriptOnce(localUrl, () => true);
    if (globalCheck()) return;
  } catch {
    /* нет локального файла */
  }
  await loadPreviewScriptOnce(cdnUrl, globalCheck);
}

async function loadXlsxReaderWithStyles() {
  await loadPreviewScriptFirstLocal(
    XLSX_STYLE_URL,
    XLSX_STYLE_CDN,
    () => typeof XLSX !== "undefined" && typeof XLSX.read === "function"
  );
}

async function loadExcelJsPreview() {
  await loadPreviewScriptFirstLocal(
    EXCELJS_URL,
    EXCELJS_CDN,
    () => typeof ExcelJS !== "undefined"
  );
}

function xlsxPreviewApiPath(contentUrl) {
  if (!contentUrl) return null;
  return String(contentUrl).replace(/\/content(\?.*)?$/, "/xlsx-preview$1");
}

async function renderXlsxPreviewFromServer(fileMeta, body) {
  const path = xlsxPreviewApiPath(fileMeta.content_url);
  if (!path) {
    body.innerHTML = "<p class='muted'>Нет ссылки на файл</p>";
    return;
  }
  const headers = buildAuthHeaders({ Accept: "application/json" });
  const res = await fetch(apiUrl(path), { headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(parseApiError(data, "Не удалось подготовить просмотр Excel"));
  }
  body.innerHTML = "";
  const wrap = document.createElement("div");
  wrap.className = "file-lightbox__sheet-wrap file-lightbox__sheet-wrap--excel";
  wrap.innerHTML = data.html || "<p>Лист пуст</p>";
  body.appendChild(wrap);
  const sheetName = data.sheet_name || "";
  const sheetCount = Number(data.sheet_count) || 1;
  const extra =
    sheetCount > 1 && sheetName
      ? ` Показан 1-й лист «${sheetName}» из ${sheetCount}.`
      : "";
  appendPreviewHint(
    body,
    `Таблица как в Excel (с сервера): колонки, заливки и шрифты из файла.${extra} Полный файл — «Скачать».`
  );
}

async function renderXlsxPreview(blob, body) {
  const buf = await blob.arrayBuffer();
  let table = null;
  let sheetName = "";
  let sheetCount = 1;

  let xlsxSheet = null;
  try {
    await loadXlsxReaderWithStyles();
    const wb = XLSX.read(buf, { type: "array", cellStyles: true });
    sheetName = wb.SheetNames[0] || "";
    sheetCount = wb.SheetNames.length;
    xlsxSheet = sheetName ? wb.Sheets[sheetName] : null;
    if (xlsxSheet) table = buildExcelPreviewTable(xlsxSheet);
  } catch {
    try {
      await loadPreviewScriptOnce(
        "https://cdn.sheetjs.com/xlsx-0.20.3/package/dist/xlsx.full.min.js",
        () => typeof XLSX !== "undefined"
      );
      const wb = XLSX.read(buf, { type: "array" });
      sheetName = wb.SheetNames[0] || "";
      sheetCount = wb.SheetNames.length;
      if (sheetName) table = buildExcelPreviewTable(wb.Sheets[sheetName]);
    } catch {
      /* */
    }
  }

  if (table) {
    try {
      await loadExcelJsPreview();
      const workbook = new ExcelJS.Workbook();
      await workbook.xlsx.load(buf);
      const ws =
        workbook.worksheets.find((w) => w.name === sheetName) ||
        workbook.worksheets[0];
      if (ws) enrichExcelPreviewTableFromWorksheet(table, ws);
    } catch {
      /* */
    }
    if (xlsxSheet) mergeXlsxSheetStylesOntoTable(table, xlsxSheet);
  }
  if (!sheetName && !table) {
    body.innerHTML = "<p class='muted'>Листы не найдены</p>";
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "file-lightbox__sheet-wrap file-lightbox__sheet-wrap--excel";
  if (table) wrap.appendChild(table);
  else wrap.innerHTML = "<p>Лист пуст</p>";
  body.appendChild(wrap);
  const extra =
    sheetCount > 1
      ? ` Показан 1-й лист «${sheetName}» из ${sheetCount}.`
      : "";
  appendPreviewHint(
    body,
    `Таблица как в Excel: колонки A, B, C…, заливки и шрифты из файла.${extra} Полный файл — «Скачать».`
  );
}

async function renderMarkdownPreview(blob, body) {
  await loadPreviewScriptOnce(
    "https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js",
    () => typeof marked !== "undefined"
  );
  let raw = await blob.text();
  if (raw.length > 500000) {
    raw = `${raw.slice(0, 500000)}\n\n… (обрезано)`;
  }
  const box = document.createElement("div");
  box.className = "file-lightbox__doc file-lightbox__doc--paper file-lightbox__md";
  const html =
    typeof marked.parse === "function"
      ? marked.parse(raw, { gfm: true, breaks: true })
      : marked(raw);
  box.innerHTML = html;
  body.appendChild(box);
  bindExternalLinks(box);
  appendPreviewHint(
    body,
    "Ссылки откроются в браузере (не внутри панели). Исходник — «Скачать»."
  );
}

const PPTX_REL_NS =
  "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

function pptxSlideRelsPath(slidePath) {
  const base = slidePath.replace(/^ppt\/slides\//, "");
  return `ppt/slides/_rels/${base}.rels`;
}

function pptxParseRels(relsXml) {
  const doc = new DOMParser().parseFromString(relsXml, "application/xml");
  const map = new Map();
  for (const rel of doc.getElementsByTagName("Relationship")) {
    const id = rel.getAttribute("Id");
    const target = rel.getAttribute("Target");
    const type = rel.getAttribute("Type") || "";
    if (id && target) map.set(id, { target, type });
  }
  return map;
}

function pptxResolveMediaPath(target) {
  let p = (target || "").replace(/^\.\.\//, "");
  if (p.startsWith("ppt/")) return p;
  return `ppt/${p}`.replace(/\/{2,}/g, "/");
}

function pptxColorFromFillNode(fillNode) {
  if (!fillNode) return null;
  const srgb = fillNode.getElementsByTagName("a:srgbClr")[0];
  if (srgb) {
    const v = srgb.getAttribute("val");
    if (v) return `#${v}`;
  }
  const scheme = fillNode.getElementsByTagName("a:schemeClr")[0];
  if (scheme) {
    const val = scheme.getAttribute("val") || "";
    const palette = {
      bg1: "#ffffff",
      bg2: "#f2f2f2",
      tx1: "#000000",
      tx2: "#595959",
      accent1: "#4472c4",
      accent2: "#ed7d31",
      accent3: "#a5a5a5",
    };
    return palette[val] || "#f4f4f4";
  }
  const grad = fillNode.getElementsByTagName("a:gradFill")[0];
  if (grad) {
    const gs = grad.getElementsByTagName("a:gs")[0];
    if (gs) {
      const c = pptxColorFromFillNode(gs);
      if (c) return c;
    }
  }
  return null;
}

function pptxSlideBackground(slideDoc) {
  const bg =
    slideDoc.getElementsByTagName("p:bg")[0] ||
    slideDoc.getElementsByTagName("p:cSld")[0]?.getElementsByTagName("p:bg")[0];
  if (!bg) return "#ffffff";
  const bgPr = bg.getElementsByTagName("p:bgPr")[0] || bg;
  const solid = bgPr.getElementsByTagName("a:solidFill")[0];
  const fromSolid = pptxColorFromFillNode(solid);
  if (fromSolid) return fromSolid;
  const grad = bgPr.getElementsByTagName("a:gradFill")[0];
  return pptxColorFromFillNode(grad) || "#ffffff";
}

function pptxMimeForPath(path) {
  const ext = (path.split(".").pop() || "").toLowerCase();
  if (ext === "png") return "image/png";
  if (ext === "jpg" || ext === "jpeg") return "image/jpeg";
  if (ext === "gif") return "image/gif";
  if (ext === "webp") return "image/webp";
  if (ext === "emf" || ext === "wmf") return "image/emf";
  return "application/octet-stream";
}

async function pptxEmbedToDataUrl(zip, relsMap, embedId) {
  const rel = relsMap.get(embedId);
  if (!rel?.target) return null;
  if (/^https?:\/\//i.test(rel.target)) return null;
  const mediaPath = pptxResolveMediaPath(rel.target);
  const entry = zip.files[mediaPath] || zip.files[mediaPath.toLowerCase()];
  if (!entry || entry.dir) return null;
  const mime = pptxMimeForPath(mediaPath);
  if (!mime.startsWith("image/") || mime === "image/emf") return null;
  const b64 = await entry.async("base64");
  return `data:${mime};base64,${b64}`;
}

async function pptxCollectSlideImages(slideDoc, relsMap, zip) {
  const urls = [];
  const seen = new Set();
  const blips = slideDoc.getElementsByTagName("a:blip");
  for (const blip of blips) {
    const embed =
      blip.getAttributeNS(PPTX_REL_NS, "embed") ||
      blip.getAttribute("r:embed") ||
      [...blip.attributes].find((a) => a.localName === "embed")?.value;
    if (!embed || seen.has(embed)) continue;
    seen.add(embed);
    const url = await pptxEmbedToDataUrl(zip, relsMap, embed);
    if (url) urls.push(url);
  }
  return urls;
}

function pptxSlideText(slideDoc) {
  return [...slideDoc.getElementsByTagName("a:t")]
    .map((n) => (n.textContent || "").trim())
    .filter(Boolean)
    .join("\n");
}

async function renderPptxPreview(blob, body) {
  await loadPreviewScriptOnce(
    "https://cdn.jsdelivr.net/npm/jszip@3.10.1/dist/jszip.min.js",
    () => typeof JSZip !== "undefined"
  );
  const zip = await JSZip.loadAsync(await blob.arrayBuffer());
  const slidePaths = Object.keys(zip.files)
    .filter((n) => /^ppt\/slides\/slide\d+\.xml$/i.test(n))
    .sort(
      (a, b) =>
        parseInt(a.match(/\d+/)?.[0] || "0", 10) -
        parseInt(b.match(/\d+/)?.[0] || "0", 10)
    );
  if (!slidePaths.length) {
    body.innerHTML = "<p class='muted'>Не удалось прочитать слайды. Откройте через «Скачать».</p>";
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "file-lightbox__pptx";
  const maxSlides = Math.min(slidePaths.length, 25);
  for (let i = 0; i < maxSlides; i++) {
    const slidePath = slidePaths[i];
    const xml = await zip.files[slidePath].async("text");
    const slideDoc = new DOMParser().parseFromString(xml, "application/xml");
    const relsPath = pptxSlideRelsPath(slidePath);
    let relsMap = new Map();
    if (zip.files[relsPath]) {
      const relsXml = await zip.files[relsPath].async("text");
      relsMap = pptxParseRels(relsXml);
    }
    const bg = pptxSlideBackground(slideDoc);
    const imageUrls = await pptxCollectSlideImages(slideDoc, relsMap, zip);
    const text = pptxSlideText(slideDoc);

    const slide = document.createElement("article");
    slide.className = "file-lightbox__pptx-slide";
    slide.style.backgroundColor = bg;

    const badge = document.createElement("h3");
    badge.textContent = `Слайд ${i + 1}`;
    slide.appendChild(badge);

    const inner = document.createElement("div");
    inner.className = "file-lightbox__pptx-slide-inner";

    if (imageUrls.length) {
      const media = document.createElement("div");
      media.className = "file-lightbox__pptx-media";
      for (const src of imageUrls) {
        const img = document.createElement("img");
        img.src = src;
        img.alt = "";
        img.loading = "lazy";
        media.appendChild(img);
      }
      inner.appendChild(media);
    }

    if (text) {
      const para = document.createElement("p");
      para.className = "file-lightbox__pptx-text";
      para.innerHTML = escapeHtml(text).replace(/\n/g, "<br>");
      inner.appendChild(para);
    } else if (!imageUrls.length) {
      const empty = document.createElement("p");
      empty.className = "file-lightbox__pptx-text file-lightbox__pptx-text--empty";
      empty.textContent = "—";
      inner.appendChild(empty);
    }

    slide.appendChild(inner);
    wrap.appendChild(slide);
  }
  body.appendChild(wrap);
  const tail =
    slidePaths.length > maxSlides
      ? ` Показаны ${maxSlides} из ${slidePaths.length} слайдов.`
      : "";
  appendPreviewHint(
    body,
    `Слайды с фоном и вложенными картинками (без точной вёрстки PowerPoint).${tail} Оригинал — «Скачать».`
  );
}

async function openFileViewer(fileMeta) {
  if (!fileMeta?.content_url) return;
  const displayName = fileMeta.name || "Вложение";
  const fullMeta = { ...fileMeta, name: displayName };
  const mode = filePreviewKind(displayName, fileMeta.kind);
  if (!mode) {
    await downloadFileMeta(fullMeta);
    return;
  }
  const lb = $("#fileLightbox");
  const inner = lb?.querySelector(".file-lightbox__inner");
  const body = $("#fileLightboxBody");
  const title = $("#fileLightboxTitle");
  if (!lb || !body) return;
  title.textContent = displayName;
  title.title = displayName;
  body.innerHTML = '<p class="muted">Загрузка с сервера…</p>';
  inner?.classList.toggle(
    "file-lightbox__inner--wide",
    mode === "pdf" ||
      mode === "docx" ||
      mode === "xlsx" ||
      mode === "markdown" ||
      mode === "pptx"
  );
  lb.classList.remove("hidden");
  setFileLightboxFooter(fullMeta);
  try {
    const blob = await fetchFileBlob(fileMeta.content_url);
    if (mode === "image") {
      body.innerHTML = "";
      const objectUrl = URL.createObjectURL(blob);
      fileObjectUrls.set(fileMeta.content_url, objectUrl);
      const img = document.createElement("img");
      img.alt = displayName;
      img.src = objectUrl;
      bindChatImage(img, fullMeta);
      body.appendChild(img);
      return;
    }
    if (mode === "pdf") {
      await renderPdfPreview(blob, body);
      return;
    }
    body.innerHTML = "";
    if (mode === "docx") {
      await renderDocxPreview(blob, body);
      return;
    }
    if (mode === "xlsx") {
      try {
        await renderXlsxPreviewFromServer(fileMeta, body);
      } catch (e) {
        await renderXlsxPreview(blob, body);
        if (!body.querySelector(".file-lightbox__sheet")) {
          throw e;
        }
      }
      return;
    }
    if (mode === "markdown") {
      await renderMarkdownPreview(blob, body);
      return;
    }
    if (mode === "pptx") {
      await renderPptxPreview(blob, body);
      return;
    }
    if (mode === "text") {
      const pre = document.createElement("pre");
      pre.className = "file-lightbox__text file-lightbox__text--paper";
      const raw = await blob.text();
      pre.textContent = raw.length > 250000 ? `${raw.slice(0, 250000)}\n… (обрезано)` : raw;
      body.appendChild(pre);
    }
  } catch (e) {
    body.innerHTML = `<p class="muted">${escapeHtml(e.message || "Ошибка загрузки")}</p>`;
    const hint = document.createElement("p");
    hint.className = "file-lightbox__hint";
    hint.textContent =
      "Можно сохранить файл кнопкой «Скачать» или открыть чек в сообщении Telegram.";
    body.appendChild(hint);
  }
}

function renderMessages(messages, { scrollToEnd = true } = {}) {
  const stickBottom = scrollToEnd && threadNearBottom();
  threadMessagesCache = messages || [];
  thread.innerHTML = "";
  if (!messages.length) {
    thread.innerHTML = isExecutorPanel() ? '<p class="muted">Диалог пуст. Напишите исполнителю.</p>' : '<p class="muted">Диалог пуст. Напишите клиенту.</p>';
    applyThreadSearchFilter();
    return;
  }
  const searchQ = (threadSearchQuery || "").trim();
  let prevDay = "";
  const blocks = buildChatBlocks(messages);
  for (const block of blocks) {
    const daySrc = block.type === "album" ? block.at : block.m.at;
    const day = dayLabel(daySrc);
    if (day && day !== prevDay) {
      prevDay = day;
      const sep = document.createElement("div");
      sep.className = "msg-day";
      sep.textContent = day;
      thread.appendChild(sep);
    }
    if (block.type === "system") {
      const ev = document.createElement("div");
      const isReject = block.m.content_kind === "payment_reject";
      ev.className = "msg-event" + (isReject ? " msg-event--reject" : "");
      const raw = (block.m.text || "").trim() || "Событие";
      const html = searchQ.length >= 2 ? highlightSearchInHtml(escapeHtml(raw), searchQ) : escapeHtml(raw);
      ev.innerHTML = `<span>${html}</span>`;
      ev.title = formatTime(block.m.at);
      thread.appendChild(ev);
      continue;
    }
    if (block.type === "album") {
      thread.appendChild(renderAlbumBlock(block));
      continue;
    }
    const m = block.m;
    const el = document.createElement("div");
    const isClient = m.who === "client";
    el.className = "msg " + (isClient ? "msg--client" : "msg--manager");
    const who = isClient ? (isExecutorPanel() ? "Исполнитель" : "Клиент") : m.label === "цена" ? "Цена" : "Менеджер";
    const rawText = (m.text || "").trim();
    let bodyHtml =
      rawText && !(m.file_id && mediaCaptionOnly(rawText))
        ? linkifyPlainTextToHtml(rawText)
        : "";
    if (bodyHtml && searchQ.length >= 2) {
      bodyHtml = highlightSearchInHtml(bodyHtml, searchQ);
    }
  const showText = bodyHtml ? `<div class="msg__body-text">${bodyHtml}</div>` : "";
    el.innerHTML = `${replyQuoteHtml(m)}<div class="msg__meta">${escapeHtml(who)} · ${formatTime(m.at)}</div>${showText}`;
    if (m.file_id && m.content_url) {
      appendMediaToMessage(el, m);
    }
    bindExternalLinks(el);
    if (isClient) bindClientMessageMenu(el, m);
    else bindManagerMessageQuickReply(el, m);
    thread.appendChild(el);
  }
  applyThreadSearchFilter();
  if (stickBottom) thread.scrollTop = thread.scrollHeight;
}

function applySelectedAppUI() {
  const app = selectedApp();
  const btnClaim = $("#btnClaim");
  const btnPrice = $("#btnPrice");
  const btnPayOk = $("#btnPayOk");
  const btnPayNo = $("#btnPayNo");
  const btnRefuse = $("#btnRefuse");
  const btnComplete = $("#btnComplete");
  const btnOrderStep = $("#btnOrderStep");
  const btnExecutorChat = $("#btnExecutorChat");
  const btnCustomerChat = $("#btnCustomerChat");
  const btnWorkReview = $("#btnWorkReview");
  const btnOrderDeadline = $("#btnOrderDeadline");
  const btnSend = $("#btnSend");
  const isOrder = isOrderPanel() || app?.entity === "order";

  if (!app) {
    syncMainButton();
    return;
  }

  chatTitle.textContent = `${app.work_type} — ${app.topic}`;
  let sub = `${isExecutorPanel() ? "Исполнитель" : (app.customer_label || "Заказчик")} · ${app.status_label}`;
  if (app.claimed_by_other) {
    sub += ` · менеджер tg:${app.claimed_by}`;
  }
  chatSub.textContent = sub;

  const hintEl = $("#chatActionHint");
  if (hintEl) {
    if (app.action_hint && !app.claimed_by_other) {
      hintEl.textContent = `→ ${app.action_hint}`;
      hintEl.classList.remove("hidden");
    } else {
      hintEl.classList.add("hidden");
      hintEl.textContent = "";
    }
  }

  const tpl = $("#composerTemplates");
  if (tpl) {
    const showTpl = !!app.can_act && !app.claimed_by_other;
    tpl.hidden = !showTpl;
    if (showTpl) renderComposerTemplates();
  }

  const btnSearch = $("#btnChatSearch");
  if (btnSearch) btnSearch.classList.toggle("hidden", !app);

  const locked = !!app.claimed_by_other;
  const receiptBarActions = $("#receiptBarActions");
  if (locked) {
    [btnClaim, btnPrice, btnRefuse, btnComplete, btnExecutorChat, btnCustomerChat, btnOrderStep, btnWorkReview, btnOrderDeadline, btnSend].forEach(
      (b) => b?.classList.add("hidden")
    );
    receiptBarActions?.classList.add("hidden");
  }

  if (!locked && btnClaim) {
    const hideClaim = isOrder || app.is_archived || !app.can_claim;
    btnClaim.classList.toggle("hidden", hideClaim);
  }
  if (!locked && btnPrice) {
    const showPayForm =
      !isOrder && (app.needs_price || app.needs_payment_form) && app.can_act;
    btnPrice.classList.toggle("hidden", !showPayForm);
    btnPrice.disabled = !showPayForm;
    btnPrice.title = showPayForm
      ? app.needs_price
        ? "Сумма и реквизиты — клиент сможет оплатить"
        : "Изменить сумму или реквизиты до отправки чека"
      : app.act_tip || "Недоступно";
  }
  const showPayActions = !locked && !isOrder && app.needs_payment_verify && app.can_act;
  if (receiptBarActions) {
    receiptBarActions.classList.toggle("hidden", !showPayActions);
  }
  if (btnPayOk) btnPayOk.disabled = !showPayActions;
  if (btnPayNo) btnPayNo.disabled = !showPayActions;
  if (!locked && btnExecutorChat) {
    const showExecChat =
      !isExecutorPanel() && ((isOrder && !!app.can_act) || (!!app.order_id && !!app.executor_telegram_id)) && !app.is_archived;
    btnExecutorChat.classList.toggle("hidden", !showExecChat);
    btnExecutorChat.disabled = !showExecChat;
    btnExecutorChat.textContent = app.executor_unread ? `Чат с исполнителем (${app.executor_unread})` : "Чат с исполнителем";
  }
  if (!locked && btnCustomerChat) {
    const showCustomerChat = isExecutorPanel() && !!app.application_id && !!app.can_act;
    btnCustomerChat.classList.toggle("hidden", !showCustomerChat);
    btnCustomerChat.disabled = !showCustomerChat;
  }
  if (!locked) {
    btnWorkReview?.classList.toggle("hidden", !(isOrder && app.can_act && app.work_submissions_count));
    btnOrderDeadline?.classList.toggle("hidden", !(isOrder && app.can_act && ["awaiting_executor", "in_progress", "reassignment_pending"].includes(app.status)));
  }
  if (!locked && btnOrderStep) {
    const showStep = isOrder && app.order_next_action && app.can_act && (app.order_next_action !== "deliver_accepted" || app.work_delivered_count > 0);
    btnOrderStep.classList.toggle("hidden", !showStep);
    btnOrderStep.textContent = app.order_next_label || "Дальше";
    btnOrderStep.disabled = !showStep;
  }
  if (!locked && btnRefuse) {
    const showRefuse = !!app.can_refuse;
    btnRefuse.classList.toggle("hidden", !showRefuse);
    btnRefuse.disabled = !showRefuse;
    btnRefuse.title = showRefuse
      ? "Отказ по заявке до начала работы"
      : app.refuse_tip || "Недоступно для этого статуса";
  }
  if (!locked && btnComplete) {
    const showComplete = !!app.can_complete;
    btnComplete.classList.toggle("hidden", !showComplete);
    btnComplete.disabled = !showComplete;
    btnComplete.title = showComplete
      ? "Заявка выполнена — закрыть"
      : app.complete_tip || "Недоступно для этого статуса";
  }

  const receiptText = $("#receiptBarText");
  const receiptAmount = $("#receiptBarAmount");
  if (receiptBar) {
    if (app.needs_payment_verify && app.payment_receipt_name) {
      if (receiptText) {
        const n = app.payment_receipt_count || 1;
        receiptText.textContent =
          n > 1 ? `Проверьте ${n} чека` : "Проверьте чек оплаты";
      }
      if (receiptAmount) {
        if (app.price_rub > 0) {
          receiptAmount.textContent = `Сверка: ${Number(app.price_rub).toLocaleString("ru-RU")} ₽`;
          receiptAmount.classList.remove("hidden");
        } else {
          receiptAmount.classList.add("hidden");
        }
      }
      const files = app.payment_receipt_files || [];
      const primary =
        files[0] ||
        (app.payment_receipt_file_id
          ? {
              file_id: app.payment_receipt_file_id,
              kind: app.payment_receipt_kind || "file",
              name: app.payment_receipt_name,
              content_url: `/api/manager/applications/${app.id}/files/${app.payment_receipt_file_id}/content`,
            }
          : null);
      const thumbMeta = primary
        ? {
            ...primary,
            name:
              primary.name && !String(primary.name).includes("+")
                ? primary.name
                : (files[0]?.name || "чек"),
          }
        : null;
      renderReceiptFileButtons(app);
      void refreshReceiptThumb(thumbMeta);
      receiptBar.classList.remove("hidden");
    } else if (app.needs_payment_verify) {
      if (receiptText) receiptText.textContent = "Ожидается проверка оплаты.";
      receiptAmount?.classList.add("hidden");
      clearReceiptThumb();
      $("#receiptFiles")?.classList.add("hidden");
      receiptBar.classList.remove("hidden");
    } else {
      receiptAmount?.classList.add("hidden");
      clearReceiptThumb();
      $("#receiptFiles")?.classList.add("hidden");
      receiptBar.classList.add("hidden");
    }
  }

  const canChat = !!app.can_act;
  if (composer) composer.classList.toggle("is-disabled", !canChat);
  if (input) {
    input.disabled = !canChat;
    input.placeholder = canChat ? "Сообщение" : app.act_tip || "Нет доступа к переписке";
  }
  syncComposer();

  if (chatActHint) {
    if (!app.can_act && app.act_tip) {
      chatActHint.textContent = app.act_tip;
      chatActHint.classList.remove("hidden");
    } else if (app.can_claim) {
      chatActHint.textContent = isOrder
        ? "Нажмите «✋ Взять», чтобы вести заказ."
        : "Нажмите «✋ Взять», чтобы вести заявку.";
      chatActHint.classList.remove("hidden");
    } else {
      chatActHint.classList.add("hidden");
      chatActHint.textContent = "";
    }
  }

  renderOrderStrip(app);
  renderPaymentRejectJournal(app);
  renderAppDetails(app);
  syncMainButton();
}

async function loadAppsInternal() {
  const q = listQuery.trim();
  crossScopeSearch = q.length >= 2;
  if (crossScopeSearch) {
    const base = apiEntityBase();
    const scopes = isOrderPanel()
      ? ["new", "mine", "attention", "archive"]
      : ["new", "mine", "attention"];
    const scopeData = await Promise.all(scopes.map((s) => api(`${base}?scope=${s}`)));
    const [dataNew, dataMine, dataAtt, dataArch] = isOrderPanel()
      ? scopeData
      : [...scopeData, { counts: {} }];
    const byId = new Map();
    for (const a of [
      ...(dataArch?.applications || []),
      ...(dataAtt.applications || []),
      ...(dataNew.applications || []),
      ...(dataMine.applications || []),
    ]) {
      byId.set(a.id, a);
    }
    applications = [...byId.values()];
    counts = {
      new: dataNew.counts?.new ?? counts.new,
      mine: dataMine.counts?.mine ?? counts.mine,
      attention: dataAtt.counts?.attention ?? counts.attention,
      archive: dataArch?.counts?.archive ?? counts.archive ?? 0,
      payout: dataMine.counts?.payout ?? counts.payout ?? 0,
    };
  } else {
    const data = await api(
      `${apiEntityBase()}?scope=${encodeURIComponent(listScope)}`
    );
    applications = data.applications || [];
    counts = data.counts || counts;
  }
  if (isExecutorPanel()) applications = applications.filter(a => a.executor_telegram_id && a.can_act);
  syncEntityChrome();
  updateScopeTabs();
  renderAppList();
  if (selectedId) {
    const still = applications.find((x) => x.id === selectedId);
    if (still) {
      applySelectedAppUI();
    } else if (document.body.classList.contains("chat-open")) {
      try {
        const detail = await api(`${apiEntityBase()}/${selectedId}`);
        applications.push(detail);
        applySelectedAppUI();
      } catch {
        /* may have left scope */
      }
    }
  }
}

async function loadApps(options = {}) {
  const force = options.force === true;
  const now = Date.now();
  if (!force && now - lastLoadAppsAt < LOAD_APPS_MIN_MS && loadAppsInFlight) {
    return loadAppsInFlight;
  }
  if (loadAppsInFlight) {
    loadAppsQueued = true;
    return loadAppsInFlight;
  }
  lastLoadAppsAt = now;
  loadAppsInFlight = loadAppsInternal()
    .catch((e) => {
      throw e;
    })
    .finally(() => {
      loadAppsInFlight = null;
      if (loadAppsQueued && loadAppsChainDepth < 2) {
        loadAppsQueued = false;
        loadAppsChainDepth += 1;
        setTimeout(() => {
          loadApps({ force: true })
            .catch(showActionError)
            .finally(() => {
              loadAppsChainDepth = 0;
            });
        }, 400);
      } else {
        loadAppsQueued = false;
        loadAppsChainDepth = 0;
      }
    });
  return loadAppsInFlight;
}

async function refreshSelectedApp() {
  if (!selectedId) return;
  try {
    const detail = await api(`${apiEntityBase()}/${selectedId}`);
    const idx = applications.findIndex((x) => x.id === selectedId);
    if (idx >= 0) applications[idx] = detail;
    else applications.push(detail);
    applySelectedAppUI();
    renderAppList();
  } catch {
    /* ignore */
  }
}

async function loadMessages(appId, { scrollToEnd = true, force = false } = {}) {
  const now = Date.now();
  if (!force && !scrollToEnd && now - lastMessagesFetchAt < MSG_FETCH_MIN_MS) {
    return;
  }
  const run = (async () => {
    const executorMode = isExecutorPanel();
    lastMessagesFetchAt = Date.now();
    const msgBase = isOrderPanel() ? "/api/manager/orders" : "/api/manager/applications";
    const data = await api(executorMode ? `${msgBase}/${appId}/executor-chat` : `${msgBase}/${appId}/messages`);
    if (selectedId !== appId || executorMode !== isExecutorPanel()) return;
    const msgs = executorMode ? (data.messages || []).map(m => ({who: m.sender === "executor" ? "client" : "manager", is_system: m.sender === "system", text: m.text || "", at: m.at, msg_id: m.id, reply_to_msg_id: m.reply_to_msg_id, media_group_id: m.media_group_id, file_id: m.attachment?.file_id, file_name: m.attachment?.name, content_kind: m.attachment?.kind === "photo" ? "photo" : m.attachment ? "file" : "text", content_url: m.attachment ? `/api/manager/orders/${appId}/executor-chat/files/${m.id}` : null})) : (data.messages || []);
    if (executorMode) {
      const byId = new Map(msgs.map(m => [m.msg_id, m]));
      msgs.forEach(m => { if (m.reply_to_msg_id) m.reply_to = byId.get(m.reply_to_msg_id); });
    }
    const last = msgs[msgs.length - 1];
    const key = `${msgs.length}:${last?.at || ""}:${last?.text?.length || 0}`;
    if (!scrollToEnd && key === lastMessagesKey) return;
    lastMessagesKey = key;
    const stats = clientMessageStats(msgs);
    const initial =
      !clientMsgStats[appId] ||
      (clientMsgStats[appId].count === 0 && !clientMsgStats[appId].lastAt);
    if (!executorMode) onIncomingClientMessages(appId, stats, { isInitial: initial });
    renderMessages(msgs, { scrollToEnd });
    if (window.parent !== window && document.body.classList.contains("embedded-chat")) {
      window.parent.postMessage({type:"manager-chat-read", id:appId, role:executorMode ? "executor" : "customer"}, location.origin);
    }
  })();
  if (messagesInFlight) await messagesInFlight.catch(() => {});
  messagesInFlight = run;
  try {
    await run;
    if (selectedId === appId && !scrollToEnd) {
      void refreshSelectedApp();
    }
  } finally {
    if (messagesInFlight === run) messagesInFlight = null;
  }
}

function selectApp(id) {
  if (selectedId && selectedId !== id) {
    persistComposerDraft();
    setChatSearchOpen(false);
  }
  closeFileLightbox();
  clearFileCache();
  clearPendingAttachment();
  clearPendingReply();
  lastMessagesKey = "";
  lastMessagesFetchAt = 0;
  selectedId = id;
  restoreComposerDraft(id);
  document.body.classList.add("chat-open");
  chatEmpty.classList.add("hidden");
  chatActive.classList.remove("hidden");
  const details = $("#appDetails");
  if (details) details.open = false;
  renderAppList();
  applySelectedAppUI();
  loadMessages(id, { scrollToEnd: true, force: true }).catch(showError);
  const cur = applications.find((x) => x.id === id);
  if (cur) {
    afterAppSelected(cur);
  } else {
    refreshSelectedApp()
      .then(() => afterAppSelected(selectedApp()))
      .catch(() => {});
  }
  scheduleChatPoll();
}

function afterAppSelected(app) {
  if (app) markAppRead(app);
  renderAppList();
}

function setScope(scope) {
  listScope = scope;
  if (isOrderPanel() && listScope === "new") listScope = "mine";
  if (!isOrderPanel() && listScope === "archive") listScope = "new";
  savePrefs();
  syncEntityChrome();
  updateScopeTabs();
  loadApps().catch(showActionError);
}

async function postAction(path, body) {
  if (!selectedId) return null;
  setBusy(true);
  try {
    const data = await api(path, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    });
    await loadApps();
    await refreshSelectedApp();
    lastMessagesKey = "";
    await loadMessages(selectedId, { force: true });
    if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
    return data;
  } finally {
    setBusy(false);
  }
}

async function sendAttachments(files, caption) {
  if (!selectedId || !files?.length || composerSending) return;
  const app = selectedApp();
  if (!app?.can_act) {
    toast(app?.act_tip || "Нет доступа к переписке");
    return;
  }
  const cap = (caption ?? input?.value?.trim() ?? "") || "";
  if (isExecutorPanel() && cap.length > 900) { toast("Подпись к файлу — не более 900 символов"); return; }
  composerSending = true; syncComposer();
  if (isExecutorPanel()) {
    const orderId = selectedId;
    const group = files.length > 1 && $("#attachGroup")?.checked;
    let sentCount = 0;
    if (btnSend) btnSend.disabled = true;
    try {
      if (group) {
        const signature = `${orderId}:${files.map(attachmentFileKey).join("|")}:${cap}`;
        if (!executorBatchAttempt || executorBatchAttempt.signature !== signature) executorBatchAttempt = {signature, key: `${Date.now()}-${Math.random().toString(36).slice(2)}`};
        const form = new FormData();
        files.forEach(file => form.append("files", file, file.name || "file.bin"));
        form.append("idempotency_key", executorBatchAttempt.key);
        if (cap) form.append("caption", cap);
        if (pendingReply?.msg_id) form.append("reply_to_msg_id", pendingReply.msg_id);
        await apiForm(`/api/manager/orders/${orderId}/executor-chat/files`, form, {timeoutMs: 180000});
        sentCount = files.length; executorBatchAttempt = null;
      } else {
      for (let i = 0; i < files.length; i++) {
        const form = new FormData();
        form.append("file", files[i], files[i].name || "file.bin");
        if (i === 0 && cap) form.append("caption", cap);
        if (i === 0 && pendingReply?.msg_id) form.append("reply_to_msg_id", pendingReply.msg_id);
        await apiForm(`/api/manager/orders/${orderId}/executor-chat/file`, form, {timeoutMs: 120000});
        sentCount++;
        if (isExecutorPanel() && selectedId === orderId) {
          pendingAttachments = pendingAttachments.filter(item => item.file !== files[i]);
          if (i === 0) { input.value = ""; clearPendingReply(); clearComposerDraft(orderId); }
          renderAttachTray();
        }
      }
      }
      if (isExecutorPanel() && selectedId === orderId) {
        input.value = ""; clearPendingAttachment(); clearPendingReply(); clearComposerDraft(orderId);
        lastMessagesKey = ""; await loadMessages(orderId, {force: true});
      }
      toast("Файлы отправлены исполнителю");
    } catch (err) { if (sentCount) toast(`Отправлено: ${sentCount}. Остальные файлы сохранены для повторной отправки.`, 5000); else showActionError(err); } finally { composerSending = false; syncComposer(); }
    return;
  }
  const appId = chatAppId(app);
  const groupEl = $("#attachGroup");
  const group =
    files.length > 1 && groupEl && !groupEl.disabled && groupEl.checked;
  const fd = new FormData();
  for (const file of files) {
    fd.append("files", file, file.name || "file.bin");
  }
  if (cap) fd.append("caption", cap);
  fd.append("group", group ? "1" : "0");
  if (pendingReply?.msg_id) fd.append("reply_to_msg_id", pendingReply.msg_id);
  const n = files.length;
  const waitLabel =
    n === 1
      ? isImageFile(files[0])
        ? "Отправка фото…"
        : "Отправка файла…"
      : files.every(isImageFile)
        ? `Отправка ${n} фото…`
        : `Отправка ${n} файлов…`;
  if (btnSend) btnSend.disabled = true;
  toastWait(waitLabel);
  const timeoutMs = Math.min(600000, 90000 + n * 35000);
  try {
    const path =
      files.length === 1
        ? `/api/manager/applications/${appId}/messages/file`
        : `/api/manager/applications/${appId}/messages/files`;
    if (files.length === 1) {
      const fdOne = new FormData();
      fdOne.append("file", files[0], files[0].name || "file.bin");
      if (cap) fdOne.append("caption", cap);
      if (pendingReply?.msg_id) fdOne.append("reply_to_msg_id", pendingReply.msg_id);
      await apiForm(path, fdOne, { timeoutMs });
    } else {
      await apiForm(path, fd, { timeoutMs });
    }
    if (input) input.value = "";
    clearPendingAttachment();
    clearPendingReply();
    lastMessagesKey = "";
    await loadMessages(selectedId, { force: true });
    toast(sentAttachmentsMessage(files, { grouped: group }), 3200);
    if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
    loadApps().catch(() => {});
  } catch (err) {
    showActionError(err);
  } finally {
    composerSending = false;
    syncComposer();
  }
}

async function sendMessage() {
  if (!selectedId || composerSending) return;
  const app = selectedApp();
  if (!app?.can_act) {
    toast(app?.act_tip || "Нет доступа к переписке");
    return;
  }
  const text = input.value.trim();
  if (pendingAttachments.length) {
    await sendAttachments(
      pendingAttachments.map((x) => x.file),
      text
    );
    return;
  }
  if (!text) return;
  composerSending = true;
  const orderId = selectedId;
  const executorMode = isExecutorPanel();
  input.value = "";
  clearComposerDraft(orderId);
  syncComposer();
  setBusy(true);
  try {
    const body = { text };
    if (pendingReply?.msg_id) body.reply_to_msg_id = pendingReply.msg_id;
    const result = await api(executorMode ? `/api/manager/orders/${orderId}/executor-chat` : `/api/manager/applications/${chatAppId(app)}/messages`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    if (executorMode && !result.notified) toast("Сообщение сохранено. Уведомление появится при входе исполнителя в бота.", 4500);
    if (selectedId === orderId && executorMode === isExecutorPanel()) {
      clearPendingReply();
      await loadMessages(orderId, {force: true});
      await loadApps();
    }
    if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
  } catch (err) {
    if (selectedId === orderId && executorMode === isExecutorPanel()) { input.value = text; syncComposer(); }
    throw err;
  } finally {
    composerSending = false; syncComposer();
    setBusy(false);
  }
}

async function loadDevConfig() {
  const meta = document.querySelector('meta[name="dev-manager-id"]')?.content;
  if (meta) devManagerId = meta;
  try {
    const res = await fetch(apiUrl("/api/webapp-config"));
    const cfg = await res.json();
    if (cfg.dev_bypass && cfg.dev_manager_id) {
      devManagerId = String(cfg.dev_manager_id);
    }
    if (cfg.payment_requisites_template) {
      paymentRequisitesTemplate = String(cfg.payment_requisites_template);
    }
  } catch {
    /* ignore */
  }
}

function clearReceiptThumb() {
  const thumb = $("#receiptThumb");
  if (!thumb) return;
  thumb.classList.add("hidden");
  thumb.removeAttribute("src");
  thumb.onclick = null;
}

function renderReceiptFileButtons(app) {
  const box = $("#receiptFiles");
  if (!box) return;
  box.innerHTML = "";
  const files = (app.payment_receipt_files || []).filter((f) => f.file_id);
  if (!files.length && app.payment_receipt_file_id) {
    files.push({
      file_id: app.payment_receipt_file_id,
      kind: app.payment_receipt_kind || "file",
      name: app.payment_receipt_primary_name || app.payment_receipt_name || "чек",
      content_url: `/api/manager/applications/${app.id}/files/${app.payment_receipt_file_id}/content`,
    });
  }
  if (!files.length) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  files.forEach((f, idx) => {
    const row = document.createElement("div");
    row.className = "receipt-bar__file";
    const badge = document.createElement("span");
    badge.className = "receipt-bar__file-badge";
    const shortName = f.name || `Файл ${idx + 1}`;
    const ext = shortName.split(".").pop()?.slice(0, 4).toUpperCase() || "📎";
    badge.textContent = f.kind === "photo" ? "IMG" : ext;
    row.appendChild(badge);
    const label = document.createElement("span");
    label.className = "receipt-bar__file-name";
    label.textContent = shortName;
    label.title = shortName;
    row.appendChild(label);
    const actions = document.createElement("div");
    actions.className = "receipt-bar__file-actions";
    const meta = {
      file_id: f.file_id,
      kind: f.kind || "file",
      name: shortName,
      content_url: f.content_url,
    };
    const canPreview = canPreviewFileMeta(meta);
    if (canPreview) {
      const btnOpen = document.createElement("button");
      btnOpen.type = "button";
      btnOpen.className = "receipt-bar__mini-btn";
      btnOpen.textContent = "Открыть";
      btnOpen.title = "Просмотр";
      btnOpen.addEventListener("click", () => openFileViewer(meta));
      actions.appendChild(btnOpen);
    }
    const btnDl = document.createElement("button");
    btnDl.type = "button";
    btnDl.className = "receipt-bar__mini-btn";
    btnDl.textContent = "↓";
    btnDl.title = "Скачать";
    btnDl.addEventListener("click", () => downloadFileMeta(meta));
    actions.appendChild(btnDl);
    row.appendChild(actions);
    box.appendChild(row);
  });
}

async function refreshReceiptThumb(fileMeta) {
  const thumb = $("#receiptThumb");
  if (!thumb || !fileMeta || fileMeta.kind !== "photo") {
    clearReceiptThumb();
    return;
  }
  try {
    const blob = await fetchFileBlob(fileMeta.content_url);
    const url = URL.createObjectURL(blob);
    thumb.src = url;
    thumb.classList.remove("hidden");
    thumb.onclick = () => openFileViewer(fileMeta);
  } catch {
    clearReceiptThumb();
  }
}

async function waitInitData(maxMs = 2500) {
  const t0 = Date.now();
  while (Date.now() - t0 < maxMs) {
    if (initData()) return true;
    await new Promise((r) => setTimeout(r, 80));
  }
  return !!initData();
}

function showActionError(err) {
  toast(err.message || String(err));
  if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("error");
}

function showError(err) {
  let msg = err.message || String(err);
  if (!initData() && !devManagerId) {
    msg +=
      "\n\nОткройте из бота: «📱 Панель».\n" +
      "Для браузера: WEBAPP_DEV_BYPASS=1 в .env.";
  }
  errorBox.textContent = msg;
  errorBox.classList.remove("hidden");
  loader.classList.add("hidden");
}

async function boot() {
  try {
    await loadDevConfig();
    loadComposerDrafts();
    loadPrefs();
    syncEntityChrome();
    hookMainButton();
    await waitInitData();
    if (!initData() && !devManagerId) {
      throw new Error(
        tg
          ? "Нет данных Telegram. Закройте мини-приложение и снова откройте «📱 Панель» в боте."
          : "Откройте панель из бота или включите WEBAPP_DEV_BYPASS в .env."
      );
    }
    const me = await api("/api/manager/me");
    managerId = me.telegram_id;
    loadReadMap();
    appRoot?.classList.remove("hidden");
    loader?.classList.add("hidden");
    const embedded = new URLSearchParams(location.search);
    if (embedded.get("embedded") === "1") {
      document.body.classList.add("embedded-chat");
      panelEntity = embedded.get("role") === "executor" ? "executor" : "application";
      const id = embedded.get("id");
      const item = await api(`${apiEntityBase()}/${encodeURIComponent(id)}`);
      applications = [item];
      await loadMessageTemplates();
      selectApp(id);
      return;
    }
    await loadApps();
    await loadMessageTemplates();
    if (counts.attention > 0 && !localStorage.getItem(`${PREFS_KEY}_opened`)) {
      try {
        localStorage.setItem(`${PREFS_KEY}_opened`, "1");
      } catch {
        /* ignore */
      }
      if (listScope === "new" && !listQuery.trim()) {
        listScope = "attention";
        savePrefs();
        await loadApps();
      }
    }
    errorBox.classList.add("hidden");
    window.setInterval(refreshSlaLabels, 60_000);
  } catch (e) {
    showError(e);
  } finally {
    loader?.classList.add("hidden");
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    stopChatPoll();
    return;
  }
  if (selectedId) scheduleChatPoll();
});

$("#scopeTabs")?.addEventListener("click", (e) => {
  const btn = e.target.closest(".tab[data-scope]");
  if (!btn) return;
  setScope(btn.dataset.scope);
});


let searchDebounce = null;
$("#appSearch")?.addEventListener("input", (e) => {
  listQuery = e.target.value;
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(() => {
    savePrefs();
    const q = listQuery.trim();
    if (q.length >= 2) {
      loadApps().catch(showActionError);
      return;
    }
    if (crossScopeSearch) {
      crossScopeSearch = false;
      loadApps({ force: true }).catch(showActionError);
      return;
    }
    renderAppList();
  }, 450);
});

$("#filterChips")?.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip[data-filter]");
  if (!chip) return;
  listFilter = chip.dataset.filter || "all";
  document.querySelectorAll(".chip[data-filter]").forEach((c) => {
    c.classList.toggle("active", c === chip);
  });
  savePrefs();
  renderAppList();
});

function messageTemplatesBase() { return isExecutorPanel() ? "/api/manager/executor-message-templates" : "/api/manager/message-templates"; }

async function loadMessageTemplates() {
  const executorMode = isExecutorPanel();
  try {
    const data = await api(messageTemplatesBase());
    if (executorMode !== isExecutorPanel()) return;
    messageTemplates = data.templates || [];
  } catch {
    if (executorMode !== isExecutorPanel()) return;
    messageTemplates = [];
  }
  renderComposerTemplates();
}

function renderComposerTemplates() {
  const box = $("#composerTemplates");
  if (!box) return;
  const showBar = !box.hidden;
  box.innerHTML = "";
  for (const tpl of messageTemplates) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tpl-chip";
    if (tpl.id && tpl.id === lastMessageTemplateId) {
      btn.classList.add("tpl-chip--active");
    }
    btn.dataset.text = tpl.body || "";
    btn.dataset.id = tpl.id || "";
    btn.textContent = tpl.title || "Фраза";
    btn.title = (tpl.body || "").slice(0, 120);
    box.appendChild(btn);
  }
  const editBtn = document.createElement("button");
  editBtn.type = "button";
  editBtn.className = "tpl-chip tpl-chip--edit";
  editBtn.textContent = "Изменить";
  editBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    openMessageTemplatesDialog();
  });
  box.appendChild(editBtn);
  box.hidden = !showBar;
}

function syncMessageTemplateEditorChrome() {
  const del = $("#msgTplDelete");
  if (del) del.classList.toggle("hidden", !editingMessageTemplateId);
}

function resetMessageTemplateEditor() {
  editingMessageTemplateId = null;
  const t = $("#msgTplTitle");
  const b = $("#msgTplBody");
  if (t) t.value = "";
  if (b) b.value = "";
  const saveBtn = $("#msgTplSave");
  if (saveBtn) saveBtn.textContent = "Сохранить фразу";
  const heading = $("#messageTemplateEditorHeading");
  if (heading) heading.textContent = "Добавить новую фразу";
  syncMessageTemplateEditorChrome();
}

async function saveMessageTemplatesOrder() {
  const ids = messageTemplates.map((t) => t.id).filter(Boolean);
  if (ids.length < 2) return;
  try {
    const data = await api(`${messageTemplatesBase()}/order`, {
      method: "PUT",
      body: JSON.stringify({ ids }),
    });
    messageTemplates = data.templates || messageTemplates;
    renderComposerTemplates();
  } catch (err) {
    showActionError(err);
  }
}

function moveMessageTemplate(idx, delta) {
  const j = idx + delta;
  if (j < 0 || j >= messageTemplates.length) return;
  const next = [...messageTemplates];
  const tmp = next[idx];
  next[idx] = next[j];
  next[j] = tmp;
  messageTemplates = next;
  renderMessageTemplatesManageList();
  void saveMessageTemplatesOrder();
}

function renderMessageTemplatesManageList() {
  const list = $("#messageTemplatesList");
  if (!list) return;
  list.innerHTML = "";
  messageTemplates.forEach((tpl, idx) => {
    const li = document.createElement("li");
    li.className = "req-templates-list__item";
    const title = document.createElement("span");
    title.className = "req-templates-list__title";
    title.textContent = tpl.title || "—";
    li.appendChild(title);
    const up = document.createElement("button");
    up.type = "button";
    up.className = "tpl-sort-btn";
    up.textContent = "↑";
    up.disabled = idx === 0;
    up.title = "Выше";
    up.addEventListener("click", () => moveMessageTemplate(idx, -1));
    const down = document.createElement("button");
    down.type = "button";
    down.className = "tpl-sort-btn";
    down.textContent = "↓";
    down.disabled = idx === messageTemplates.length - 1;
    down.title = "Ниже";
    down.addEventListener("click", () => moveMessageTemplate(idx, 1));
    li.appendChild(up);
    li.appendChild(down);
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "ghost-btn ghost-btn--sm";
    edit.textContent = "Изменить";
    edit.addEventListener("click", () => {
      editingMessageTemplateId = tpl.id;
      const t = $("#msgTplTitle");
      const b = $("#msgTplBody");
      if (t) t.value = tpl.title || "";
      if (b) b.value = tpl.body || "";
      const saveBtn = $("#msgTplSave");
      if (saveBtn) saveBtn.textContent = "Обновить";
      const heading = $("#messageTemplateEditorHeading");
      if (heading) heading.textContent = "Редактирование фразы";
      syncMessageTemplateEditorChrome();
      focusDialogField("#msgTplTitle");
    });
    li.appendChild(edit);
    list.appendChild(li);
  });
  if (!messageTemplates.length) {
    list.innerHTML = '<li class="muted small">Пока пусто — добавьте фразу ниже.</li>';
  }
}

async function openMessageTemplatesDialog() {
  await loadMessageTemplates();
  resetMessageTemplateEditor();
  renderMessageTemplatesManageList();
  input?.blur();
  $("#messageTemplatesDialog")?.showModal();
  focusDialogField("#msgTplTitle");
}

$("#messageTemplatesClose")?.addEventListener("click", () => {
  $("#messageTemplatesDialog")?.close();
});
$("#msgTplCancelEdit")?.addEventListener("click", () => resetMessageTemplateEditor());
$("#msgTplDelete")?.addEventListener("click", async () => {
  if (!editingMessageTemplateId) return;
  if (!confirm("Удалить эту фразу?")) return;
  try {
    await api(
      `${messageTemplatesBase()}/${encodeURIComponent(editingMessageTemplateId)}`,
      { method: "DELETE" }
    );
    if (lastMessageTemplateId === editingMessageTemplateId) lastMessageTemplateId = null;
    await loadMessageTemplates();
    renderMessageTemplatesManageList();
    resetMessageTemplateEditor();
    toast("Фраза удалена");
  } catch (err) {
    showActionError(err);
  }
});
$("#msgTplSave")?.addEventListener("click", async () => {
  const title = ($("#msgTplTitle")?.value || "").trim();
  const body = ($("#msgTplBody")?.value || "").trim();
  if (title.length < 1 || body.length < 1) {
    toast("Укажите название и текст фразы");
    return;
  }
  try {
    if (editingMessageTemplateId) {
      await api(
        `${messageTemplatesBase()}/${encodeURIComponent(editingMessageTemplateId)}`,
        { method: "PUT", body: JSON.stringify({ title, body }) }
      );
    } else {
      await api(messageTemplatesBase(), {
        method: "POST",
        body: JSON.stringify({ title, body }),
      });
    }
    await loadMessageTemplates();
    renderMessageTemplatesManageList();
    resetMessageTemplateEditor();
    toast("Фраза сохранена");
  } catch (err) {
    showActionError(err);
  }
});

$("#composerTemplates")?.addEventListener("click", (e) => {
  if (e.target.closest(".tpl-chip--manage")) return;
  const chip = e.target.closest(".tpl-chip[data-text]");
  if (!chip || !input) return;
  const t = chip.getAttribute("data-text") || "";
  const id = chip.getAttribute("data-id");
  input.value = t;
  lastMessageTemplateId = id || null;
  renderComposerTemplates();
  input.focus();
});

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    $("#appSearch")?.focus();
  }
});

$("#btnRefresh")?.addEventListener("click", () => {
  errorBox.classList.add("hidden");
  loadApps({ force: true }).catch(showActionError);
  if (selectedId) {
    lastMessagesKey = "";
    lastMessagesFetchAt = 0;
    loadMessages(selectedId, { scrollToEnd: false, force: true }).catch(() => {});
  }
});

$("#fileLightboxClose")?.addEventListener("click", closeFileLightbox);
$("#fileLightbox")?.addEventListener("click", (e) => {
  if (e.target === $("#fileLightbox")) closeFileLightbox();
});
$("#btnAttach")?.addEventListener("click", () => {
  const app = selectedApp();
  if (!selectedId || !app?.can_act) {
    toast(app?.act_tip || "Сначала возьмите заявку");
    return;
  }
  $("#fileInput")?.click();
});
$("#fileInput")?.addEventListener("change", (e) => {
  const picked = e.target.files;
  if (picked?.length) addPendingFiles(picked);
  if (e.target) e.target.value = "";
});
$("#attachTrayAdd")?.addEventListener("click", () => $("#fileInput")?.click());
$("#attachTrayFolder")?.addEventListener("click", () => $("#fileInputDir")?.click());
$("#fileInputDir")?.addEventListener("change", (e) => {
  const picked = e.target.files;
  if (picked?.length) addPendingFiles(picked);
  if (e.target) e.target.value = "";
});
$("#attachTrayClearAll")?.addEventListener("click", () => clearPendingAttachment());
$("#attachTrayList")?.addEventListener("click", (e) => {
  const btn = e.target.closest(".attach-tray__remove");
  if (!btn?.dataset.attachId) return;
  removePendingAttachment(btn.dataset.attachId);
});
input?.addEventListener("input", () => {
  if (input && looksLikeLocalPath(input.value.trim())) {
    input.value = "";
    notifyLocalPathInsteadOfFile();
  }
  scheduleComposerDraftSave();
  syncComposer();
});
$("#btnSend")?.addEventListener("click", () => sendMessage().catch(showActionError));
$("#input")?.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v") {
    if (!anyDialogOpen()) void pasteFromSystemClipboard();
  }
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage().catch(showActionError);
  }
});
$("#btnBack")?.addEventListener("click", () => goBackToAppList());

$("#btnClaim")?.addEventListener("click", async () => {
  try {
    await postAction(`${apiEntityBase()}/${selectedId}/claim`);
    toast("Взято в работе");
    listScope = "mine";
    updateScopeTabs();
    await loadApps();
  } catch (e) {
    showActionError(e);
  }
});


async function afterPaymentConfirmed(data, prevAppId) {
  const orderId = data?.order_id;
  const short = (orderId || prevAppId || "").slice(0, 8);
  toast(
    orderId
      ? `Оплата подтверждена. Создан заказ #${short} — открыт раздел «Заказы».`
      : "Оплата подтверждена. Заявка переведена в работу."
  );
  stopChatPoll();
  closeFileLightbox();
  panelEntity = "order";
  listScope = "mine";
  savePrefs();
  syncEntityChrome();
  updateScopeTabs();
  selectedId = null;
  lastMessagesKey = "";
  document.body.classList.remove("chat-open");
  chatActive.classList.add("hidden");
  chatEmpty.classList.remove("hidden");
  renderOrderStrip(null);
  tg?.MainButton?.hide();
  await loadApps({ force: true });
  if (orderId) {
    const inList = applications.find((x) => x.id === orderId);
    if (inList) {
      selectApp(orderId);
    } else {
      try {
        const detail = await api(`/api/manager/orders/${orderId}`);
        applications.push(detail);
        selectApp(orderId);
      } catch {
        /* список уже обновлён */
      }
    }
  }
}

$("#btnPayOk")?.addEventListener("click", async () => {
  if (!selectedId) return;
  const appId = selectedId;
  setBusy(true);
  try {
    const data = await api(`/api/manager/applications/${appId}/payment/confirm`, {
      method: "POST",
      body: JSON.stringify({
        receipt_version: selectedApp()?.payment_receipt_version || "",
        actualAmount: selectedApp()?.price_rub || selectedApp()?.amount_due || 0,
        bankConfirmed: true,
      }),
    });
    if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
    await afterPaymentConfirmed(data, appId);
  } catch (e) {
    showActionError(e);
  } finally {
    setBusy(false);
  }
});

$("#btnPayNo")?.addEventListener("click", () => {
  if (!selectedId) return;
  $("#rejectNote").value = "";
  input?.blur();
  rejectDialog?.showModal();
  focusDialogField("#rejectNote");
});

function afterTerminalApplication(toastText) {
  toast(toastText);
  selectedId = null;
  document.body.classList.remove("chat-open");
  chatActive.classList.add("hidden");
  chatEmpty.classList.remove("hidden");
  stopChatPoll();
  closeFileLightbox();
  tg?.MainButton?.hide();
  renderOrderStrip(null);
  loadApps();
}

$("#btnRefuse")?.addEventListener("click", async () => {
  if (!selectedId) return;
  const app = selectedApp();
  if (app && !app.can_refuse) {
    showActionError(new Error(app.refuse_tip || "Отказ недоступен для этого статуса"));
    return;
  }
  if (
    !(await confirmAction(
      isOrderPanel()
        ? "Отменить заказ? Клиент увидит отмену."
        : "Отказать по заявке? Клиент увидит отмену; заявка уйдёт в «Закрытые»."
    ))
  )
    return;
  postAction(`${apiEntityBase()}/${selectedId}/refuse`)
    .then(() => afterTerminalApplication(isOrderPanel() ? "Заказ отменён" : "Отказ оформлен"))
    .catch(showActionError);
});

$("#btnOrderStep")?.addEventListener("click", async () => {
  if (!selectedId) return;
  const app = selectedApp();
  if (!app?.order_next_action) return;
  const label = app.order_next_label || "шаг";
  if (app.order_next_action === "deliver_accepted") {
    if ($("#requestAcceptanceConfirm")) return;
    const box = document.createElement("div"); box.id = "requestAcceptanceConfirm"; box.className = "executor-accepted-banner";
    box.innerHTML = '<div><b>Запросить проверку работы?</b><br>Заказчик получит сообщение и сможет открыть переданные файлы.</div><div><button type="button" class="pill-btn" data-confirm>Отправить запрос</button> <button type="button" class="pill-btn" data-cancel>Отмена</button></div>';
    $("#orderStrip").prepend(box);
    box.querySelector("[data-cancel]").addEventListener("click", () => box.remove());
    box.querySelector("[data-confirm]").addEventListener("click", async (event) => {
      event.currentTarget.disabled = true;
      try { await postAction(`/api/manager/orders/${app.id}/advance`, {action: "deliver_accepted"}); toast("Запрос отправлен заказчику"); box.remove(); }
      catch (err) { event.currentTarget.disabled = false; showActionError(err); }
    });
    return;
  }
  if (!(await confirmAction(`Выполнить: «${label}»?`))) return;
  postAction(`${apiEntityBase()}/${selectedId}/advance`, {
    action: app.order_next_action,
  })
    .then(() => toast(label))
    .catch(showActionError);
});

async function switchPanel(next, orderId = null) {
  goBackToAppList();
  if (loadAppsInFlight) await loadAppsInFlight.catch(() => {});
  panelEntity = next;
  messageTemplates = [];
  await loadMessageTemplates();
  if (panelEntity !== next) return;
  if (panelEntity === "application" && listScope === "archive") listScope = "new";
  if (isOrderPanel() && listScope === "new") listScope = "mine";
  crossScopeSearch = false;
  listFilter = "all";
  document.querySelectorAll(".chip[data-filter]").forEach(c => c.classList.toggle("active", c.dataset.filter === "all"));
  savePrefs();
  syncEntityChrome();
  updateScopeTabs();
  try {
    await loadApps({force: true});
    if (panelEntity !== next || !orderId) return;
    if (!applications.some(a => a.id === orderId)) {
      const order = await api(`/api/manager/orders/${orderId}`);
      if (panelEntity !== next || !order.executor_telegram_id || !order.can_act) return;
      applications.push(order);
    }
    selectApp(orderId);
  } catch (e) { showActionError(e); }
}
$("#btnEntitySwitch")?.addEventListener("click", () => switchPanel(isOrderPanel() ? "application" : "order"));
$("#btnExecutorSection")?.addEventListener("click", () => switchPanel("executor"));
$("#btnExecutorChat")?.addEventListener("click", () => {
  const app = selectedApp();
  if (!app?.executor_telegram_id) { toast("Чат откроется после принятия заказа исполнителем"); return; }
  switchPanel("executor", app.order_id || app.id);
});
$("#btnCustomerChat")?.addEventListener("click", () => {
  const app = selectedApp();
  if (!isExecutorPanel() || !app?.application_id) return;
  switchPanel("order", app.id);
});

$("#btnComplete")?.addEventListener("click", async () => {
  if (!selectedId) return;
  const app = selectedApp();
  if (app && !app.can_complete) {
    showActionError(
      new Error(app.complete_tip || "Завершить можно только заявку в работе")
    );
    return;
  }
  if (
    !(await confirmAction(
      isOrderPanel()
        ? "Закрыть заказ? Клиент увидит завершение; заявка уйдёт в «Закрытые»."
        : "Завершить заявку? Клиент увидит, что работа выполнена; заявка уйдёт в «Закрытые»."
    ))
  )
    return;
  postAction(`${apiEntityBase()}/${selectedId}/complete`)
    .then(() => afterTerminalApplication(isOrderPanel() ? "Заказ закрыт" : "Заявка завершена"))
    .catch(showActionError);
});

function refreshSlaLabels() {
  if (!applications.length && !selectedId) return;
  renderAppList();
  const app = selectedApp();
  if (app) renderOrderStrip(app);
}

function updatePriceFormSaveState() {
  const btn = $("#priceSaveBtn");
  if (!btn) return;
  const price = parseInt(String($("#priceInput")?.value || "").replace(/\s/g, ""), 10);
  const req = ($("#requisitesInput")?.value || "").trim();
  let ok = Number.isFinite(price) && price > 0 && req.length >= 3;
  if ($("#stagedPayment")?.checked) {
    const stages = [1, 2, 3].map((i) => ({
      description: ($(`#stageDescription${i}`)?.value || "").trim(),
      amount: Number($(`#stageAmount${i}`)?.value),
    }));
    ok = ok && stages.every((s) => s.description && Number.isInteger(s.amount) && s.amount > 0)
      && stages.reduce((sum, s) => sum + s.amount, 0) === price;
  }
  btn.disabled = !ok;
}

function insertRequisitesTemplate(tpl) {
  const reqEl = $("#requisitesInput");
  if (!reqEl || !tpl?.body) return;
  const body = String(tpl.body).trim();
  reqEl.value = body;
  lastInsertedTemplateId = tpl.id || null;
  renderReqTemplateChips();
  updatePriceFormSaveState();
  reqEl.focus();
}

async function loadRequisitesTemplates() {
  try {
    const data = await api("/api/manager/requisites-templates");
    requisitesTemplates = data.templates || [];
  } catch {
    requisitesTemplates = [];
  }
  renderReqTemplateChips();
}

function renderReqTemplateChips() {
  const box = $("#reqTemplateChips");
  if (!box) return;
  box.innerHTML = "";
  if (!requisitesTemplates.length) {
    box.textContent = "Нет шаблонов — нажмите «Изменить», чтобы добавить.";
    return;
  }
  for (const tpl of requisitesTemplates) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tpl-chip--insert";
    if (tpl.id && tpl.id === lastInsertedTemplateId) {
      btn.classList.add("tpl-chip--insert--active");
    }
    btn.textContent = tpl.title || "Шаблон";
    btn.title = (tpl.body || "").slice(0, 120);
    btn.addEventListener("click", () => insertRequisitesTemplate(tpl));
    box.appendChild(btn);
  }
}

function syncSelectedTemplateFromRequisitesField() {
  const reqEl = $("#requisitesInput");
  if (!reqEl) return;
  const cur = reqEl.value.trim();
  if (!cur) {
    lastInsertedTemplateId = null;
    renderReqTemplateChips();
    return;
  }
  const hit = requisitesTemplates.find((t) => String(t.body || "").trim() === cur);
  lastInsertedTemplateId = hit?.id || null;
  renderReqTemplateChips();
  updatePriceFormSaveState();
}

function syncReqTemplateEditorChrome() {
  const del = $("#reqTplDelete");
  if (del) del.classList.toggle("hidden", !editingReqTemplateId);
}

function resetReqTemplateEditor() {
  editingReqTemplateId = null;
  const t = $("#reqTplTitle");
  const b = $("#reqTplBody");
  if (t) t.value = "";
  if (b) b.value = "";
  const saveBtn = $("#reqTplSave");
  if (saveBtn) saveBtn.textContent = "Сохранить шаблон";
  const heading = $("#reqTemplateEditorHeading");
  if (heading) heading.textContent = "Добавить новый шаблон";
  syncReqTemplateEditorChrome();
}

function renderReqTemplatesManageList() {
  const list = $("#reqTemplatesList");
  if (!list) return;
  list.innerHTML = "";
  for (const tpl of requisitesTemplates) {
    const li = document.createElement("li");
    li.className = "req-templates-list__item";
    const title = document.createElement("span");
    title.className = "req-templates-list__title";
    title.textContent = tpl.title || "—";
    li.appendChild(title);
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "ghost-btn ghost-btn--sm";
    edit.textContent = "Изменить";
    edit.addEventListener("click", () => {
      editingReqTemplateId = tpl.id;
      const t = $("#reqTplTitle");
      const b = $("#reqTplBody");
      if (t) t.value = tpl.title || "";
      if (b) b.value = tpl.body || "";
      const saveBtn = $("#reqTplSave");
      if (saveBtn) saveBtn.textContent = "Обновить";
      const heading = $("#reqTemplateEditorHeading");
      if (heading) heading.textContent = "Редактирование шаблона";
      syncReqTemplateEditorChrome();
      focusDialogField("#reqTplTitle");
    });
    li.appendChild(edit);
    list.appendChild(li);
  }
  if (!requisitesTemplates.length) {
    list.innerHTML = '<li class="muted small">Пока пусто — добавьте шаблон ниже.</li>';
  }
}

$("#btnPrice")?.addEventListener("click", async () => {
  const app = selectedApp();
  if (!app || !app.can_act) return;
  if (!app.needs_price && !app.needs_payment_form) return;
  $("#priceAppHint").textContent = `${app.id_short} · ${app.topic}`;
  const note = $("#priceDialogNote");
  if (note) {
    note.textContent = app.needs_price
      ? "После сохранения клиент получит кнопку «Оплатить»."
      : "Обновление до отправки чека клиентом.";
  }
  $("#priceInput").value =
    app.price_rub != null && app.price_rub > 0 ? String(app.price_rub) : "";
  $("#stagedPaymentOptions")?.classList.toggle("hidden", !app.needs_price || !["thesis_higher", "thesis_spo"].includes(app.work_type_code));
  $("#stagedPayment").checked = false;
  $("#stagedPaymentFields")?.classList.add("hidden");
  for (const i of [1, 2, 3]) {
    $(`#stageDescription${i}`).value = app.work_details?.parts?.[i - 1] || "";
    $(`#stageDescription${i}`).disabled = true;
    $(`#stageAmount${i}`).value = "";
    $(`#stageAmount${i}`).disabled = true;
  }
  await loadRequisitesTemplates();
  const reqEl = $("#requisitesInput");
  lastInsertedTemplateId = null;
  if (reqEl) reqEl.value = "";
  renderReqTemplateChips();
  if (!reqEl?.dataset.tplInputBound) {
    reqEl?.addEventListener("input", () => {
      syncSelectedTemplateFromRequisitesField();
      updatePriceFormSaveState();
    });
    if (reqEl) reqEl.dataset.tplInputBound = "1";
  }
  if (!$("#priceInput")?.dataset.priceBound) {
    $("#priceInput")?.addEventListener("input", updatePriceFormSaveState);
    const pi = $("#priceInput");
    if (pi) pi.dataset.priceBound = "1";
  }
  updatePriceFormSaveState();
  input?.blur();
  priceDialog.showModal();
  focusDialogField("#priceInput");
});

$("#btnReqTemplatesManage")?.addEventListener("click", async () => {
  await loadRequisitesTemplates();
  resetReqTemplateEditor();
  renderReqTemplatesManageList();
  input?.blur();
  $("#reqTemplatesDialog")?.showModal();
  focusDialogField("#reqTplTitle");
});

$("#reqTemplatesClose")?.addEventListener("click", () => {
  $("#reqTemplatesDialog")?.close();
});

$("#reqTplCancelEdit")?.addEventListener("click", () => resetReqTemplateEditor());
$("#reqTplDelete")?.addEventListener("click", async () => {
  if (!editingReqTemplateId) return;
  if (!confirm("Удалить этот шаблон реквизитов?")) return;
  try {
    await api(
      `/api/manager/requisites-templates/${encodeURIComponent(editingReqTemplateId)}`,
      { method: "DELETE" }
    );
    if (lastInsertedTemplateId === editingReqTemplateId) lastInsertedTemplateId = null;
    await loadRequisitesTemplates();
    renderReqTemplatesManageList();
    resetReqTemplateEditor();
    toast("Шаблон удалён");
  } catch (e) {
    showActionError(e);
  }
});

$("#reqTplSave")?.addEventListener("click", async () => {
  const title = ($("#reqTplTitle")?.value || "").trim();
  const body = ($("#reqTplBody")?.value || "").trim();
  if (title.length < 1 || body.length < 3) {
    toast("Укажите название и текст шаблона");
    return;
  }
  try {
    if (editingReqTemplateId) {
      await api(
        `/api/manager/requisites-templates/${encodeURIComponent(editingReqTemplateId)}`,
        {
          method: "PUT",
          body: JSON.stringify({ title, body }),
        }
      );
    } else {
      await api("/api/manager/requisites-templates", {
        method: "POST",
        body: JSON.stringify({ title, body }),
      });
    }
    await loadRequisitesTemplates();
    renderReqTemplatesManageList();
    resetReqTemplateEditor();
    toast("Шаблон сохранён");
  } catch (e) {
    showActionError(e);
  }
});
$("#priceCancel")?.addEventListener("click", () => priceDialog.close());
$("#stagedPayment")?.addEventListener("change", (e) => {
  $("#stagedPaymentFields")?.classList.toggle("hidden", !e.target.checked);
  for (const i of [1, 2, 3]) {
    $(`#stageDescription${i}`).disabled = !e.target.checked;
    $(`#stageAmount${i}`).disabled = !e.target.checked;
  }
  updatePriceFormSaveState();
});
for (const i of [1, 2, 3]) {
  $(`#stageDescription${i}`)?.addEventListener("input", updatePriceFormSaveState);
  $(`#stageAmount${i}`)?.addEventListener("input", updatePriceFormSaveState);
}
$("#priceForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const app = selectedApp();
  if (!app) return;
  const price = parseInt(String($("#priceInput").value || "").replace(/\s/g, ""), 10);
  const payment_requisites = ($("#requisitesInput")?.value || "").trim();
  if (!selectedId || !price) return;
  if (payment_requisites.length < 3) {
    toast("Укажите реквизиты для перевода");
    return;
  }
  const path = app.needs_price
    ? `/api/manager/applications/${selectedId}/quote`
    : `/api/manager/applications/${selectedId}/payment-form`;
  setBusy(true);
  try {
    const payment_stages = $("#stagedPayment")?.checked
      ? [1, 2, 3].map((i) => ({ description: $(`#stageDescription${i}`).value.trim(), amount_rub: Number($(`#stageAmount${i}`).value) }))
      : null;
    await api(path, {
      method: "POST",
      body: JSON.stringify({ price_rub: price, payment_requisites, payment_stages }),
    });
    priceDialog.close();
    $("#priceInput").value = "";
    if ($("#requisitesInput")) $("#requisitesInput").value = "";
    toast(app.needs_price ? "Форма оплаты отправлена клиенту" : "Форма оплаты обновлена");
    await loadApps();
    await refreshSelectedApp();
    await loadMessages(selectedId);
  } catch (err) {
    showActionError(err);
  } finally {
    setBusy(false);
  }
});

$("#rejectCancel")?.addEventListener("click", () => rejectDialog.close());
$("#rejectForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const note = ($("#rejectNote")?.value || "").trim();
  rejectDialog.close();
  try {
    await postAction(`/api/manager/applications/${selectedId}/payment/reject`, {
      note,
      receipt_version: selectedApp()?.payment_receipt_version || "",
    });
    toast("Клиент уведомлён");
  } catch (err) {
    showActionError(err);
  }
});

function initReplyBar() {
  $("#replyBarClose")?.addEventListener("click", clearPendingReply);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && pendingReply) {
      clearPendingReply();
    }
  });
}

function setChatSearchOpen(open) {
  const bar = $("#chatThreadSearchBar");
  const btn = $("#btnChatSearch");
  if (bar) bar.classList.toggle("hidden", !open);
  btn?.classList.toggle("is-active", !!open);
  if (open) {
    requestAnimationFrame(() => $("#chatThreadSearch")?.focus());
  } else {
    const inp = $("#chatThreadSearch");
    if (inp) inp.value = "";
    threadSearchQuery = "";
    applyThreadSearchFilter();
    input?.focus();
  }
}

$("#btnChatSearch")?.addEventListener("click", () => {
  const bar = $("#chatThreadSearchBar");
  const open = bar?.classList.contains("hidden");
  setChatSearchOpen(!!open);
});
$("#chatThreadSearchClose")?.addEventListener("click", () => setChatSearchOpen(false));
$("#chatThreadSearch")?.addEventListener("input", (e) => {
  threadSearchQuery = e.target.value || "";
  if (threadSearchQuery.trim().length >= 2) {
    renderMessages(threadMessagesCache, { scrollToEnd: false });
  } else {
    applyThreadSearchFilter();
  }
});

initClientMsgContextMenu();
initMediaContextMenu();
initReplyBar();
initModalDialogInputs();
initDialogPasteTextFirst();
initComposerPaste();
initChatFileDrop();
boot();

function formatMoscowDeadline(value) {
  return new Intl.DateTimeFormat("ru-RU", {timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"}).format(new Date(value)) + " МСК";
}
function moscowInputValue(value) {
  if (!value) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23"}).formatToParts(new Date(value));
  const p = Object.fromEntries(parts.map(x => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
let deadlineOrderId = null;
$("#btnOrderDeadline")?.addEventListener("click", () => {
  const order = selectedApp(); if (!order) return;
  deadlineOrderId = order.id; $("#deadlineInput").value = moscowInputValue(order.deadline_at);
  $("#deadlineDialog").showModal();
});
$("#deadlineCancel")?.addEventListener("click", () => $("#deadlineDialog").close());
async function saveOrderDeadline(value) {
  if (!deadlineOrderId) return;
  try {
    const result = await api(`/api/manager/orders/${deadlineOrderId}/deadline`, {method: "PUT", body: JSON.stringify({deadline_at: value})});
    $("#deadlineDialog").close(); toast(result.executor_notified ? "Срок сохранён, исполнитель уведомлён" : "Срок сохранён");
    await loadApps();
  } catch (e) { showActionError(e); }
}
$("#deadlineForm")?.addEventListener("submit", (e) => {
  e.preventDefault(); const value = $("#deadlineInput").value;
  if (!value) { toast("Укажите срок или нажмите «Убрать срок»"); return; }
  saveOrderDeadline(`${value}:00+03:00`);
});
$("#deadlineClear")?.addEventListener("click", () => saveOrderDeadline(null));

let workReviewOrderId = null;
async function loadWorkReview() {
  const orderId = workReviewOrderId;
  const data = await api(`/api/manager/orders/${orderId}/work-submissions`);
  if (orderId !== workReviewOrderId) return;
  const container = $("#workReviewVersions"); container.replaceChildren();
  for (const row of [...data.submissions].reverse()) {
    const section = document.createElement("details"); section.className = "work-review-version";
    section.open = row.id === data.submissions.at(-1)?.id;
    const title = document.createElement("summary");
    const labels = {review: "на проверке", accepted: "принята", revision: "возвращена на доработку"};
    const stageLabel = Number.isInteger(row.stage) ? `Часть ${row.stage + 1} · ` : "";
    title.textContent = `${stageLabel}Версия ${row.version} · ${labels[row.status] || row.status} · ${formatTime(row.submitted_at)} · файлов: ${(row.files || []).length}`; section.append(title);
    if (row.comment) { const p = document.createElement("p"); p.textContent = `Комментарий исполнителя: ${row.comment}`; section.append(p); }
    const canDeliver = row.status === "accepted" && row.id === data.submissions.at(-1)?.id && data.status === "quality_accepted";
    let selectAll = null;
    if (canDeliver && (row.files || []).some((_, index) => !(row.customer_delivered_indices || []).includes(index))) {
      const all = document.createElement("label"); all.className = "work-select-all";
      selectAll = document.createElement("input"); selectAll.type = "checkbox"; selectAll.checked = true;
      all.append(selectAll, document.createTextNode(" Все файлы для передачи")); section.append(all);
    }
    (row.files || []).forEach((item, index) => {
      const line = document.createElement("div"); line.className = "work-file-row";
      const delivered = (row.customer_delivered_indices || []).includes(index);
      if (canDeliver && !delivered) { const choice = document.createElement("input"); choice.type = "checkbox"; choice.checked = true; choice.dataset.workIndex = index; choice.setAttribute("aria-label", `Передать файл ${index + 1}: ${item.name || "файл"} заказчику`); line.append(choice); }
      const b = document.createElement("button"); b.type = "button"; b.className = "executor-chat-file";
      const size = item.size ? ` · ${(item.size / 1048576).toFixed(2)} МБ` : "";
      b.textContent = `📎 ${index + 1}. ${item.name || "Файл"}${size}${delivered ? " · передан заказчику" : ""} · Просмотреть`;
      const meta = {name: item.name || "Файл", kind: item.kind, content_url: `/api/manager/orders/${orderId}/work-submissions/${row.id}/files/${index}`};
      b.addEventListener("click", () => { $("#workReviewDialog").appendChild($("#fileLightbox")); openFileViewer(meta).catch(showActionError); }); line.append(b); section.append(line);
    });
    if (row.review_comment) { const p = document.createElement("p"); p.textContent = `Комментарий менеджера: ${row.review_comment}`; section.append(p); }
    if (canDeliver && selectAll) {
      const help = document.createElement("p"); help.className = "work-delivery-help"; help.textContent = "Файлы выбраны. Снимите отметки с тех, которые пока не нужно отправлять."; section.append(help);
      const send = document.createElement("button"); send.type = "button"; send.className = "pill-btn";
      const updateSelection = () => {
        const choices = [...section.querySelectorAll("input[data-work-index]")];
        const count = choices.filter(el => el.checked).length;
        selectAll.checked = count === choices.length;
        selectAll.indeterminate = count > 0 && count < choices.length;
        send.disabled = count === 0;
        send.textContent = count ? `Передать заказчику (${count})` : "Выберите файлы для передачи";
      };
      selectAll.addEventListener("change", () => { section.querySelectorAll("input[data-work-index]").forEach(el => { el.checked = selectAll.checked; }); updateSelection(); });
      section.querySelectorAll("input[data-work-index]").forEach(el => el.addEventListener("change", updateSelection));
      updateSelection();
      const confirmation = document.createElement("div"); confirmation.className = "work-delivery-confirm hidden";
      const prompt = document.createElement("p");
      const confirm = document.createElement("button"); confirm.type = "button"; confirm.className = "pill-btn pill-btn--accent"; confirm.textContent = "Да, передать";
      const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "pill-btn"; cancel.textContent = "Назад к выбору";
      confirmation.append(prompt, confirm, cancel);
      let selectedIndices = [];
      send.addEventListener("click", () => {
        const indices = [...section.querySelectorAll("input[data-work-index]:checked")].map(el => Number(el.dataset.workIndex));
        if (!indices.length) { toast("Выберите файлы"); return; }
        selectedIndices = indices;
        prompt.textContent = `Передать заказчику файлов: ${indices.length}? Файлы появятся в переписке с заказчиком.`;
        send.classList.add("hidden"); confirmation.classList.remove("hidden");
        section.querySelectorAll("input[type=checkbox]").forEach(el => { el.disabled = true; });
      });
      cancel.addEventListener("click", () => { confirmation.classList.add("hidden"); send.classList.remove("hidden"); section.querySelectorAll("input[type=checkbox]").forEach(el => { el.disabled = false; }); updateSelection(); });
      confirm.addEventListener("click", async () => {
        confirm.disabled = true; cancel.disabled = true; confirm.textContent = "Передаём…";
        try { const result = await api(`/api/manager/orders/${orderId}/work-submissions/deliver`, {method: "POST", body: JSON.stringify({submission_id: row.id, indices: selectedIndices})}); toast(result.failed.length ? `Передано: ${result.sent.length}; не удалось: ${result.failed.length}` : `Передано файлов: ${result.sent.length}`); await loadWorkReview(); await loadApps({force: true}); } catch (e) { showActionError(e); confirm.disabled = false; cancel.disabled = false; confirm.textContent = "Да, передать"; await loadApps({force: true}); }
      }); section.append(send, confirmation);
    } else if (canDeliver) {
      const done = document.createElement("p"); done.className = "work-delivery-help"; done.textContent = "Все файлы этой версии переданы заказчику. Теперь запросите приёмку."; section.append(done);
    }
    container.append(section);
  }
  $("#workReviewForm").classList.toggle("hidden", data.status !== "quality_review" || data.submissions.at(-1)?.status !== "review");
}
$("#btnWorkReview")?.addEventListener("click", async () => {
  workReviewOrderId = selectedId; $("#workReviewComment").value = "";
  $("#workReviewVersions").textContent = "Загрузка…"; $("#workReviewDialog").showModal();
  try { await loadWorkReview(); } catch (e) { showActionError(e); }
});
$("#workReviewClose")?.addEventListener("click", () => $("#workReviewDialog").close());
$("#workReviewDialog")?.addEventListener("close", () => { workReviewOrderId = null; closeFileLightbox(); document.body.appendChild($("#fileLightbox")); });
async function reviewWork(decision) {
  const orderId = workReviewOrderId, comment = $("#workReviewComment").value.trim();
  if (!orderId) return;
  if (decision === "revise" && !comment) { toast("Напишите, что нужно исправить"); return; }
  const buttons = [$("#workReviewAccept"), $("#workReviewRevise")]; buttons.forEach(b => b.disabled = true);
  try {
    const result = await api(`/api/manager/orders/${orderId}/work-submissions/review`, {method: "POST", body: JSON.stringify({decision, comment})});
    toast(result.executor_notified ? "Решение сохранено, исполнитель уведомлён" : "Решение сохранено; уведомление не доставлено");
    if (orderId === workReviewOrderId) $("#workReviewDialog").close();
    if (selectedId === orderId && isExecutorPanel()) { lastMessagesKey = ""; await loadMessages(orderId, {force: true}); }
    await loadApps();
  } catch (e) { showActionError(e); } finally { buttons.forEach(b => b.disabled = false); }
}
$("#workReviewAccept")?.addEventListener("click", () => reviewWork("accept"));
$("#workReviewRevise")?.addEventListener("click", () => reviewWork("revise"));
