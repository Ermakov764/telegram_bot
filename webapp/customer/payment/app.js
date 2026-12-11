const tg = window.Telegram?.WebApp;

const $ = (id) => document.getElementById(id);

let appId = null;
let selectedFiles = [];
let view = null;

const MAX_RECEIPT_FILES = 3;

function show(el) {
  el?.classList.remove("is-hidden");
}

function hide(el) {
  el?.classList.add("is-hidden");
}

function setVisible(el, on) {
  if (!el) return;
  if (on) show(el);
  else hide(el);
}

function initTelegram() {
  const root = document.documentElement;
  const p = tg?.themeParams || {};
  for (const key of Object.keys(p)) {
    if (p[key]) root.style.setProperty(`--tg-theme-${key.replace(/_/g, "-")}`, p[key]);
  }
  if (p.bg_color) document.body.style.background = p.bg_color;
  if (p.text_color) document.body.style.color = p.text_color;
  const loaderText = document.querySelector(".loader__text");
  if (loaderText) {
    loaderText.style.color =
      p.hint_color || p.subtitle_text_color || p.text_color || "#b8bac4";
  }
  if (!tg) return;
  document.body.classList.add("tg-webapp");
  tg.ready();
  tg.expand();
  if (typeof tg.disableVerticalSwipes === "function") {
    try {
      tg.disableVerticalSwipes();
    } catch {
      /* ignore */
    }
  }
  if (typeof tg.setHeaderColor === "function" && p.bg_color) {
    try {
      tg.setHeaderColor(p.bg_color);
    } catch {
      /* ignore */
    }
  }
}

function apiUrl(path) {
  const base = window.location.origin;
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

function parseApiError(data, fallback) {
  const d = data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return d.map((x) => x.msg || x).join("; ");
  return fallback;
}

function authHeaders() {
  const headers = { Accept: "application/json" };
  if (window.location.hostname.includes("ngrok")) {
    headers["ngrok-skip-browser-warning"] = "1";
  }
  if (tg?.initData) {
    headers.Authorization = `tma ${tg.initData}`;
    headers["X-Telegram-Init-Data"] = tg.initData;
  }
  const dev = document.querySelector('meta[name="dev-customer-id"]');
  if (dev?.content) headers["X-Dev-Customer-Id"] = dev.content;
  return headers;
}

function telemetryId() {
  try {
    return crypto.randomUUID();
  } catch {
    return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }
}

function trackProduct(eventName, properties = {}) {
  if (!appId) return;
  const headers = { "Content-Type": "application/json", ...authHeaders() };
  fetch(apiUrl("/api/superuser/telemetry/events"), {
    method: "POST",
    headers,
    keepalive: true,
    body: JSON.stringify({
      events: [{
        event_id: telemetryId(),
        event_name: eventName,
        occurred_at: new Date().toISOString(),
        attempt_id: appId,
        session_id: `payment:${appId}`.slice(0, 80),
        screen_id: "payment",
        ui_version: "customer_payment_v1",
        properties,
      }],
    }),
  }).catch(() => {
    /* Telemetry is best-effort and must not block payment. */
  });
}

function showError(msg) {
  hide($("loader"));
  hide($("app"));
  $("errorText").textContent = msg;
  show($("error"));
}

function formatRub(n) {
  if (n == null || n === 0) return null;
  return `${Number(n).toLocaleString("ru-RU")} ₽`;
}

function maxReceiptFiles() {
  return Math.min(view?.max_receipt_files || MAX_RECEIPT_FILES, MAX_RECEIPT_FILES);
}

let uploadBusy = false;
let uploadHintTimer = null;

function updateSubmitState() {
  const btn = $("btnSubmit");
  if (!btn) return;
  const can =
    view?.can_submit && selectedFiles.length > 0 && !view?.payment_pending && !uploadBusy;
  btn.disabled = !can;
}

function setUploadBusy(busy, { count = 0 } = {}) {
  uploadBusy = busy;
  const app = $("app");
  const overlay = $("uploadOverlay");
  const drop = $("fileDrop");
  const closeBtn = $("btnCloseTop");
  if (busy) {
    app?.classList.add("pay-app--busy");
    show(overlay);
    $("uploadOverlaySub").textContent =
      count > 1
        ? `Обрабатываем ${count} файла. Обычно 5–15 секунд.`
        : "Загружаем файл на сервер. Обычно 5–15 секунд.";
    const hints = [
      "Загружаем файлы…",
      "Передаём в Telegram…",
      "Отправляем менеджеру на проверку…",
    ];
    let step = 0;
    $("uploadOverlayTitle").textContent = hints[0];
    uploadHintTimer = window.setInterval(() => {
      step = (step + 1) % hints.length;
      const t = $("uploadOverlayTitle");
      if (t) t.textContent = hints[step];
    }, 1800);
    drop?.classList.add("file-drop--muted");
    if (closeBtn) closeBtn.disabled = true;
  } else {
    app?.classList.remove("pay-app--busy");
    hide(overlay);
    if (uploadHintTimer) {
      clearInterval(uploadHintTimer);
      uploadHintTimer = null;
    }
    drop?.classList.remove("file-drop--muted");
    if (closeBtn) closeBtn.disabled = false;
  }
  updateSubmitState();
}

function renderFileList() {
  const list = $("fileList");
  if (!list) return;
  list.innerHTML = "";
  if (!selectedFiles.length) {
    hide(list);
    $("fileDropTitle").textContent = "Нажмите, чтобы выбрать";
    return;
  }
  show(list);
  const atMax = selectedFiles.length >= maxReceiptFiles();
  $("fileDropTitle").textContent = atMax
    ? "Лимит файлов — нажмите ×, чтобы заменить"
    : `Выбрано ${selectedFiles.length} — нажмите, чтобы добавить`;
  for (let i = 0; i < selectedFiles.length; i++) {
    const file = selectedFiles[i];
    const li = document.createElement("li");
    li.className = "file-list__item";
    li.innerHTML = `<span class="file-list__name">${escapeHtml(file.name)}</span>`;
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "file-list__remove";
    rm.setAttribute("aria-label", "Удалить файл");
    rm.textContent = "×";
    rm.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      selectedFiles.splice(i, 1);
      syncFileInput();
      renderFileList();
      updateSubmitState();
    });
    li.appendChild(rm);
    list.appendChild(li);
  }
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function syncFileInput() {
  const input = $("fileInput");
  if (!input || typeof DataTransfer === "undefined") return;
  const dt = new DataTransfer();
  for (const f of selectedFiles) dt.items.add(f);
  input.files = dt.files;
}

