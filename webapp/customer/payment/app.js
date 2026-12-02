const tg = window.Telegram?.WebApp;

const $ = (id) => document.getElementById(id);

let appId = null;
let selectedFile = null;
let view = null;

function initTelegram() {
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
}

function authHeaders() {
  const headers = { Accept: "application/json" };
  if (tg?.initData) {
    headers.Authorization = `tma ${tg.initData}`;
  }
  const dev = document.querySelector('meta[name="dev-customer-id"]');
  if (dev?.content) {
    headers["X-Dev-Customer-Id"] = dev.content;
  }
  return headers;
}

function showError(msg) {
  $("loader").classList.add("hidden");
  $("app").classList.add("hidden");
  const box = $("error");
  box.textContent = msg;
  box.classList.remove("hidden");
}

function formatRub(n) {
  if (n == null) return "—";
  return `${Number(n).toLocaleString("ru-RU")} ₽`;
}

function updateSubmitState() {
  const btn = $("btnSubmit");
  const can = view?.can_submit && selectedFile && !view?.payment_pending;
  btn.disabled = !can;
}

function renderView(data) {
  view = data;
  $("appTitle").textContent = data.topic || "Заявка";
  $("appMeta").textContent = `#${data.id_short}${data.work_type ? ` · ${data.work_type}` : ""}`;
  $("priceRub").textContent = formatRub(data.price_rub);
  $("partsHint").textContent =
    data.parts_count > 1
      ? `Оплата за весь заказ (${data.parts_count} частей)`
      : "";
  $("requisites").textContent = data.payment_requisites || "Реквизиты не указаны.";
  $("transferHint").textContent = data.transfer_comment_hint || `#${data.id_short}`;
  $("maxMb").textContent = String(data.max_file_mb || 20);

  $("bannerReject").classList.add("hidden");
  $("bannerPending").classList.add("hidden");
  $("bannerBlocked").classList.add("hidden");

  if (data.payment_pending) {
    $("bannerPending").classList.remove("hidden");
    $("receiptSection").classList.add("hidden");
    $("btnSubmit").classList.add("hidden");
  } else if (!data.can_pay) {
    $("bannerBlocked").classList.remove("hidden");
    $("bannerBlocked").textContent =
      data.status !== "awaiting_payment"
        ? "Для этой заявки оплата сейчас не требуется."
        : "Дождитесь, пока менеджер укажет сумму и реквизиты.";
    $("receiptSection").classList.add("hidden");
    $("btnSubmit").classList.add("hidden");
  } else {
    $("receiptSection").classList.remove("hidden");
    $("btnSubmit").classList.remove("hidden");
    if (data.payment_rejected && data.reject_note) {
      $("bannerReject").textContent = data.reject_note;
      $("bannerReject").classList.remove("hidden");
    }
  }

  updateSubmitState();
}

async function apiGet(path) {
  const res = await fetch(path, { headers: authHeaders() });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body.detail || res.statusText || "Ошибка загрузки");
  }
  return body;
}

async function apiPostFile(path, file) {
  const fd = new FormData();
  fd.append("file", file, file.name);
  const headers = authHeaders();
  delete headers.Accept;
  const res = await fetch(path, { method: "POST", headers, body: fd });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body.detail || res.statusText || "Не удалось отправить");
  }
  return body;
}

async function loadPayment() {
  if (!appId) {
    showError("Не указана заявка. Откройте экран из бота кнопкой «Оплатить».");
    return;
  }
  try {
    const data = await apiGet(
      `/api/customer/applications/${encodeURIComponent(appId)}/payment`
    );
    $("loader").classList.add("hidden");
    $("app").classList.remove("hidden");
    renderView(data);
  } catch (e) {
    showError(String(e.message || e));
  }
}

$("btnCopyReq")?.addEventListener("click", async () => {
  const text = $("requisites").textContent || "";
  const hint = $("transferHint").textContent || "";
  const blob = `${text}\n\nКомментарий к переводу: ${hint}`;
  try {
    await navigator.clipboard.writeText(blob);
    tg?.showAlert?.("Скопировано");
  } catch {
    tg?.showAlert?.("Не удалось скопировать");
  }
});

$("btnPickFile")?.addEventListener("click", () => $("fileInput").click());

$("fileInput")?.addEventListener("change", () => {
  const input = $("fileInput");
  const file = input.files?.[0];
  selectedFile = file || null;
  const prev = $("filePreview");
  if (!file) {
    prev.classList.add("hidden");
    updateSubmitState();
    return;
  }
  const maxBytes = (view?.max_file_mb || 20) * 1024 * 1024;
  if (file.size > maxBytes) {
    selectedFile = null;
    input.value = "";
    tg?.showAlert?.(`Файл больше ${view?.max_file_mb || 20} МБ`);
    prev.classList.add("hidden");
    updateSubmitState();
    return;
  }
  $("fileName").textContent = file.name;
  prev.classList.remove("hidden");
  updateSubmitState();
});

$("btnClearFile")?.addEventListener("click", () => {
  selectedFile = null;
  $("fileInput").value = "";
  $("filePreview").classList.add("hidden");
  updateSubmitState();
});

$("btnSubmit")?.addEventListener("click", async () => {
  if (!selectedFile || !appId) return;
  const btn = $("btnSubmit");
  btn.disabled = true;
  btn.textContent = "Отправка…";
  try {
    const data = await apiPostFile(
      `/api/customer/applications/${encodeURIComponent(appId)}/report-paid`,
      selectedFile
    );
    selectedFile = null;
    $("fileInput").value = "";
    $("filePreview").classList.add("hidden");
    renderView(data);
    tg?.HapticFeedback?.notificationOccurred?.("success");
    tg?.showAlert?.("Чек отправлен. Менеджер проверит оплату.");
  } catch (e) {
    tg?.showAlert?.(String(e.message || e));
    updateSubmitState();
  } finally {
    btn.textContent = "Я оплатил — отправить на проверку";
  }
});

$("btnClose")?.addEventListener("click", () => {
  tg?.close?.();
});

initTelegram();
appId = new URLSearchParams(location.search).get("app");
loadPayment();