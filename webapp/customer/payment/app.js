const tg = window.Telegram?.WebApp;

const $ = (id) => document.getElementById(id);

let appId = null;
let selectedFile = null;
let view = null;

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

function updateSubmitState() {
  const btn = $("btnSubmit");
  if (!btn) return;
  const can = view?.can_submit && selectedFile && !view?.payment_pending;
  btn.disabled = !can;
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
  setVisible(
    $("partsHint"),
    data.parts_count > 1
  );
  if (data.parts_count > 1) {
    $("partsHint").textContent = `Оплата за весь заказ (${data.parts_count} частей)`;
  }

  const req = (data.payment_requisites || "").trim();
  $("requisites").textContent = req || "Менеджер ещё не указал реквизиты в системе.";
  $("transferHint").textContent = data.transfer_comment_hint || `#${data.id_short}`;
  $("maxMb").textContent = String(data.max_file_mb || 20);

  hide($("panelPending"));
  hide($("panelBlocked"));
  hide($("panelPay"));
  hide($("bannerReject"));

  if (data.payment_pending) {
    show($("panelPending"));
    const rc = data.receipt?.name;
    $("pendingReceipt").textContent = rc ? `Чек: ${rc}` : "";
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

async function apiPostFile(path, file) {
  const fd = new FormData();
  fd.append("file", file, file.name);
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
    tg?.showPopup?.({ message: "Реквизиты скопированы" }) ||
      tg?.showAlert?.("Скопировано");
  } catch {
    tg?.showAlert?.("Не удалось скопировать");
  }
});

$("fileInput")?.addEventListener("change", () => {
  const input = $("fileInput");
  const file = input.files?.[0];
  selectedFile = file || null;
  if (!file) {
    hide($("filePreview"));
    $("fileDropTitle").textContent = "Нажмите, чтобы выбрать";
    updateSubmitState();
    return;
  }
  const maxBytes = (view?.max_file_mb || 20) * 1024 * 1024;
  if (file.size > maxBytes) {
    selectedFile = null;
    input.value = "";
    tg?.showAlert?.(`Файл больше ${view?.max_file_mb || 20} МБ`);
    hide($("filePreview"));
    updateSubmitState();
    return;
  }
  $("fileName").textContent = file.name;
  $("fileDropTitle").textContent = "Файл выбран — нажмите, чтобы заменить";
  show($("filePreview"));
  updateSubmitState();
});

$("btnClearFile")?.addEventListener("click", (e) => {
  e.preventDefault();
  e.stopPropagation();
  selectedFile = null;
  $("fileInput").value = "";
  hide($("filePreview"));
  $("fileDropTitle").textContent = "Нажмите, чтобы выбрать";
  updateSubmitState();
});

$("btnSubmit")?.addEventListener("click", async () => {
  if (!selectedFile || !appId) return;
  const btn = $("btnSubmit");
  btn.disabled = true;
  const prev = btn.textContent;
  btn.textContent = "Отправка…";
  try {
    const data = await apiPostFile(
      `/api/customer/applications/${encodeURIComponent(appId)}/report-paid`,
      selectedFile
    );
    selectedFile = null;
    $("fileInput").value = "";
    hide($("filePreview"));
    $("fileDropTitle").textContent = "Нажмите, чтобы выбрать";
    renderView(data);
    tg?.HapticFeedback?.notificationOccurred?.("success");
    tg?.showPopup?.({ message: "Чек отправлен на проверку" }) ||
      tg?.showAlert?.("Чек отправлен. Менеджер проверит оплату.");
  } catch (e) {
    tg?.showAlert?.(String(e.message || e));
    updateSubmitState();
  } finally {
    btn.textContent = prev;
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