function renderView(data) {
  view = data;
  $("idShort").textContent = data.id_short || "—";
  $("appTitle").textContent = (data.topic || "Заявка").slice(0, 120);
  const meta = [data.work_type, data.status === "awaiting_payment" ? "ожидает оплаты" : ""]
    .filter(Boolean)
    .join(" · ");
  $("appMeta").textContent = meta || "";

  const priceStr = formatRub(data.price_rub);
  $("priceRub").textContent = priceStr || "Сумма уточняется";
  const schedule = data.payment_schedule || data.payment_stages || [];
  setVisible($("partsHint"), schedule.length > 1 || data.parts_count > 1);
  if (schedule.length > 1) {
    const current = schedule[Math.min(data.current_stage || 0, schedule.length - 1)] || schedule[0];
    $("partsHint").textContent = `Платёж ${current.payment_code || "П" + (current.sequence || 1)} из ${schedule.length} · ${current.description || ""} · всего ${formatRub(data.total_price_rub)}`;
  } else if (data.parts_count > 1) {
    $("partsHint").textContent = `Оплата за весь заказ (${data.parts_count} частей)`;
  }

  const req = (data.payment_requisites || "").trim();
  $("requisites").textContent = req || "Менеджер ещё не указал реквизиты в системе.";
  $("transferHint").textContent = [data.transfer_comment_hint || `#${data.id_short}`, data.payment_comment].filter(Boolean).join(" · ");
  $("maxMb").textContent = String(data.max_file_mb || 20);
  $("maxFiles").textContent = String(data.max_receipt_files || MAX_RECEIPT_FILES);

  hide($("panelPending"));
  hide($("panelBlocked"));
  hide($("panelPay"));
  hide($("panelQuote"));
  hide($("bannerReject"));

  if (data.can_accept_quote) {
    show($("panelQuote"));
    $("quotePrice").textContent = formatRub(data.price_rub_quote || data.total_price_rub) || "—";
    $("btnAcceptQuote").disabled = false;
    $("quoteSchedule").innerHTML = (data.payment_schedule || [])
      .map((row) => `<li>${row.payment_code || "П" + row.sequence}: ${formatRub(row.amount_rub) || "—"}${row.before_delivery ? " — до выдачи" : " — до начала работы"}</li>`)
      .join("");
    return;
  }

  if (data.payment_pending) {
    show($("panelPending"));
    const rc = data.receipt?.name;
    const cnt = data.receipt?.count || 0;
    let pending = "";
    if (rc) {
      pending = cnt > 1 ? `Чеки (${cnt}): ${rc}` : `Чек: ${rc}`;
    }
    $("pendingReceipt").textContent = pending;
    return;
  }

  if (!data.can_pay) {
    show($("panelBlocked"));
    if (data.status !== "awaiting_payment") {
      $("blockedTitle").textContent = "Оплата не требуется";
      $("blockedText").textContent =
        "Заявка уже на другом этапе. Вернитесь в бот и откройте карточку.";
    } else if (!priceStr) {
      $("blockedTitle").textContent = "Сумма не выставлена";
      $("blockedText").textContent =
        "Попросите менеджера снова отправить цену и реквизиты или откройте заявку позже.";
    } else if (!req) {
      $("blockedTitle").textContent = "Нет реквизитов";
      $("blockedText").textContent =
        "Менеджер должен указать реквизиты вместе с ценой. Напишите в диалог с менеджером.";
    } else {
      $("blockedTitle").textContent = "Сейчас оплатить нельзя";
      $("blockedText").textContent = "Обновите экран позже или откройте заявку в боте.";
    }
    return;
  }

  show($("panelPay"));
  if (data.payment_rejected && data.reject_note) {
    $("bannerReject").textContent = data.reject_note;
    show($("bannerReject"));
  }
  updateSubmitState();
}

async function apiGet(path) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 20000);
  let res;
  try {
    res = await fetch(apiUrl(path), {
      headers: authHeaders(),
      signal: ctrl.signal,
    });
  } catch (e) {
    if (e.name === "AbortError") {
      throw new Error("Таймаут загрузки — проверьте туннель и перезапуск бота.");
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(parseApiError(body, res.statusText || "Ошибка загрузки"));
  return body;
}

async function apiPostFiles(path, files) {
  const fd = new FormData();
  if (view?.payment_stages?.length) {
    fd.append("payment_stage", String(view.current_stage));
  }
  for (const file of files) {
    fd.append("files", file, file.name);
  }
  const headers = authHeaders();
  delete headers.Accept;
  const res = await fetch(apiUrl(path), { method: "POST", headers, body: fd });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(parseApiError(body, res.statusText || "Не удалось отправить"));
  return body;
}

async function loadPayment() {
  if (!appId) {
    showError("Не указана заявка.\nОткройте экран кнопкой «💳 Оплатить» в боте.");
    return;
  }
  try {
    const data = await apiGet(
      `/api/customer/applications/${encodeURIComponent(appId)}/payment`
    );
    hide($("loader"));
    show($("app"));
    renderView(data);
    trackProduct("payment_details_opened", { surface: "customer_payment" });
  } catch (e) {
    showError(String(e.message || e));
  }
}

function closeApp() {
  tg?.close?.();
}

$("btnCopyReq")?.addEventListener("click", async () => {
  const text = $("requisites").textContent || "";
  const hint = $("transferHint").textContent || "";
  const blob = `${text}\n\nКомментарий к переводу: ${hint}`;
  try {
    await navigator.clipboard.writeText(blob);
    if (tg?.showPopup) tg.showPopup({ message: "Реквизиты скопированы" });
    else tg?.showAlert?.("Скопировано");
  } catch {
    tg?.showAlert?.("Не удалось скопировать");
  }
});

$("fileInput")?.addEventListener("change", () => {
  const input = $("fileInput");
  const picked = [...(input.files || [])];
  const limit = maxReceiptFiles();
  const maxBytes = (view?.max_file_mb || 20) * 1024 * 1024;
  const merged = [...selectedFiles];
  for (const file of picked) {
    if (merged.length >= limit) break;
    if (file.size > maxBytes) {
      tg?.showAlert?.(`Файл «${file.name}» больше ${view?.max_file_mb || 20} МБ`);
      continue;
    }
    if (!merged.some((f) => f.name === file.name && f.size === file.size)) {
      merged.push(file);
    }
  }
  selectedFiles = merged.slice(0, limit);
  syncFileInput();
  renderFileList();
  updateSubmitState();
});

$("btnSubmit")?.addEventListener("click", async () => {
  if (!selectedFiles.length || !appId || uploadBusy) return;
  const btn = $("btnSubmit");
  const prev = btn.textContent;
  const n = selectedFiles.length;
  setUploadBusy(true, { count: n });
  btn.textContent = "Отправка…";
  trackProduct("file_upload_started", { file_size_bucket: n > 1 ? "multi" : "single" });
  try {
    const data = await apiPostFiles(
      `/api/customer/applications/${encodeURIComponent(appId)}/report-paid`,
      selectedFiles
    );
    trackProduct("receipt_uploaded", { result: "success", file_size_bucket: n > 1 ? "multi" : "single" });
    selectedFiles = [];
    $("fileInput").value = "";
    renderFileList();
    renderView(data);
    tg?.HapticFeedback?.notificationOccurred?.("success");
  } catch (e) {
    trackProduct("action_failed", { error_code: "receipt_upload_failed" });
    tg?.showAlert?.(String(e.message || e));
  } finally {
    setUploadBusy(false);
    btn.textContent = prev;
    updateSubmitState();
  }
});

$("btnAcceptQuote")?.addEventListener("click", async () => {
  if (!appId) return;
  const btn = $("btnAcceptQuote");
  btn.disabled = true;
  btn.textContent = "Принимаем…";
  try {
    const res = await fetch(
      apiUrl(`/api/customer/applications/${encodeURIComponent(appId)}/quote/accept`),
      { method: "POST", headers: { ...authHeaders(), "Content-Type": "application/json" }, body: "{}" },
    );
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(parseApiError(body, res.statusText || "Не удалось принять цену"));
    tg?.HapticFeedback?.notificationOccurred?.("success");
    if (body.application) renderView(body.application);
    else await loadPayment();
  } catch (e) {
    btn.disabled = false;
    tg?.showAlert?.(String(e.message || e));
  } finally {
    btn.textContent = "Принять цену";
  }
});

$("btnCloseTop")?.addEventListener("click", closeApp);
$("btnErrorClose")?.addEventListener("click", closeApp);

initTelegram();
appId = new URLSearchParams(location.search).get("app");
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => loadPayment());
} else {
  loadPayment();
}
