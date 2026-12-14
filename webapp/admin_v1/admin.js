(() => {
  "use strict";
  const shiftsEnabled = document.querySelector('meta[name="manager-shifts-enabled"]')?.content === "1";
  const api = () => window.AdminAPI;
  const $ = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const root = $("adRoot");
  const dlg = $("adDialog");
  const toastEl = $("adToast");
  const mainNav = [
    ["overview", "Обзор", "overview"],
    ["team", "Команда", "users"],
    ["apps", "Заявки", "inbox"],
    ["orders", "Заказы", "orders"],
    ["finance", "Финансы", "wallet"],
    ["chat", "Переписка", "chat"],
  ];
  const extrasNav = [
    ["attention", "Центр внимания", "activity"],
    ["handoffs", "Передачи заявок", "transfer"],
    ["executors", "Исполнители", "usercheck"],
    ["notices", "Уведомления", "bell"],
    ["disputes", "Жалобы и споры", "flag"],
    ...(shiftsEnabled ? [["shifts", "Смены", "calendar"]] : []),
    ["analytics", "Операционная аналитика", "chart"],
    ["audit", "Журнал действий", "audit"],
    ["macros", "Общие макросы", "file"],
    ["announcements", "Объявления", "announce"],
    ["settings", "Рабочие настройки", "settings"],
    ["health", "Состояние системы", "server"],
  ];
  const ownerNav = [
    ["access", "Сотрудники и доступ", "usercheck"],
    ["ownerChat", "Сообщения владельца", "chat"],
  ];
  const nav = [...mainNav, ...extrasNav, ...ownerNav];
  const mobileNav = [mainNav[0], mainNav[1], mainNav[3], mainNav[4], ["more", "Ещё", "more"]];
  const icons = {
    overview: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    users: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2"/>',
    inbox: '<path d="M4 5h16l2 10v5H2v-5z"/><path d="M2 15h6l2 2h4l2-2h6"/>',
    orders:
      '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    wallet:
      '<path d="M4 7V5a2 2 0 0 1 2-2h11v4"/><rect x="4" y="7" width="16" height="13" rx="2"/><path d="M16 12h4v4h-4a2 2 0 0 1 0-4z"/>',
    flag: '<path d="M5 22V3"/><path d="M5 4c5-4 9 4 14 0v10c-5 4-9-4-14 0"/>',
    activity: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    chat: '<path d="M4 4h16v13H9l-5 4z"/><path d="M8 9h8M8 13h5"/>',
    bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18"/><path d="M10 21h4"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    transfer: '<path d="M3 7h17m-4-4 4 4-4 4"/><path d="M21 17H4m4-4-4 4 4 4"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    check: '<path d="m5 12 5 5L19 7"/>',
    file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
    chart:
      '<path d="M4 19V5m0 14h16"/><path d="m8 17 3-6 3 4 4-8"/>',
    history:
      '<path d="M3 3v5h5"/><path d="M3.1 13a9 9 0 1 0 3-7.4L3 8"/><path d="M12 7v5l4 2"/>',
    calendar:
      '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4M16 3v4M3 10h18"/>',
    audit:
      '<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    server:
      '<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01"/>',
    usercheck:
      '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 11-3"/><path d="m16 17 2 2 4-4"/>',
    crown:
      '<path d="m3 7 4 4 5-7 5 7 4-4-2 12H5z"/><path d="M5 22h14"/>',
    announce:
      '<path d="m3 11 18-7v16l-18-7z"/><path d="M7 14v5h4l2-4"/>',
    settings:
      '<circle cx="12" cy="12" r="3"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    more:
      '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    list: '<path d="M8 5h13M8 12h13M8 19h13M3 5h1M3 12h1M3 19h1"/>',
  };
  const ico = (k) =>
    `<svg class="ad-icon" viewBox="0 0 24 24" aria-hidden="true">${icons[k] || icons.file}</svg>`;
  const btn = (act, title, icon = "", value = "", cls = "secondary") => {
    const iconOnly = cls.split(/\s+/).includes("ad-iconbtn");
    const label = iconOnly ? ` aria-label="${esc(title)}" title="${esc(title)}"` : "";
    return `<button type="button" class="ad-btn ${cls}" data-ad="${act}" data-av="${esc(value)}"${label}>${icon ? ico(icon) : ""}<span class="${iconOnly ? "ad-btn-label" : ""}">${esc(title)}</span></button>`;
  };
  const empty = (t, s = "") =>
    `<div class="ad-empty">${ico("inbox")}<b>${esc(t)}</b>${s ? `<small>${esc(s)}</small>` : ""}</div>`;

  let boot = null;
  let page = "overview";
  let query = "";
  let appTab = "free";
  let selected = new Set();
  let bulkMode = false;
  let orderView = "board";
  let orderManager = "all";
  let orderStatus = "all";
  let detailTab = "overview";
  let detailCache = null;
  let statusLabels = {};
  let bulkMulti = false;
  const bulkMap = new Map();
  let teamTab = "managers";
  let appOwner = "all";
  let orderArchive = false;
  let attentionFilter = "all";
  let financeFilter = "all";
  let financeOwner = "all";
  let issueFilter = "all";
  const dialogBack = [];
  let adBulk = null;
  let notices = [];
  let noticeFilter = "all";
  let settingsVersion = 0;
  let paramRegistry = null;
  let handoffRows = [];
  let mgrProfileCache = null;
  let mgrProfileTab = "overview";
  let shiftDays = 7;
  let shiftRows = [];
  let shiftWeek = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

  const currency = (n) =>
    n == null || n === ""
      ? "—"
      : Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 0 }) + " ₽";

  function filtersOwner(selectId, value) {
    const opts = [
      ["all", "Все менеджеры"],
      ...(boot?.managers || []).map((m) => [m.id, m.name]),
      ["orphan", "Требуют распределения"],
    ];
    return `<select id="${esc(selectId)}" aria-label="Ответственный">${opts
      .map(
        ([k, n]) =>
          `<option value="${esc(k)}" ${value === k ? "selected" : ""}>${esc(n)}</option>`,
      )
      .join("")}</select>`;
  }

  function signalTags(r) {
    return (r.signals || [])
      .map((s) => `<span class="ad-tag ad-signal-${esc(s.code)}">${esc(s.label)}</span>`)
      .join("");
  }

  function toast(text) {
    clearTimeout(toast._t);
    toastEl.innerHTML = ico("check") + `<span>${esc(text)}</span>`;
    toastEl.hidden = false;
    toast._t = setTimeout(() => (toastEl.hidden = true), 3000);
  }

  function openDlg(title, sub, body, foot = "", push = false) {
    if (push && dlg.open) dialogBack.push(dlg.innerHTML);
    const backBtn = dialogBack.length
      ? btn("dlgBack", "Назад", "history", "", "secondary")
      : "";
    dlg.innerHTML = `<header class="ad-dhead"><div><h2 id="adTitle">${esc(title)}</h2>${sub ? `<small>${esc(sub)}</small>` : ""}</div><div class="ad-row">${backBtn}<button type="button" class="ad-btn secondary ad-iconbtn" data-ad="closeDlg" aria-label="Закрыть" title="Закрыть">${ico("close")}</button></div></header><div class="ad-dbody">${body}</div><footer class="ad-dfoot">${foot}</footer>`;
    if (!dlg.open) dlg.showModal();
  }

  function closeDlg(force = false) {
    if (!force && dialogBack.length) {
      dlg.innerHTML = dialogBack.pop();
      return;
    }
    dialogBack.length = 0;
    if (dlg.open) dlg.close();
  }

  function mname(id) {
    return boot?.managers?.find((m) => m.id === String(id))?.name || `Менеджер ${id}`;
  }

  function navBtn([id, title, icon]) {
    return `<button type="button" data-ad="page" data-av="${id}" class="${page === id ? "ad-active" : ""}">${ico(icon)}<span>${esc(title)}</span></button>`;
  }

  async function loadRows(params) {
    const q = new URLSearchParams(params);
    return api().request("/requests?" + q.toString());
  }

  function kpi(label, value, sub = "", act = "", av = "", cls = "") {
    const attrs = act ? ` data-ad="${esc(act)}" data-av="${esc(av)}"` : "";
    return `<button class="ad-kpi ${esc(cls)}" type="button"${attrs}><span>${esc(label)}</span><strong>${esc(value)}</strong><span>${esc(sub)}</span></button>`;
  }

  function fileBtns(fileId) {
    return `${btn("filePreview", "Просмотр", "file", fileId)}${btn("fileDownload", "Скачать", "file", fileId)}`;
  }

  function fileNameHint(fileId) {
    const btnEl = document.querySelector(
      `[data-ad=filePreview][data-av="${CSS.escape(fileId)}"]`,
    );
    return btnEl?.closest(".ad-item")?.querySelector("b")?.textContent || fileId;
  }

  async function previewFile(fileId) {
    if (window.AdminPreview) {
      try {
        await window.AdminPreview.open(api(), fileId, fileNameHint(fileId));
        return;
      } catch (err) {
        toast(err.message || "Не удалось открыть просмотр");
        return;
      }
    }
    toast("Модуль просмотра не загружен");
  }

  async function downloadFile(fileId, nameHint = "file") {
    const blob = await api().request("/files/" + encodeURIComponent(fileId) + "/download", {
      blob: true,
    });
    window.FileDownload.saveBlob(blob, nameHint);
  }

  function rowItem(r) {
    const mgr = r.orphan
      ? "Требуется распределение"
      : r.managerId
        ? mname(r.managerId)
        : "Не назначен";
    const lateCls = r.late ? "ad-danger" : "";
    return `<article class="ad-card">
      <div class="ad-row"><small>${esc(r.displayId || r.id)} · ${esc(r.statusLabel || r.status)}</small>${bulkMode ? `<input type="checkbox" data-pick="${esc(r.id)}" ${selected.has(r.id) ? "checked" : ""}>` : `<button type="button" class="ad-btn secondary ad-iconbtn" data-ad="rowMenu" data-av="${esc(r.id)}" aria-label="Действия">${ico("more")}</button>`}</div>
      <button class="ad-open" type="button" data-ad="detail" data-av="${esc(r.id)}"><b>${esc(r.title)}</b><small>${esc(r.person)} · ${esc(mgr)}</small></button>
      <div class="ad-row ad-wrap-row">${signalTags(r)}${r.free ? `<span class="ad-tag">Свободная</span>` : ""}<b>${r.amount ? currency(r.amount) : "—"}</b></div>
      ${r.due ? `<small class="${lateCls}">${esc(r.due)}${r.late ? " · просрочено" : ""}</small>` : ""}
      ${r.kind === "order" && r.managerId ? `<div class="ad-actions">${btn("orderChat", "Заказчик", "chat", r.id + "|customer")}${r.executor ? btn("orderChat", "Исполнитель", "chat", r.id + "|executor") : ""}</div>` : ""}
      ${r.free ? btn("assign", "Назначить менеджера", "", r.id, "primary") : btn("detail", "Открыть", "", r.id)}
    </article>`;
  }

  function selectionBar(count) {
    return `<div class="ad-toolbar">${btn("bulkMode", bulkMode ? "Отмена" : "Выбрать", "list")}${
      bulkMode
        ? `<label class="ad-check"><input type="checkbox" id="adSelectAll">Все в списке</label><small>Выбрано: ${selected.size}</small>${btn("bulkSel", "Передать выбранные", "transfer", "", "primary")}`
        : ""
    }</div>`;
  }

  async function pageOverview() {
    const all = await loadRows({ limit: "120" });
    const rows = all.rows || [];
    const attention = rows
      .filter((r) => (r.signals || []).length)
      .filter(
        (r) =>
          attentionFilter === "all" ||
          (r.signals || []).some((s) => s.code === attentionFilter),
      )
      .slice(0, 12);
    const issues = await api().request("/issues");
    const openIssues = (issues.issues || []).filter(
      (i) => !["Решено", "Закрыто"].includes(i.state),
    );
    const attnOpts = [
      ["all", "Все сигналы"],
      ["free", "Свободные"],
      ["orphan", "Без менеджера"],
      ["late", "Просроченные"],
      ["fin", "Сверка"],
    ];
    const c = boot.counts || {};
    return `<div class="ad-kpis">${kpi("Свободные заявки", c.free ?? 0, "Назначить менеджера", "signal", "free")}${kpi("Активные заказы", c.activeOrders ?? 0, "Все менеджеры", "page", "orders")}${kpi("Просроченные объекты", c.late ?? 0, "По срокам", "signal", "late", c.late ? "ad-danger" : "")}${kpi("Финансовая сверка", c.reconcile ?? 0, "Расхождение", "signal", "fin", c.reconcile ? "ad-warn" : "")}</div>
    ${(c.orphan ?? 0) > 0 ? `<div class="ad-offline"><span>${c.orphan} объектов без действующего менеджера</span>${btn("bulk", "Перераспределить", "transfer", "orphan", "primary")}</div>` : ""}
    <div class="ad-columns"><section class="ad-panel"><div class="ad-panel-head"><h2>Требуют внимания</h2><select id="adAttention" aria-label="Фильтр внимания">${attnOpts.map(([k, n]) => `<option value="${esc(k)}" ${attentionFilter === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div><div class="ad-list">${attention.map((r) => `<div class="ad-item">${ico("file")}<div class="ad-item-main"><button class="ad-open" data-ad="detail" data-av="${esc(r.id)}"><b>${esc(r.title)}</b><small>${esc(r.id)} · ${signalTags(r)}</small></button></div>${r.free ? btn("assign", "Назначить", "", r.id) : btn("detail", "Открыть", "", r.id)}</div>`).join("") || empty("Нет объектов по фильтру")}</div></section>
    <section class="ad-panel"><div class="ad-panel-head"><h2>Жалобы и споры</h2>${btn("page", "Открыть", "", "disputes")}</div><div class="ad-list">${openIssues.slice(0, 6).map((i) => `<div class="ad-item">${ico("flag")}<div class="ad-item-main"><button class="ad-open" data-ad="issue" data-av="${esc(i.id)}"><b>${esc(i.title)}</b><small>${esc(i.state)}</small></button></div></div>`).join("") || empty("Нет открытых обращений")}</div></section></div>
    <section class="ad-panel" style="margin-top:14px"><div class="ad-panel-head"><h2>Команда</h2>${btn("page", "Открыть", "", "team")}</div><div class="ad-list">${boot.managers.map((m) => `<div class="ad-item"><span class="ad-avatar">${esc(m.name.slice(-1))}</span><div class="ad-item-main"><b>${esc(m.name)}</b><small>${m.apps} заявок · ${m.orders} заказов</small></div>${btn("mgrProfile", "Профиль", "", m.id)}${btn("chat", "Написать", "chat", m.id)}</div>`).join("")}</div></section>`;
  }

  async function pageAttention() {
    const all = await loadRows({ limit: "200" });
    const rows = (all.rows || []).filter((r) => (r.signals || []).length);
    const list = rows.filter(
      (r) => attentionFilter === "all" || (r.signals || []).some((s) => s.code === attentionFilter),
    );
    const attnOpts = [
      ["all", "Все сигналы"],
      ["free", "Свободные"],
      ["orphan", "Без менеджера"],
      ["late", "Просроченные"],
      ["fin", "Сверка"],
    ];
    const grouped = new Map();
    for (const row of list) {
      const key = row.id;
      if (!grouped.has(key)) grouped.set(key, { row, codes: new Set() });
      (row.signals || []).forEach((s) => grouped.get(key).codes.add(s.code));
    }
    return `<div class="ad-rule">Один объект группирует все открытые сигналы. Прочитанный сигнал не считается устранённым и исчезает только по бизнес-условию.</div><div class="ad-toolbar"><select id="adAttention" aria-label="Фильтр внимания">${attnOpts.map(([k, n]) => `<option value="${esc(k)}" ${attentionFilter === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select><b>${grouped.size} объектов</b></div><div class="ad-grid">${[...grouped.values()].map(({ row, codes }) => `<article class="ad-card"><div class="ad-row"><small>${esc(row.displayId || row.id)} · ${esc(row.statusLabel || row.status)}</small><span class="ad-row">${[...codes].map((code) => (row.signals || []).filter((s) => s.code === code).map((s) => `<span class="ad-tag ad-signal-${esc(s.code)}">${esc(s.label)}</span>`).join("")).join("")}</span></div><button class="ad-open" type="button" data-ad="detail" data-av="${esc(row.id)}"><b>${esc(row.title)}</b><small>${esc(row.person)} · ${esc(row.managerId ? mname(row.managerId) : "Требуется распределение")}</small></button><div class="ad-actions">${row.free || row.orphan ? btn("assign", "Назначить", "", row.id, "primary") : btn("detail", "Открыть", "", row.id)}</div></article>`).join("") || empty("Нет сигналов по фильтру")}</div>`;
  }

  function pageTeam() {

    return `<div class="ad-toolbar">${btn("bulk", "Перераспределить", "transfer", "all", "primary")}${btn("announce", "Объявление", "chat")}${btn("execInvite", "Приглашение исполнителю", "file")}</div><div class="ad-grid">${boot.managers.map((m) => `<article class="ad-card"><div class="ad-row"><span class="ad-avatar">${esc(m.name.slice(-1))}</span><div class="ad-item-main"><b>${esc(m.name)}</b><small>Менеджер</small></div></div><div class="ad-mini-grid">${[["Заявки", m.apps], ["Заказы", m.orders]].map(([k, v]) => `<div><b>${v}</b><small>${k}</small></div>`).join("")}</div><div class="ad-actions">${btn("mgrProfile", "Профиль", "", m.id)}${btn("chat", "Сообщение", "chat", m.id)}${btn("bulk", "Передать работу", "transfer", m.id)}</div></article>`).join("")}</div><h3 style="margin-top:20px">Исполнители</h3><div class="ad-grid">${boot.executors.map((e) => `<article class="ad-card"><b>${esc(e.name)}</b><small>${e.state === "ready" ? "Принимает офферы" : "Не принимает"} · активных ${e.activeWorks}${e.special ? " · " + esc(e.special) : ""}</small><div class="ad-actions">${btn("execEdit", "Настройки", "", e.id)}</div></article>`).join("") || empty("Нет исполнителей")}</div>`;
  }

  async function pageApps() {
    const data = await loadRows({
      kind: "app",
      ...(appTab === "free" ? { free: "true" } : { assigned: "true" }),
      manager_id: appTab === "work" ? appOwner : "all",
      search: query,
      limit: "40",
    });
    return `<div class="ad-tabs">${btn("appTab", "Свободные", "", "free", appTab === "free" ? "ad-active" : "")}${btn("appTab", "В работе", "", "work", appTab === "work" ? "ad-active" : "")}</div>
    <div class="ad-toolbar"><input id="adQuery" placeholder="Номер, название, категория" value="${esc(query)}">${appTab === "work" ? filtersOwner("adAppOwner", appOwner) : ""}</div>
    ${selectionBar(data.rows.length)}<div class="ad-grid" id="adResults">${data.rows.map(rowItem).join("") || empty("Нет заявок по фильтру")}</div>`;
  }

  function orderFiltersHtml() {
    return `<div class="ad-toolbar"><input id="adQuery" placeholder="Номер, название, исполнитель" value="${esc(query)}">${filtersOwner("adOrderOwner", orderManager)}<select id="adOrderStatus" aria-label="Статус"><option value="all">Все статусы</option><option value="late" ${orderStatus === "late" ? "selected" : ""}>Просроченные</option>${Object.entries(statusLabels)
      .map(
        ([k, v]) =>
          `<option value="${esc(k)}" ${orderStatus === k ? "selected" : ""}>${esc(v)}</option>`,
      )
      .join("")}</select>${btn("archive", orderArchive ? "Активные" : "Архив", "history")}</div><div class="ad-row ad-wrap-row"><div class="ad-tabs">${btn("orderView", "Воронка", "", "board", orderView === "board" ? "ad-active" : "")}${btn("orderView", "Таблица", "", "table", orderView === "table" ? "ad-active" : "")}${btn("orderView", "Список", "", "list", orderView === "list" ? "ad-active" : "")}</div><small>${esc(String(dataTotal))} заказов</small></div>`;
  }

  let dataTotal = 0;

  async function pageOrders() {
    const params = {
      kind: "order",
      search: query,
      limit: orderView === "board" ? "200" : "40",
      view: orderView === "board" ? "board" : "list",
      manager_id: orderManager,
      status: orderStatus,
      include_closed: orderArchive ? "true" : "false",
    };
    const data = await loadRows(params);
    dataTotal = data.total;
    const head = orderFiltersHtml();
  const tailStart = selectionBar(data.rows.length);
    if (orderView === "board" && data.lanes) {
      return `${head}${tailStart}<div class="ad-board" id="adResults">${data.lanes
        .map(
          (lane) =>
            `<section class="ad-lane"><h3>${esc(lane.label)} · ${lane.rows.length}</h3>${lane.rows.map((r) => rowCardCompact(r)).join("")}</section>`,
        )
        .join("")}</div>`;
    }
    if (orderView === "list") {
      return `${head}${tailStart}<div class="ad-grid" id="adResults">${data.rows.map(rowItem).join("") || empty("Нет заказов")}</div>`;
    }
    return `${head}${tailStart}<div class="ad-table-wrap" id="adResults"><table class="ad-table"><thead><tr>${bulkMode ? "<th></th>" : ""}<th>Заказ</th><th>Менеджер</th><th>Статус</th><th>Срок</th><th>Стоимость</th><th></th></tr></thead><tbody>${data.rows
      .map(
        (r) =>
          `<tr>${bulkMode ? `<td><input type="checkbox" data-pick="${esc(r.id)}" ${selected.has(r.id) ? "checked" : ""}></td>` : ""}<td data-label="Заказ"><b>${esc(r.displayId || r.id)}</b><small>${esc(r.title)}</small></td><td data-label="Менеджер">${esc(r.managerId ? mname(r.managerId) : "—")}</td><td data-label="Статус">${esc(r.statusLabel)}</td><td data-label="Срок" class="${r.late ? "ad-danger" : ""}">${esc(r.due || "—")}</td><td data-label="Стоимость">${r.amount ? currency(r.amount) : "—"}</td><td>${btn("detail", "Открыть", "", r.id)}</td></tr>`,
      )
      .join("")}</tbody></table></div>`;
  }

  function rowCardCompact(r) {
    const manager = r.managerId ? mname(r.managerId) : "Не назначен";
    return `<article class="ad-card"><button class="ad-open" type="button" data-ad="detail" data-av="${esc(r.id)}"><small>${esc(r.displayId || r.id)}</small><b>${esc(r.title)}</b><small>${esc(manager)}</small></button>${btn("detail", "Открыть", "", r.id)}</article>`;
  }

  async function pageAnalytics() {
    const data = await api().request("/analytics");
    return `<div class="ad-rule">Операционный срез текущего состояния. Историческая конверсия и среднее время ответа требуют полного журнала событий.</div><div class="ad-kpis">${kpi("Передач в системе", data.transferCount, "")}${kpi("Открытых обращений", data.openIssues, "")}</div>${boot.managers
      .map((m) => {
        const s = data.managers.find((x) => x.id === m.id) || m;
        const objPct = Math.round(((s.apps + s.orders) / data.maxObjects) * 100);
        const taskPct = Math.round(((s.verify + s.review + s.payout) / data.maxTasks) * 100);
        return `<section class="ad-panel" style="margin-bottom:12px"><div class="ad-panel-body"><div class="ad-row"><b>${esc(m.name)}</b><small>${s.apps + s.orders} объектов · проверка ${s.verify} · ревью ${s.review} · финансы ${s.payout}</small></div><div class="ad-progress" style="margin:8px 0"><i style="width:${objPct}%"></i></div><div class="ad-progress"><i style="width:${taskPct}%;background:var(--signal-warn,#a66520)"></i></div>${btn("page", "Заказы менеджера", "", "orders")}</div></section>`;
      })
      .join("")}`;
  }

  async function pageMacros() {
    const data = await api().request("/macros");
    return `<div class="ad-toolbar">${btn("macroNew", "Создать макрос", "file", "", "primary")}</div><div class="ad-rule">Общие шаблоны доступны менеджерам в чатах заказчика и исполнителя (префикс «Общий ·»). Не отправляются автоматически.</div><div class="ad-list ad-panel">${data.macros
      .map(
        (m) =>
          `<div class="ad-item"><div class="ad-item-main"><b>${esc(m.title)}</b><small>${m.role === "customer" ? "Заказчик" : "Исполнитель"}</small><p class="ad-text">${esc(m.body)}</p></div>${btn("macroEdit", "Изменить", "", m.id)}</div>`,
      )
      .join("") || empty("Нет общих макросов")}</div>`;
  }

  async function pageFinance() {
    const data = await api().request(
      "/finance/operations?" +
        new URLSearchParams({
          manager_id: financeOwner,
          kind: financeFilter === "all" ? "all" : financeFilter,
          search: query,
        }).toString(),
    );
    const ops = data.operations || [];
    const all = await api().request(
      "/finance/operations?" + new URLSearchParams({ manager_id: financeOwner }).toString(),
    );
    const fs = all.operations || [];
    const sum = (pred) =>
      fs.filter(pred).reduce((s, x) => s + (Number(x.amount) || 0), 0);
    return `<div class="ad-kpis">${kpi("Поступления с подтверждением", currency(sum((x) => x.kind === "in" && x.state === "Подтверждена")), "Подтверждённые этапы", "finFilter", "in")}${kpi("Подтверждённые выплаты", currency(sum((x) => x.kind === "out" && x.state === "Подтверждена")), "Факт выплат", "finFilter", "out")}${kpi("Ожидают выплат", currency(sum((x) => x.kind === "out" && x.state !== "Подтверждена")), "Обязательства", "finFilter", "out")}${kpi("Требуют сверки", fs.filter((x) => x.kind === "check").length, "Не повторять перевод", "finFilter", "check", "ad-warn")}</div>
    <div class="ad-rule">Операции строятся по этапам оплаты и флагу сверки у менеджера — не полный банковский журнал.</div>
    <div class="ad-toolbar" style="margin-top:12px"><input id="adQuery" placeholder="Номер или название" value="${esc(query)}">${filtersOwner("adFinanceOwner", financeOwner)}<select id="adFinanceFilter" aria-label="Тип"><option value="all">Все операции</option><option value="in" ${financeFilter === "in" ? "selected" : ""}>Поступления</option><option value="out" ${financeFilter === "out" ? "selected" : ""}>Выплаты</option><option value="refund" ${financeFilter === "refund" ? "selected" : ""}>Возвраты</option><option value="check" ${financeFilter === "check" ? "selected" : ""}>Сверки</option></select></div>
    <div class="ad-list ad-panel">${ops.map((op) => `<div class="ad-item">${ico("wallet")}<div class="ad-item-main"><b>${esc(op.appId)} · ${esc(op.kindLabel)}</b><small>${esc(op.state)} · ${esc(op.row?.title || "")} · ${esc(op.row?.managerId ? mname(op.row.managerId) : "—")}</small></div><b>${op.amount != null ? currency(op.amount) : "—"}</b>${btn("finDetail", "Детали", "", op.id)}${op.kind === "check" ? btn("reconcile", "Сверка", "flag", op.appId) : ""}${op.row?.managerId ? btn("chat", "Менеджеру", "chat", op.row.managerId) : ""}</div>`).join("") || empty("Нет операций по фильтру")}</div>`;
  }

  async function pageDisputes() {
    const data = await api().request("/issues");
    const list = (data.issues || []).filter((i) =>
      issueFilter === "open"
        ? !["Решено", "Закрыто"].includes(i.state)
        : issueFilter === "closed"
          ? ["Решено", "Закрыто"].includes(i.state)
          : true,
    );
    return `<div class="ad-toolbar">${btn("disputeNew", "Новый спор", "flag", "", "primary")}<select id="adIssueFilter" aria-label="Статус обращений"><option value="open" ${issueFilter === "open" ? "selected" : ""}>Открытые</option><option value="all" ${issueFilter === "all" ? "selected" : ""}>Все</option><option value="closed" ${issueFilter === "closed" ? "selected" : ""}>Закрытые</option></select></div><div class="ad-list ad-panel">${list.map((i) => `<div class="ad-item">${ico("flag")}<div class="ad-item-main"><button class="ad-open" data-ad="issue" data-av="${esc(i.id)}"><b>${esc(i.title)}</b><small>${esc(i.kind === "admin" ? "Админ" : "Менеджер " + i.manager)} · ${esc(i.state)}${i.row ? " · " + esc(i.row) : ""}</small></button></div></div>`).join("") || empty("Нет обращений по фильтру")}</div>`;
  }

  async function pageAnnouncements() {
    const data = await api().request("/announcements");
    return `<div class="ad-toolbar">${btn("announce", "Новое объявление", "announce", "", "primary")}</div><div class="ad-rule">История рассылок менеджерам в рабочую переписку.</div><div class="ad-list ad-panel">${(data.announcements || []).map((a) => `<div class="ad-item">${ico("announce")}<div class="ad-item-main"><b>${esc(a.text)}</b><small>${(a.to || []).length} получателей · ${esc(a.time || "")}</small></div></div>`).join("") || empty("Объявлений пока нет")}</div>`;
  }

  async function pageSettings() {
    const s = await api().request("/settings");
    settingsVersion = Number(s.version || 0);
    paramRegistry = await api().request("/settings/registry");
    const paramInputId = (key) => "param_" + key.replace(/[^a-z0-9]/gi, "_");
    const paramGroups = new Map();
    for (const p of paramRegistry.parameters || []) {
      if (!paramGroups.has(p.group)) paramGroups.set(p.group, []);
      paramGroups.get(p.group).push(p);
    }
    const paramsHtml = [...paramGroups.entries()]
      .map(
        ([group, items]) =>
          `<h4>${esc(group)}</h4>${items
            .map(
              (p) =>
                `<div class="ad-row"><div class="ad-item-main"><b>${esc(p.label)}</b><small>${esc(p.key)} · ${esc(String(p.minimum))}…${esc(String(p.maximum))} · по умолчанию ${esc(String(p.default))}</small></div><input id="${paramInputId(p.key)}" type="number" min="${esc(String(p.minimum))}" max="${esc(String(p.maximum))}" value="${esc(String(p.value))}" style="max-width:140px"></div>`,
            )
            .join("")}`,
      )
      .join("");
    const cats = (s.categories || []).join("\n");
    const reasons = (s.reasons || []).join("\n");
    const tariffs = JSON.stringify(s.tariffs || [], null, 2);
    const audit = (s.audit || []).map((item) => `<div class="ad-item"><div class="ad-item-main"><b>Версия ${esc(String(item.version))} · ${esc(item.reason || "")}</b><small>${esc(item.at || "")} · ${esc(item.actor_id || "")}</small></div></div>`).join("");
    return `<div class="ad-rule">Версия ${esc(String(settingsVersion))}. Категории, причины отказа и тарифы используются менеджерами в карточках. Изменение фиксируется в журнале настроек.</div><form class="ad-form" id="settingsForm"><label>Категории работ (по строке)<textarea id="setCategories" rows="5">${esc(cats)}</textarea></label><label>Причины отказа<textarea id="setReasons" rows="6">${esc(reasons)}</textarea></label><label>Тарифы (JSON)<textarea id="setTariffs" rows="6">${esc(tariffs)}</textarea></label><label>Порог напоминания, мин<input id="setThreshold" type="number" min="1" max="1440" value="${esc(String(s.threshold ?? 30))}"></label><label>Приветствие бота<textarea id="setWelcome" rows="3">${esc(s.bot_welcome || "")}</textarea></label><label>Причина изменения<textarea id="setReason" rows="2" required maxlength="500">Плановая корректировка справочников</textarea></label><div class="ad-actions">${btn("settingsSave", "Сохранить", "check", "", "primary")}</div></form><h3>История настроек</h3><div class="ad-list ad-panel">${audit || empty("Изменений пока нет")}</div><h3>Параметры процесса</h3><div class="ad-rule">Веса подбора, таймауты, SLA, лимиты платежей и хранения. Версия реестра ${esc(String(paramRegistry.version || 0))}. Каждое изменение фиксируется в аудите.</div><div class="ad-list ad-panel">${paramsHtml || empty("Параметры не заданы")}</div><label>Причина изменения параметров<input id="paramReason" maxlength="500" value="Плановая корректировка параметров"></label><div class="ad-actions">${btn("paramSaveAll", "Сохранить параметры", "check", "", "primary")}</div>`;
  }

  async function pageJournal() {
    const data = await api().request("/journal");
    return `<div class="ad-rule">Системный журнал: аудит карточек, передачи и эскалации суперпользователю.</div><div class="ad-list ad-panel">${data.entries.map((e) => `<div class="ad-item">${ico("file")}<div class="ad-item-main"><b>${esc(e.text)}</b><small>${esc(e.kind)} · ${esc(e.appId || "—")} · ${esc(e.who || "—")} · ${esc(e.at)}</small></div>${e.appId ? btn("detail", "Карточка", "", e.appId) : ""}</div>`).join("") || empty("Журнал пуст")}</div>`;
  }

  async function pageChat() {
    window.__adminChatCtx = { api: api(), esc, ico, mname };
    const html = await window.AdminChat.page(api(), esc, btn, ico, mname, empty);
    return html;
  }

  async function pageHealth() {
    const data = await api().request("/health");
    return `<div class="ad-list ad-panel">${data.items.map((i) => `<div class="ad-item">${ico("activity")}<div class="ad-item-main"><b>${esc(i.name)}</b><small>${esc(i.detail || "")}</small></div><span class="ad-tag ${i.status === "ok" ? "ad-ok" : ""}">${esc(i.status)}</span></div>`).join("")}</div>`;
  }

  async function pageExecutors() {
    const list = boot.executors || [];
    return `<div class="ad-toolbar">${btn("execInvite", "Приглашение исполнителю", "file", "", "primary")}</div><div class="ad-rule">Доступность и пауза не отменяют текущие задания. Администратор управляет допуском, специализациями и лимитами, но не выдаёт менеджерские роли.</div><div class="ad-grid">${list.map((e) => `<article class="ad-card"><div class="ad-row"><span class="ad-avatar">${esc(e.name.slice(-1))}</span><div class="ad-item-main"><b>${esc(e.name)}</b><small>${e.state === "ready" ? "Принимает офферы" : "Пауза предложений"} · активных ${esc(String(e.activeWorks))}</small></div></div><p class="ad-text">${esc(e.special || "Специализация не указана")}${e.workLimit ? " · лимит " + esc(String(e.workLimit)) : " · без лимита"}</p><div class="ad-actions">${btn("execEdit", "Настройки", "", e.id)}</div></article>`).join("") || empty("Нет исполнителей")}</div>`;
  }

  async function pageOwnerChat() {
    if (!boot?.owner) return empty("Доступ только владельцу");
    const data = await api().request("/owner-thread");
    const rows = (data.messages || []).map((row) => `<div class="ad-item"><div class="ad-item-main"><b>${row.sender === "owner" ? "Владелец" : "Администратор"}</b><small>${esc(row.time)}${row.row ? " · " + esc(row.row) : ""}</small><p class="ad-text">${esc(row.text)}</p></div></div>`).join("");
    return `<div class="ad-rule">Личный рабочий диалог владельца и администрации. Прочтение не закрывает задачу.</div><div class="ad-list ad-panel">${rows || empty("Сообщений пока нет")}</div><form class="ad-form" id="ownerThreadForm"><label>Заявка, если есть<input id="ownerThreadRow" maxlength="80"></label><label>Сообщение<textarea id="ownerThreadText" rows="4" required maxlength="4000"></textarea></label><div class="ad-actions">${btn("ownerThreadSend", "Отправить", "check", "", "primary")}</div></form>`;
  }

  async function pageAccess() {
    if (!boot?.owner) return empty("Доступ только владельцу");
    const data = await api().request("/api/owner/invitations");
    const staff = await api().request("/api/owner/staff");
    const audit = await api().request("/api/owner/staff/audit");
    const roleName = { manager: "Менеджер", administrator: "Администратор", executor: "Исполнитель", superuser: "Суперпользователь", ufs_admin: "Файловый администратор" };
    const stateName = { created: "Ожидает принятия", claimed: "Ожидает подтверждения", approved: "Назначено", expired: "Истекло" };
    const accessButtons = (item) => {
      if (!["manager", "administrator", "executor"].includes(item.role)) return "";
      if (item.state === "active" && item.active_work) return `<small>Сначала передайте ${item.active_work} открытых объектов и задач</small>`;
      const key = `${item.telegram_id}|${item.role}|${item.version}`;
      if (item.state === "active") return btn("ownerAccess", "Приостановить", "", key + "|suspend") + btn("ownerAccess", "Отозвать", "", key + "|revoke");
      if (item.state === "suspended") return btn("ownerAccess", "Восстановить", "", key + "|restore") + btn("ownerAccess", "Отозвать", "", key + "|revoke");
      return "";
    };
    return `<div class="ad-toolbar">${btn("ownerInvite", "Пригласить сотрудника", "users", "", "primary")}</div><h2>Сотрудники</h2><div class="ad-list ad-panel">${(staff.staff || []).map((item) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(roleName[item.role] || item.role)} · ${esc(item.telegram_id)}</b><small>${esc(item.state)} · открытых объектов ${esc(item.active_work)} · версия ${esc(item.version)}</small></div><div class="ad-actions">${accessButtons(item)}</div></div>`).join("") || empty("Сотрудников пока нет")}</div><h2>Приглашения</h2><div class="ad-list ad-panel">${(data.invitations || []).map((item) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(item.name)} · ${esc(roleName[item.role] || item.role)}</b><small>Telegram ID ${esc(item.claimed_id || item.bound_id || "после принятия")} · ${esc(stateName[item.state] || item.state)} · до ${esc(item.expires_at)}</small></div>${item.state === "claimed" ? btn("ownerApprove", "Подтвердить", "check", item.id, "primary") : ""}</div>`).join("") || empty("Приглашений пока нет")}</div><h2>История доступа</h2><div class="ad-list ad-panel">${(audit.events || []).map((event) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(event.action)} · ${esc(roleName[event.role] || event.role)}</b><small>${esc(event.subject_id || "—")} · ${esc(event.occurred_at)} · ${esc(event.actor_id)}</small><p class="ad-text">${esc(event.reason)}</p></div></div>`).join("") || empty("Действий пока нет")}</div>`;
  }

  async function pageShifts() {
    const addDays = (date, days) => new Date(Date.parse(date + "T00:00:00Z") + days * 86400000).toISOString().slice(0, 10);
    const start = shiftWeek + "T00:00:00+03:00";
    const end = addDays(shiftWeek, shiftDays) + "T00:00:00+03:00";
    const data = await api().request("/api/admin/shifts?" + new URLSearchParams({ start, end }));
    const labels = { scheduled: "Запланирована", active: "В работе", break: "Перерыв", ending: "Передача", closed: "Завершена", cancelled: "Отменена", missed: "Пропущена" };
    const next = { scheduled: ["cancel", "Отменить"], active: ["break", "Перерыв"], break: ["resume", "Вернуться"], ending: ["close", "Завершить"] };
    const when = (value) => new Date(value).toLocaleString("ru-RU", { timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    shiftRows = data.shifts || [];
    const rows = shiftRows.map((shift) => {
      const action = next[shift.state];
      return `<div class="ad-item"><div class="ad-item-main"><b>${esc(mname(shift.manager_id))} · ${esc(labels[shift.state] || shift.state)}</b><small>${esc(when(shift.starts_at))} — ${esc(when(shift.ends_at))} МСК · ${esc(shift.reason)}</small></div>${shift.state === "scheduled" ? btn("shiftEdit", "Изменить", "", shift.id) : ""}${action ? btn("shiftAction", action[1], "", `${shift.id}|${shift.version}|${action[0]}`) : ""}</div>`;
    });
    return `<div class="ad-toolbar">${btn("shiftView", "День", "", "1")}${btn("shiftView", "Неделя", "", "7")}${btn("shiftWeek", "←", "", String(-shiftDays))}<b>${esc(shiftWeek)} — ${esc(addDays(shiftWeek, shiftDays - 1))}</b>${btn("shiftWeek", "→", "", String(shiftDays))}${btn("shiftNew", "Добавить смену", "file", "", "primary")}</div><div class="ad-list ad-panel">${rows.join("") || empty("Смен в этот период нет")}</div><h2>Периоды без дежурного</h2><div class="ad-list ad-panel">${(data.coverage_gaps || []).map((gap) => `<div class="ad-item">${esc(when(gap.starts_at))} — ${esc(when(gap.ends_at))} МСК</div>`).join("") || empty("График покрывает весь период")}</div>`;
  }

  async function pageNotices() {
    const data = await api().request("/notices");
    notices = data.notices || [];
    const visible = notices.filter(
      (notice) =>
        noticeFilter === "all" ||
        (noticeFilter === "unread" && !notice.read) ||
        notice.type === noticeFilter,
    );
    const unread = notices.filter((notice) => !notice.read).length;
    const typeName = {
      finance: "Финансы",
      late: "Просрочка",
      unassigned: "Без ответственного",
      dispute: "Обращение",
      handoff: "Передача",
      attention: "Контроль",
    };
    return `<div class="ad-toolbar"><div class="ad-tabs">${[
      ["all", "Все"],
      ["unread", `Непрочитанные · ${unread}`],
      ["finance", "Финансы"],
      ["late", "Просрочки"],
      ["unassigned", "Без ответственного"],
      ["dispute", "Обращения"],
      ["handoff", "Передачи"],
    ].map(([value, label]) => btn("noticeFilter", label, "", value, noticeFilter === value ? "ad-active" : "")).join("")}</div>${unread ? btn("noticesReadAll", "Прочитать все", "check") : ""}</div><div class="ad-rule">Прочитано не равно устранено. Сигнал закрывается только после завершения бизнес-действия.</div><div class="ad-list ad-panel">${visible.map((notice) => `<div class="ad-item ${notice.read ? "" : "ad-unread"}">${ico(notice.type === "finance" ? "wallet" : notice.type === "dispute" ? "flag" : notice.type === "handoff" ? "transfer" : "activity")}<div class="ad-item-main"><b>${esc(notice.title)}</b><small>${esc(typeName[notice.type] || notice.type)} · ${esc(notice.object || "")}${notice.due ? " · до " + esc(notice.due) : ""}${notice.managerId ? " · " + esc(mname(notice.managerId)) : ""}</small><p class="ad-text">${esc(notice.text || "")}</p></div>${notice.read ? "" : btn("noticeRead", "Прочитано", "check", notice.id)}${notice.action === "detail" && notice.row ? btn("detail", "Открыть", "", notice.row) : notice.action === "issue" ? btn("issue", "Разобрать", "", notice.object) : notice.action === "handoffs" ? btn("page", "Передачи", "", "handoffs") : ""}</div>`).join("") || empty("Уведомлений нет")}</div>`;
  }

  async function pageHandoffs() {
    const data = await api().request("/api/admin/handoffs");
    handoffRows = data.handoffs || [];
    const labels = { pending: "Ожидает принятия", accepted: "Принята", cancelled: "Отменена", expired: "Истекла" };
    const pending = handoffRows.filter((row) => row.state === "pending");
    const history = handoffRows.filter((row) => row.state !== "pending");
    const card = (row) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(mname(row.from_manager_id))} → ${esc(mname(row.to_manager_id))}</b><small>${esc(labels[row.state] || row.state)} · ${row.counts?.objects ?? (row.items || []).length} объектов · ${row.counts?.openTasks ?? 0} задач · ${esc(row.reason || "")}</small><small>${esc((row.items || []).map((item) => item.displayId || item.id).join(", "))}</small></div>${row.state === "pending" ? btn("handoffCancel", "Отменить", "", `${row.id}|${row.version}`, "primary") : ""}</div>`;
    return `<div class="ad-toolbar">${btn("handoffNew", "Создать передачу", "transfer", "", "primary")}${btn("refresh", "Обновить", "check")}</div><div class="ad-rule">Получатель принимает передачу сам. До принятия доступ остаётся у текущего менеджера; после принятия объекты и задачи переходят атомарно.</div><h3>Ожидают принятия · ${pending.length}</h3><div class="ad-list ad-panel">${pending.map(card).join("") || empty("Нет ожидающих передач")}</div><h3>История</h3><div class="ad-list ad-panel">${history.map(card).join("") || empty("История пуста")}</div>`;
  }

  const pages = {
    overview: pageOverview,
    attention: pageAttention,
    team: () => Promise.resolve(pageTeam()),
    apps: pageApps,
    orders: pageOrders,
    finance: pageFinance,
    chat: pageChat,
    disputes: pageDisputes,
    handoffs: pageHandoffs,
    notices: pageNotices,
    executors: pageExecutors,
    audit: pageJournal,
    journal: pageJournal,
    announcements: pageAnnouncements,
    settings: pageSettings,
    analytics: pageAnalytics,
    macros: pageMacros,
    health: pageHealth,
    access: pageAccess,
    ownerChat: pageOwnerChat,
    ...(shiftsEnabled ? { shifts: pageShifts } : {}),
    more: () => Promise.resolve(`<div class="ad-list ad-panel">${nav
      .filter((item) => !["access", "ownerChat"].includes(item[0]) || boot?.owner)
      .map((item) => btn("page", item[1], item[2], item[0])).join("")}</div>`),
  };

  async function draw() {
    const title = [...nav, ["more", "Ещё"]].find((n) => n[0] === page)?.[1] || "Обзор";
    const body = await pages[page]();
    $("adContent").innerHTML = body;
    const inp = $("adQuery");
    if (inp) {
      inp.oninput = () => {
        query = inp.value;
        void draw();
      };
    }
    const om = $("adOrderOwner");
    const os = $("adOrderStatus");
    const att = $("adAttention");
    const fo = $("adFinanceOwner");
    const ff = $("adFinanceFilter");
    const ao = $("adAppOwner");
    const iff = $("adIssueFilter");
    if (att) att.onchange = () => { attentionFilter = att.value; void draw(); };
    if (ao) ao.onchange = () => { appOwner = ao.value; void draw(); };
    if (fo) fo.onchange = () => { financeOwner = fo.value; void draw(); };
    if (ff) ff.onchange = () => { financeFilter = ff.value; void draw(); };
    if (iff) iff.onchange = () => { issueFilter = iff.value; void draw(); };
    const selAll = $("adSelectAll");
    if (selAll) selAll.onchange = async () => {
      const data = await loadRows(
        page === "apps"
          ? { kind: "app", ...(appTab === "free" ? { free: "true" } : { assigned: "true", manager_id: appOwner }), search: query, limit: "40" }
          : { kind: "order", manager_id: orderManager, status: orderStatus, search: query, limit: "40", include_closed: orderArchive ? "true" : "false" },
      );
      for (const r of data.rows || []) selAll.checked ? selected.add(r.id) : selected.delete(r.id);
      void draw();
    };
    if (om) om.onchange = () => {
      orderManager = om.value;
      void draw();
    };
    if (os) os.onchange = () => {
      orderStatus = os.value;
      void draw();
    };
    if (page === "chat" && window.AdminChat) {
      window.__adminChatCtx = { api: api(), esc, ico, mname };
      const search = $("adThreadSearch");
      if (search) search.oninput = () => {
        const term = search.value.trim().toLocaleLowerCase("ru");
        $("adChatThreads")?.querySelectorAll("[data-ad=chatPick]").forEach((item) => {
          item.hidden = !item.textContent.toLocaleLowerCase("ru").includes(term);
        });
      };
      const form = $("adChatForm");
      if (form) {
        form.oninput = () => window.AdminChat.clearKey();
        form.onsubmit = (e) => {
          e.preventDefault();
          void window.AdminChat.send(api());
        };
      }
      if ($("adChatThreads")?.querySelector("[data-ad=chatPick].ad-active")) {
        void window.AdminChat.refreshPane(api(), esc, ico, mname);
      }
    }
  }

  async function render() {
    const title = [...nav, ["more", "Ещё"]].find((n) => n[0] === page)?.[1] || "Обзор";
    const unread = boot?.adminUnread ? ` · ${boot.adminUnread}` : "";
    const noticeUnread = Number(boot?.noticesUnread || 0);
    const noticeBtn = `<button type="button" class="ad-btn secondary ad-iconbtn" data-ad="notices" aria-label="Уведомления" title="Уведомления">${ico("bell")}${noticeUnread ? `<span class="ad-badge">${esc(String(noticeUnread))}</span>` : ""}</button>`;
    root.innerHTML = `<aside class="ad-rail"><div class="ad-brand"><span class="ad-logo">Б</span><div><b>Биржа</b><small>Панель администратора<br>V1.1+</small></div></div>${mainNav.map(navBtn).join("")}<div class="ad-rail-label">ИНСТРУМЕНТЫ</div>${extrasNav.map(navBtn).join("")}${boot?.owner ? ownerNav.map(navBtn).join("") : ""}</aside><main class="ad-main"><div class="ad-wrap"><header class="ad-header"><div><div class="ad-eyebrow">Управление биржей</div><h1>${esc(title)}</h1></div><div class="ad-header-controls">${boot?.owner ? `<a class="ad-btn secondary ad-owner-link" href="/owner" aria-label="Кабинет владельца" title="Кабинет владельца">${ico("crown")}<span>Владелец</span></a>` : ""}${noticeBtn}${btn("search", "Поиск по CRM", "search", "", "secondary ad-iconbtn")}<span class="ad-label">${btn("page", "Чат" + unread, "chat", "chat")}</span>${btn("refresh", "Обновить", "check", "", "secondary ad-iconbtn")}</div></header><div id="adContent"></div></div></main><nav class="ad-bottom">${mobileNav.map(navBtn).join("")}</nav>`;
    await draw();
  }

  function detailBody(data) {
    const r = data.row;
    const tabs = [
      ["overview", "Условия"],
      ["stages", "Этапы"],
      ["files", "Файлы"],
      ["finance", "Финансы"],
      ["history", "История"],
    ];
    const navTabs = tabs
      .map(([k, n]) => btn("detailTab", n, "", id + "|" + k, detailTab === k ? "primary" : "secondary"))
      .join("");
    let body = "";
    if (detailTab === "overview") {
      const notes = (data.adminNotes || [])
        .map(
          (n) =>
            `<div class="ad-item"><div class="ad-item-main"><b>${esc(n.text)}</b><small>${esc(n.author || "")} · ${esc(n.at || "")}</small></div></div>`,
        )
        .join("");
      body = `<div class="ad-profile-grid">${kpi("Стоимость", (r.amount || 0) + " ₽", "")}${kpi("Вознаграждение", (r.payout || "—") + (r.payout ? " ₽" : ""), "")}</div><p class="ad-text">${esc(r.desc || "Нет описания")}</p><p><b>Исполнитель:</b> ${esc(r.executor || "Не назначен")}</p><div class="ad-actions" style="margin-top:12px">${btn("orderChat", "Чат заказчика", "chat", r.id + "|customer")}${r.executor ? btn("orderChat", "Чат исполнителя", "chat", r.id + "|executor") : ""}${btn("adminNote", "Заметка", "", r.id)}${btn("detailTab", "Финансы", "", r.id + "|finance")}</div>${notes ? `<h3>Заметки администратора</h3><div class="ad-list ad-panel">${notes}</div>` : ""}`;
    } else if (detailTab === "stages") {
      const stages = r.paymentStages || [];
      body = stages.length
        ? `<div class="ad-list ad-panel">${stages
            .map(
              (s, i) =>
                `<div class="ad-item"><div class="ad-item-main"><b>Этап ${i + 1} · ${esc(s.name)}</b><small>${s.paid ? "Оплачен" : "Не оплачен"} · ${s.paidOut ? "Выплачен" : "Выплата не подтверждена"}</small><small>${esc(s.result || "")}</small></div><b>${esc(String(s.price))} ₽</b></div>`,
            )
            .join("")}</div>`
        : empty("Один этап", "Заказ не разбит на этапы");
    } else if (detailTab === "files") {
      body = data.files?.length
        ? `<div class="ad-list ad-panel">${data.files
            .map(
              (f) =>
                `<div class="ad-item">${ico("file")}<div class="ad-item-main"><b>${esc(f.name)}</b><small>${esc(f.category)}</small></div>${fileBtns(f.id)}</div>`,
            )
            .join("")}</div>`
        : empty("Нет файлов в каталоге");
    } else if (detailTab === "finance") {
      if (!data.finance) {
        body = `<p class="ad-muted">Загрузка финансовых данных…</p>`;
      } else {
        const fin = data.finance;
        body = `<div class="ad-kpis">${kpi("Сумма", (fin.row.amount || 0) + " ₽", "")}${kpi("Проверка", fin.verifyOpen ? "Открыта" : "Нет", "")}</div><div class="ad-list ad-panel">${fin.receipts
          .map(
            (f) =>
              `<div class="ad-item">${ico("wallet")}<div class="ad-item-main"><b>${esc(f.name)}</b><small>${esc(f.category)}${f.size ? " · " + f.size + " б" : ""}</small></div>${fileBtns(f.id)}</div>`,
          )
          .join("") || empty("Нет чеков")}</div>`;
      }
    } else {
      const items = [
        ...(data.audit || []).map((a) => ({
          text: a.text || "",
          who: "Менеджер " + (a.manager_id || "—"),
          time: a.at || "",
        })),
        ...(data.transfers || []).map((t) => ({
          text: `Передача: ${t.from} → ${t.to}. ${t.reason || ""}`,
          who: "Передача",
          time: t.time || "",
        })),
      ];
      body = `<div class="ad-list ad-panel">${items
        .map(
          (x) =>
            `<div class="ad-item">${ico("history")}<div class="ad-item-main"><b>${esc(x.text || "")}</b><small>${esc(x.who)} · ${esc(x.time)}</small></div></div>`,
        )
        .join("") || empty("История пока пуста")}</div>`;
    }
    return `<p><b>Менеджер:</b> ${esc(r.managerId ? mname(r.managerId) : "Не назначен")} · <b>Заказчик:</b> ${esc(r.person)}</p><div class="ad-detail-nav">${navTabs}</div>${body}`;
  }

  let id = "";

  async function showDetail(rowId, tab = "overview") {
    id = rowId;
    detailTab = tab;
    if (!detailCache || detailCache.row?.id !== rowId) {
      detailCache = await api().request("/requests/" + encodeURIComponent(rowId));
    }
    if (detailTab === "finance" && !detailCache.finance) {
      detailCache.finance = await api().request(
        "/requests/" + encodeURIComponent(rowId) + "/finance",
      );
    }
    const r = detailCache.row;
    dlg.classList.add("ad-wide");
    openDlg(
      r.id + " · " + r.title,
      statusLabels[r.status] || r.status,
      detailBody(detailCache),
      `${!r.closed ? btn("assign", r.managerId ? "Передать" : "Назначить менеджера", "transfer", rowId, "primary") : ""}${btn("chat", "Менеджеру", "chat", r.managerId || "")}${btn("orderChat", "Заказчик", "chat", rowId + "|customer")}${r.executor ? btn("orderChat", "Исполнитель", "chat", rowId + "|executor") : ""}${btn("closeDlg", "Закрыть")}`,
    );
  }

  function macroForm(existing) {
    const m = existing || { title: "", body: "", role: "customer" };
    openDlg(
      existing ? "Редактировать макрос" : "Новый общий макрос",
      "Шаблон для менеджеров",
      `<form class="ad-form" id="macroForm"><label>Название<input id="macroTitle" required maxlength="80" value="${esc(m.title)}"></label><label>Получатель<select id="macroRole"><option value="customer" ${m.role === "customer" ? "selected" : ""}>Заказчик</option><option value="executor" ${m.role === "executor" ? "selected" : ""}>Исполнитель</option></select></label><label>Текст<textarea id="macroBody" required rows="5" maxlength="4000">${esc(m.body)}</textarea></label><p class="ad-hint">Переменные: {order}, {recipient}, {amount}, {deadline}, {customer}</p></form>`,
      btn("macroSave", "Сохранить", "check", m.id || "", "primary") +
        (existing ? btn("macroDelete", "Удалить", "", m.id) : "") +
        btn("closeDlg", "Отмена"),
    );
  }

  function handoffForm() {
    const managers = boot?.managers || [];
    if (managers.length < 2) return toast("Нужны минимум два действующих менеджера");
    const fromOptions = managers
      .map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`)
      .join("");
    openDlg(
      "Новая передача заявок",
      "Сначала проверьте состав объектов, затем создайте передачу",
      `<form class="ad-form" id="handoffForm"><label>Текущий ответственный<select id="handoffFrom">${fromOptions}</select></label><label>Получатель<select id="handoffTo">${managers.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("")}</select></label><label>Объекты<small id="handoffHint">Загрузка…</small><div id="handoffObjects" class="ad-transfer-list"></div></label><label>Причина<textarea id="handoffReason" rows="2" required maxlength="1000">Передача заявок</textarea></label></form><div id="handoffPreview"></div>`,
      btn("handoffPreview", "Проверить", "check", "", "primary") +
        btn("handoffCreate", "Создать передачу", "transfer", "") +
        btn("closeDlg", "Отмена"),
    );
    const syncTo = () => {
      const from = $("handoffFrom")?.value;
      for (const option of $("handoffTo")?.options || []) {
        option.disabled = option.value === from;
      }
      if ($("handoffTo")?.value === from) {
        const next = [...$("handoffTo").options].find((option) => !option.disabled);
        if (next) $("handoffTo").value = next.value;
      }
    };
    const loadObjects = async () => {
      const from = $("handoffFrom")?.value;
      if (!from) return;
      $("handoffHint").textContent = "Загрузка…";
      const data = await loadRows({ manager_id: from, limit: "200" });
      const rows = data.rows || [];
      $("handoffObjects").innerHTML =
        rows
          .map(
            (row) =>
              `<label class="ad-check"><input type="checkbox" class="handoffObject" value="${esc(row.id)}" checked><span>${esc(row.displayId || row.id)} · ${esc(row.title)} · ${esc(row.statusLabel || row.status)}${(boot.reconcileIds || []).includes(row.id) ? " · сверка" : ""}</span></label>`,
          )
          .join("") || empty("У ответственного нет открытых объектов");
      $("handoffHint").textContent = `${rows.length} объектов. Снимите отметку с тех, что остаются.`;
      dlg.dataset.handoffPayload = "";
      $("handoffPreview").innerHTML = "";
    };
    $("handoffFrom").onchange = () => {
      syncTo();
      void loadObjects();
    };
    syncTo();
    void loadObjects();
  }

  async function handoffPreview() {
    const from = $("handoffFrom")?.value;
    const to = $("handoffTo")?.value;
    const reason = $("handoffReason")?.value.trim();
    const objectIds = [...dlg.querySelectorAll(".handoffObject:checked")].map(
      (input) => input.value,
    );
    if (!from || !to || !reason || !objectIds.length) {
      return toast("Выберите объекты, получателя и причину");
    }
    const preview = await api().request("/api/admin/handoffs/preview", {
      method: "POST",
      body: { from_manager_id: +from, object_ids: objectIds },
    });
    $("handoffPreview").innerHTML = `<div class="ad-rule">Проверка: ${preview.counts.objects} объектов, ${preview.counts.openTasks} открытых задач, ${preview.counts.urgent} срочных, ${preview.counts.reconcile} на сверке.</div><div class="ad-list ad-panel">${preview.items.map((item) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(item.displayId || item.id)} · ${esc(item.title)}</b><small>${esc(item.statusLabel)} · задач ${item.openTasks}${item.reconcile ? " · сверка" : ""}${item.unread ? " · непрочитанных " + item.unread : ""}</small></div></div>`).join("")}</div>`;
    dlg.dataset.handoffPayload = JSON.stringify({
      from_manager_id: +from,
      to_manager_id: +to,
      reason,
      object_ids: objectIds,
    });
  }

  function handoffCancelForm(value) {
    const [id, version] = value.split("|");
    openDlg(
      "Отменить передачу",
      "Получатель не сможет принять этот список",
      `<form class="ad-form"><label>Причина отмены<textarea id="handoffCancelReason" rows="3" required maxlength="1000">Передача отменена администратором</textarea></label></form>`,
      btn("handoffCancelSave", "Отменить передачу", "", `${id}|${version}`, "primary") +
        btn("closeDlg", "Назад"),
    );
  }

  function assignForm(id) {
    const recommended = String(boot?.recommendedManagerId || "");
    const opts = boot.managers
      .map(
        (m) =>
          `<option value="${esc(m.id)}" ${String(m.id) === recommended ? "selected" : ""}>${esc(m.name)} · нагрузка ${esc(String(m.score ?? 0))}${String(m.id) === recommended ? " · рекомендация" : ""}</option>`,
      )
      .join("");
    openDlg(
      "Назначить менеджера",
      id,
      `<form id="assignForm" class="ad-form"><label>Менеджер<select id="assignManager" required><option value="">Выберите</option>${opts}</select></label><p class="ad-hint">${esc(boot?.recommendedReason || "Рекомендация учитывает активные объекты и срочные задачи.")}</p><label>Причина<textarea id="assignReason" rows="2" required maxlength="500">Назначение администратором</textarea></label></form>`,
      btn("assignSubmit", "Подтвердить", "check", id, "primary") + btn("closeDlg", "Отмена"),
    );
  }

  async function assign(id) {
    const manager_id = +$("assignManager").value;
    const reason = $("assignReason").value.trim();
    if (!manager_id || !reason) return toast("Укажите менеджера и причину");
    const expected = detailCache?.row?.id === id ? detailCache.version : null;
    await api().request("/requests/" + encodeURIComponent(id) + "/assign", {
      method: "POST",
      body: {
        manager_id,
        reason,
        ...(expected != null ? { expected_version: expected } : {}),
      },
    });
    closeDlg(true);
    boot = await api().request("/bootstrap");
    toast("Назначено");
    await render();
  }

  function bulkRowsFiltered() {
    if (!adBulk) return [];
    const q = (adBulk.q || "").trim().toLowerCase();
    return (adBulk.rows || []).filter((r) => {
      if (adBulk.kind === "app" && r.kind !== "app") return false;
      if (adBulk.kind === "order" && r.kind !== "order") return false;
      if (!q) return true;
      return [r.id, r.title, r.person, r.managerId]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }

  function captureBulkForm() {
    if (!adBulk) return;
    adBulk.why = $("adBulkWhy")?.value || adBulk.why || "";
    adBulk.ack = !!$("adBulkAck")?.checked;
    adBulk.default = $("adBulkTarget")?.value || adBulk.default || "";
    adBulk.multi = !!dlg.querySelector('input[name=bulkDest][value=multi]')?.checked;
  }

  async function beginBulk(source = "all", preIds = []) {
    let params = { limit: "200" };
    if (source === "free") params = { kind: "app", free: "true", limit: "200" };
    else if (source === "orphan") params = { manager_id: "orphan", limit: "200" };
    else if (source !== "all") params = { manager_id: source, limit: "200" };
    const data = await loadRows(params);
    adBulk = {
      source,
      kind: source === "free" ? "app" : "all",
      q: "",
      ids: new Set(preIds.length ? preIds : selected.size ? [...selected] : []),
      map: {},
      default: "",
      multi: false,
      why: preIds.length === 1 ? "Распределение" : "",
      ack: false,
      rows: data.rows || [],
    };
    bulkScreen();
  }

  function bulkScreen() {
    if (!adBulk) return;
    captureBulkForm();
    const opts = boot.managers.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("");
    const targetOpts = boot.managers
      .map(
        (m) =>
          `<option value="${esc(m.id)}" ${String(m.id) === String(adBulk.default) ? "selected" : ""}>${esc(m.name)}</option>`,
      )
      .join("");
    const sourceChoices = [
      ["all", "Все активные объекты"],
      ["free", "Свободные заявки"],
      ["orphan", "Очередь перераспределения"],
      ...(boot.managers || []).map((m) => [m.id, m.name]),
    ];
    const rs = bulkRowsFiltered();
    const recon = new Set(boot.reconcileIds || []);
    const body = `<SecureForm class="ad-form"><label>Текущий ответственный<select id="adBulkSource">${sourceChoices.map(([k, n]) => `<option value="${esc(k)}" ${adBulk.source === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label><div class="ad-toolbar"><select id="adBulkKind"><option value="all" ${adBulk.kind === "all" ? "selected" : ""}>Заявки и заказы</option><option value="app" ${adBulk.kind === "app" ? "selected" : ""}>Заявки</option><option value="order" ${adBulk.kind === "order" ? "selected" : ""}>Заказы</option></select><input id="adBulkQuery" value="${esc(adBulk.q)}" placeholder="Номер или название"></div><div class="ad-row"><label class="ad-check"><input type="checkbox" id="adBulkAll" ${rs.length && rs.every((r) => adBulk.ids.has(r.id)) ? "checked" : ""}>Выбрать все в списке</label><small>Выбрано: ${adBulk.ids.size}</small></div><div id="adBulkList" class="ad-transfer-list">${rs.map((r) => `<div class="ad-item"><input type="checkbox" data-bulkpick="${esc(r.id)}" ${adBulk.ids.has(r.id) ? "checked" : ""}><div class="ad-item-main"><b>${esc(r.id)}</b><small>${esc(r.title)} · ${esc(r.managerId ? mname(r.managerId) : "—")}${recon.has(r.id) ? " · сверка" : ""}</small></div>${adBulk.multi ? `<select data-bulkto="${esc(r.id)}"><option value="">Менеджер</option>${opts}</select>` : ""}</div>`).join("") || empty("Нет объектов")}</div><label class="ad-check"><input type="radio" name="bulkDest" value="one" ${adBulk.multi ? "" : "checked"}> Одному менеджеру</label><label class="ad-check"><input type="radio" name="bulkDest" value="multi" ${adBulk.multi ? "checked" : ""}> Разным менеджерам</label><label id="adBulkOneWrap">Новый ответственный<select id="adBulkTarget"><option value="">Выберите</option>${targetOpts}</select></label><label>Причина<textarea id="adBulkWhy" required rows="2" maxlength="500">${esc(adBulk.why)}</textarea></label>${[...adBulk.ids].some((id) => recon.has(id)) ? `<label class="ad-check"><input type="checkbox" id="adBulkAck" ${adBulk.ack ? "checked" : ""}> Подтверждаю необходимость финансовой сверки по выбранным объектам</label>` : ""}</SecureForm>`.replace("<SecureForm", "<form").replace("</SecureForm>", "</form>");
    openDlg("Перераспределение", "Мастер передачи объектов", body, btn("bulkWizardReview", "Проверить", "check", "", "primary") + btn("closeDlg", "Отмена"));
    dlg.querySelectorAll('input[name=bulkDest]').forEach((r) => {
      r.onchange = () => {
        adBulk.multi = !!dlg.querySelector('input[name=bulkDest][value=multi]')?.checked;
        const wrap = $("adBulkOneWrap");
        if (wrap) wrap.hidden = adBulk.multi;
        const list = $("adBulkList");
        if (list) {
          list.querySelectorAll("[data-bulkto]").forEach((sel) => {
            sel.hidden = !adBulk.multi;
          });
        }
      };
    });
    $("adBulkSource")?.addEventListener("change", (e) => { void beginBulk(e.target.value); });
    $("adBulkKind")?.addEventListener("change", (e) => { adBulk.kind = e.target.value; bulkScreen(); });
    $("adBulkQuery")?.addEventListener("input", (e) => { adBulk.q = e.target.value; bulkScreen(); });
    $("adBulkAll")?.addEventListener("change", (e) => {
      for (const r of rs) e.target.checked ? adBulk.ids.add(r.id) : adBulk.ids.delete(r.id);
      bulkScreen();
    });
    dlg.querySelectorAll("[data-bulkpick]").forEach((cb) => {
      cb.onchange = () => {
        cb.checked ? adBulk.ids.add(cb.dataset.bulkpick) : adBulk.ids.delete(cb.dataset.bulkpick);
        bulkScreen();
      };
    });
    dlg.querySelectorAll("[data-bulkto]").forEach((sel) => {
      sel.value = adBulk.map[sel.dataset.bulkto] || "";
      sel.onchange = () => { adBulk.map[sel.dataset.bulkto] = sel.value; };
    });
    const oneWrap = $("adBulkOneWrap");
    if (oneWrap) oneWrap.hidden = adBulk.multi;
  }

  function bulkPlanItem(id, manager_id) {
    const row = (all.rows || []).find(item => item.id === id);
    return {
      id, manager_id,
      expected_version: row?.version,
      expected_manager_id: row?.managerId ? Number(row.managerId) : null,
    };
  }

  function bulkWizardReview() {
    captureBulkForm();
    if (!adBulk?.ids.size || !adBulk.why.trim()) return toast("Выберите объекты и укажите причину");
    const recon = new Set(boot.reconcileIds || []);
    if ([...adBulk.ids].some((id) => recon.has(id)) && !adBulk.ack) return toast("Подтвердите финансовую сверку");
    const items = [];
    for (const id of adBulk.ids) {
      const manager_id = +(adBulk.multi ? adBulk.map[id] || adBulk.default : adBulk.default);
      if (!manager_id) return toast("Назначьте менеджера для " + id);
      items.push(bulkPlanItem(id, manager_id));
    }
    openDlg(
      "Подтверждение перераспределения",
      items.length + " объектов",
      `<ul class="ad-list">${items.map((i) => `<li class="ad-item"><b>${esc(i.id)}</b> → ${esc(mname(i.manager_id))}</li>`).join("")}</ul><p class="ad-muted">${esc(adBulk.why)}</p>`,
      btn("bulkWizardSubmit", "Подтвердить", "transfer", "", "primary") + btn("bulkWizardBack", "Назад"),
      true,
    );
    dlg.dataset.bulkPayload = JSON.stringify({ items, reason: adBulk.why, reconcile_ack: !!adBulk.ack });
  }

  function bulkForm() {
    const opts = boot.managers.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("");
    const ids = [...selected];
    bulkMap.clear();
    ids.forEach((id) => bulkMap.set(id, ""));
    openDlg(
      "Перераспределение",
      "Выбрано: " + selected.size,
      `<form class="ad-form" id="bulkForm"><label class="ad-check"><input type="radio" name="bulkMode" value="one" ${bulkMulti ? "" : "checked"}> Одному менеджеру</label><label class="ad-check"><input type="radio" name="bulkMode" value="multi" ${bulkMulti ? "checked" : ""}> Разным менеджерам</label><div id="bulkOne"><label>Новый ответственный<select id="bulkManager"><option value="">Выберите</option>${opts}</select></label></div><div id="bulkMulti" hidden class="ad-transfer-list">${ids
        .map(
          (id) =>
            `<div class="ad-item"><div class="ad-item-main"><b>${esc(id)}</b></div><select class="ad-recipient" data-bulk-row="${esc(id)}"><option value="">Менеджер</option>${opts}</select></div>`,
        )
        .join("")}</div><label>Причина<textarea id="bulkReason" required rows="2" maxlength="500"></textarea></label><label class="ad-check"><input type="checkbox" id="bulkReconcileAck">Учитываю незавершённую финансовую сверку</label></form>`,
      btn("bulkReview", "Проверить", "check", "", "primary") + btn("closeDlg", "Отмена"),
    );
    const sync = () => {
      bulkMulti = !!dlg.querySelector('input[name=bulkMode][value=multi]')?.checked;
      const one = dlg.querySelector("#bulkOne");
      const multi = dlg.querySelector("#bulkMulti");
      if (one) one.hidden = bulkMulti;
      if (multi) multi.hidden = !bulkMulti;
    };
    dlg.querySelectorAll('input[name=bulkMode]').forEach((r) => {
      r.onchange = sync;
    });
    sync();
  }

  function bulkReviewDlg() {
    const reason = $("bulkReason")?.value.trim();
    if (!reason || !selected.size) return toast("Укажите причину");
    const items = [];
    if (bulkMulti) {
      for (const id of selected) {
        const sel = dlg.querySelector(`select[data-bulk-row="${CSS.escape(id)}"]`);
        const manager_id = +(sel?.value || 0);
        if (!manager_id) return toast("Назначьте менеджера для " + id);
        items.push(bulkPlanItem(id, manager_id));
      }
    } else {
      const manager_id = +$("bulkManager").value;
      if (!manager_id) return toast("Выберите менеджера");
      items.push(...[...selected].map((id) => bulkPlanItem(id, manager_id)));
    }
    const needsReconcile = items.some((item) => (boot.reconcileIds || []).includes(item.id));
    if (needsReconcile && !$("bulkReconcileAck")?.checked) return toast("Подтвердите финансовую сверку");
    openDlg(
      "Подтверждение передачи",
      reason,
      `<ul class="ad-list">${items.map((i) => `<li class="ad-item"><b>${esc(i.id)}</b> → ${esc(mname(i.manager_id))}</li>`).join("")}</ul>`,
      btn("bulkSubmit", "Подтвердить", "transfer", "", "primary") + btn("bulkFormBack", "Назад"),
    );
    dlg.dataset.bulkPayload = JSON.stringify({ items, reason, reconcile_ack: needsReconcile });
  }

  async function bulkSubmit() {
    const payload = JSON.parse(dlg.dataset.bulkPayload || "{}");
    if (!payload.items?.length) return;
    const result = await api().request("/bulk-transfer", {
      method: "POST",
      body: { items: payload.items, reason: payload.reason, reconcile_ack: !!payload.reconcile_ack },
    });
    const ok = result.results.filter((r) => r.ok).length;
    closeDlg(true);
    adBulk = null;
    dlg.dataset.bulkPayload = "";
    selected.clear();
    bulkMode = false;
    bulkMulti = false;
    boot = await api().request("/bootstrap");
    toast(`Передано ${ok} из ${result.results.length}`);
    await render();
  }

  async function showIssue(id) {
    const data = await api().request("/issues");
    const issue = data.issues.find((x) => x.id === id);
    if (!issue) return;
    const locked = issue.state === "Передано суперпользователю";
    const states = locked
      ? `<option selected>Передано суперпользователю</option>`
      : `<option>На рассмотрении</option><option>Требуется уточнение</option><option>Решено</option><option>Закрыто</option>`;
    openDlg(
      issue.title,
      issue.state,
      `${locked ? `<div class="ad-rule">Эскалированное обращение закрывает владелец. Администратор может только дописать комментарий.</div>` : ""}<div class="ad-list">${(issue.messages || []).map((m) => `<div class="ad-bubble"><small>${esc(m.who)}</small>${esc(m.text)}</div>`).join("")}</div><form class="ad-form" id="issueForm"><label>Новый статус<select id="issueState" ${locked ? "disabled" : ""}>${states}</select></label><label>Ответ<textarea id="issueReply" required rows="3"></textarea></label></form>`,
      (locked ? "" : btn("issueSubmit", "Сохранить", "check", id, "primary")) +
        (locked ? "" : btn("issueEscalate", "Суперпользователю", "flag", id)) +
        btn("closeDlg", "Закрыть"),
    );
  }

  async function issueSubmit(id) {
    await api().request("/issues/" + encodeURIComponent(id), {
      method: "POST",
      body: { state: $("issueState").value, text: $("issueReply").value.trim() },
    });
    closeDlg();
    toast("Обращение обновлено");
    await render();
  }

  function announceForm() {
    const picks = boot.managers
      .map(
        (m) =>
          `<label class="ad-check"><input type="checkbox" class="annMgr" value="${esc(m.id)}" checked> ${esc(m.name)}</label>`,
      )
      .join("");
    openDlg(
      "Рабочее объявление",
      "Менеджеры получат сообщение в переписке",
      `<form class="ad-form"><label>Сообщение<textarea id="annText" rows="4" required maxlength="2000"></textarea></label><div class="ad-panel-body">${picks}</div></form>`,
      btn("announceSend", "Отправить", "chat", "", "primary") + btn("closeDlg", "Отмена"),
    );
  }

  async function announceSend() {
    const text = $("annText").value.trim();
    if (!text) return;
    const manager_ids = [...dlg.querySelectorAll(".annMgr")]
      .filter((x) => x.checked)
      .map((x) => +x.value);
    if (!manager_ids.length) return toast("Выберите получателей");
    await api().request("/announce", {
      method: "POST",
      body: { text, manager_ids },
    });
    closeDlg();
    toast("Объявление отправлено");
  }

  function disputeNewForm() {
    openDlg(
      "Новый спор",
      "Внутреннее обращение администратора",
      `<form class="ad-form"><label>Тема<input id="dispTitle" required maxlength="120"></label><label>Заявка (необязательно)<input id="dispRow" maxlength="80" placeholder="A-0001"></label><label>Описание<textarea id="dispText" required rows="4" maxlength="2000"></textarea></label></form>`,
      btn("disputeCreate", "Создать", "flag", "", "primary") + btn("closeDlg", "Отмена"),
    );
  }

  async function finDetailDlg(opId) {
    const parts = String(opId).split("|");
    const rowId = parts[0];
    const kind = parts[1] || "";
    const stageIndex = parts[2] !== undefined && parts[2] !== "" ? +parts[2] : null;
    const data = await api().request("/requests/" + encodeURIComponent(rowId) + "/finance");
    const stage =
      stageIndex != null && !Number.isNaN(stageIndex) ? data.stages?.[stageIndex] : null;
  const finNote = data.financeNote || "";
    openDlg(
      "Финансы · " + rowId,
      (kind ? kind + " · " : "") + (data.row.statusLabel || data.row.status),
      `<div class="ad-kpis">${kpi("Сумма", currency(data.row.amount || 0), "")}${kpi("Проверка", data.verifyOpen ? "Открыта" : "Нет", "")}${stage ? kpi("Этап", stage.name || "—", currency(stage.price)) : ""}</div><h3>Чеки и оплаты</h3><div class="ad-list ad-panel">${data.receipts.map((f) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(f.name)}</b><small>${esc(f.category)}</small></div>${fileBtns(f.id)}</div>`).join("") || empty("Нет вложений оплаты")}</div><h3>Этапы</h3><div class="ad-list ad-panel">${data.stages.map((s) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(s.name)}</b><small>${s.paid ? "Оплачен" : "Не оплачен"} · ${s.paidOut ? "Выплачен" : "Выплата не подтверждена"}</small></div><b>${currency(s.price)}</b></div>`).join("") || empty("Один этап")}</div><form class="ad-form"><label>Комментарий к сверке<textarea id="finNoteText" rows="3">${esc(finNote)}</textarea></label></form>`,
      btn("finNoteSave", "Сохранить комментарий", "check", rowId) + btn("reconcile", "Запросить сверку", "flag", rowId) + btn("closeDlg", "Закрыть"),
      true,
    );
  }

  function mgrProfileBody(data) {
    const tab = mgrProfileTab;
    if (tab === "overview") {
      return `<div class="ad-kpis">${kpi("Заявки", data.stats.apps, "Открытые")}${kpi("Заказы", data.stats.orders, "Активные")}${kpi("Срочные", data.stats.verify + data.stats.review + data.stats.payout, "Проверки и финансы")}${kpi("Просрочки", data.stats.late, "По сроку", "", "", data.stats.late ? "ad-danger" : "")}</div><div class="ad-rule">Нагрузка ${esc(String(data.score ?? 0))}: меньше — лучше. ${esc(data.reconcile.length ? "На сверке: " + data.reconcile.join(", ") : "Финансовых сверок нет.")}</div>`;
    }
    if (tab === "apps" || tab === "orders") {
      const rows = data[tab] || [];
      return `<div class="ad-list ad-panel">${rows.map((row) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(row.displayId || row.id)} · ${esc(row.title)}</b><small>${esc(row.statusLabel)}${row.closed ? " · закрыто" : ""}${row.late ? " · просрочено" : ""}</small></div>${btn("detail", "Открыть", "", row.id)}</div>`).join("") || empty(tab === "apps" ? "Заявок нет" : "Заказов нет")}</div>`;
    }
    if (tab === "tasks") {
      return `<div class="ad-list ad-panel">${(data.tasks || []).map((row) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(row.displayId || row.id)} · ${esc(row.title)}</b><small>${esc(row.statusLabel)}</small></div>${btn("detail", "Открыть", "", row.id)}</div>`).join("") || empty("Нет горячих задач")}</div>`;
    }
    if (tab === "shifts") {
      const labels = { scheduled: "Запланирована", active: "В работе", break: "Перерыв", ending: "Передача", closed: "Завершена", cancelled: "Отменена", missed: "Пропущена" };
      return `<div class="ad-list ad-panel">${(data.shifts || []).map((shift) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(labels[shift.state] || shift.state)}</b><small>${esc(shift.starts_at)} — ${esc(shift.ends_at)} · ${esc(shift.reason)}</small></div></div>`).join("") || empty("Смены недоступны или не заданы")}</div>`;
    }
    if (tab === "transfers") {
      return `<div class="ad-list ad-panel">${(data.transfers || []).map((item) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(item.title)}</b><small>${esc(String(item.from))} → ${esc(String(item.to))} · ${esc(item.time || "")}</small><p class="ad-text">${esc(item.reason || "")}</p></div></div>`).join("") || empty("Передач нет")}</div><h3>Handoff</h3><div class="ad-list ad-panel">${(data.handoffs || []).map((row) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(row.state)}</b><small>${esc(row.from_manager_id)} → ${esc(row.to_manager_id)} · ${esc(row.reason || "")}</small></div></div>`).join("") || empty("Handoff нет")}</div>`;
    }
    if (tab === "issues") {
      return `<div class="ad-list ad-panel">${(data.issues || []).map((issue) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(issue.title)}</b><small>${esc(issue.state)}</small></div>${btn("issue", "Разобрать", "", issue.id)}</div>`).join("") || empty("Обращений нет")}</div>`;
    }
    return `<div class="ad-list ad-panel">${(data.audit || []).map((item) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(item.text || "")}</b><small>${esc(item.appId || "")} · ${esc(item.at || "")}</small></div></div>`).join("") || empty("История пуста")}</div>`;
  }

  function mgrProfileDraw(mid, data) {
    const tabs = [
      ["overview", "Обзор"],
      ["apps", "Заявки"],
      ["orders", "Заказы"],
      ["tasks", "Задачи"],
      ...(shiftsEnabled ? [["shifts", "Смены"]] : []),
      ["transfers", "Передачи"],
      ["issues", "Обращения"],
      ["history", "История"],
    ];
    dlg.classList.add("ad-wide");
    openDlg(
      mname(mid),
      "Карточка менеджера",
      `<div class="ad-detail-nav">${tabs.map(([key, label]) => btn("mgrProfileTab", label, "", `${mid}|${key}`, mgrProfileTab === key ? "primary" : "secondary")).join("")}</div>${mgrProfileBody(data)}`,
      btn("bulk", "Передать работу", "transfer", mid) +
        btn("chat", "Написать", "chat", mid) +
        btn("closeDlg", "Закрыть"),
    );
  }

  async function mgrProfileDlg(mid, tab = "overview") {
    const data = await api().request("/managers/" + encodeURIComponent(mid) + "/workspace");
    mgrProfileCache = { mid, data };
    mgrProfileTab = tab;
    mgrProfileDraw(mid, data);
  }

  async function execEditDlg(eid) {
    const data = await api().request("/executors/" + encodeURIComponent(eid));
    const active = data.active || [];
    const summary = `<div class="ad-mini-grid">${[["Активных", data.activeWorks], ["Выплачено", currency((data.paidKopecks || 0) / 100)], ["Лимит", data.workLimit || "—"], ["Офферы", data.paused ? "Пауза" : "Принимает"]].map(([label, value]) => `<div><b>${esc(String(value))}</b><small>${esc(label)}</small></div>`).join("")}</div>`;
    const orders = `<h3>Активные задания</h3><div class="ad-list ad-panel">${active.map((row) => `<div class="ad-item"><div class="ad-item-main"><b>${esc(row.displayId || row.id)} · ${esc(row.title)}</b><small>${esc(row.statusLabel)}${row.late ? " · просрочено" : ""}</small></div>${btn("detail", "Открыть", "", row.id)}</div>`).join("") || empty("Активных заданий нет")}</div>`;
    openDlg(
      "Исполнитель " + eid,
      "Карточка, лимиты и специализация",
      `${summary}${orders}<form class="ad-form"><label>Специализация<input id="execSpec" maxlength="200" value="${esc(data.special)}"></label><label>Лимит активных (0 = без лимита)<input id="execLimit" type="number" min="0" max="99" value="${esc(String(data.workLimit))}"></label><label class="ad-check"><input id="execPaused" type="checkbox" ${data.paused ? "checked" : ""}> Не принимает офферы</label></form>`,
      btn("execSave", "Сохранить", "check", eid, "primary") + btn("closeDlg", "Закрыть"),
    );
  }

  function execInviteForm() {
    openDlg(
      "Приглашение исполнителя",
      "Доступ появится после принятия и подтверждения владельцем",
      `<form class="ad-form"><label>Имя<input id="execInviteName" required maxlength="120"></label><label>Telegram ID, если известен<input id="execInviteId" inputmode="numeric" pattern="[0-9]*"></label><label>Срок действия<select id="execInviteTtl"><option value="1">1 час</option><option value="24" selected>24 часа</option><option value="72">3 дня</option><option value="168">7 дней</option></select></label><label>Комментарий<textarea id="execInviteNote" rows="3" maxlength="500"></textarea></label></form>`,
      btn("execInviteSave", "Создать приглашение", "check", "", "primary") + btn("closeDlg", "Отмена"),
    );
  }

  function ownerInviteForm() {
    openDlg(
      "Пригласить сотрудника", "Назначение подтвердится после принятия приглашения",
      `<form class="ad-form"><label>Имя<input id="ownerInviteName" required maxlength="120"></label><label>Роль<select id="ownerInviteRole"><option value="manager">Менеджер</option><option value="administrator">Администратор</option><option value="executor">Исполнитель</option></select></label><label>Telegram ID, если известен<input id="ownerInviteId" inputmode="numeric" pattern="[0-9]*"></label><label>Срок действия<select id="ownerInviteTtl"><option value="1">1 час</option><option value="24" selected>24 часа</option><option value="72">3 дня</option><option value="168">7 дней</option></select></label><label>Комментарий<textarea id="ownerInviteNote" rows="3" maxlength="500"></textarea></label></form>`,
      btn("ownerInviteSave", "Создать приглашение", "check", "", "primary") + btn("closeDlg", "Отмена"),
    );
  }

  function shiftForm(shift = null) {
    openDlg("Смена менеджера", "Время укажите по Москве. Смена может перейти через полночь.", `<form class="ad-form"><label>Менеджер<select id="shiftManager">${(boot?.managers || []).map((item) => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join("")}</select></label><label>Начало<input id="shiftStart" type="datetime-local" required></label><label>Окончание<input id="shiftEnd" type="datetime-local" required></label><label>Повторение<select id="shiftRepeatDays"><option value="1">Ежедневно</option><option value="7">Еженедельно</option></select></label><label>Количество смен<input id="shiftRepeatCount" type="number" min="1" max="366" value="1" required></label><label>Причина<input id="shiftReason" required maxlength="500" value="График"></label></form>`, btn("shiftSave", "Сохранить", "check", shift ? `${shift.id}|${shift.version}` : "", "primary") + btn("closeDlg", "Отмена"));
    if (shift) {
      const local = (value) => new Date(Date.parse(value) + 3 * 3600000).toISOString().slice(0, 16);
      $("shiftManager").value = String(shift.manager_id);
      $("shiftManager").disabled = true;
      $("shiftStart").value = local(shift.starts_at);
      $("shiftEnd").value = local(shift.ends_at);
      $("shiftReason").value = "";
      $("shiftRepeatDays").closest("label").hidden = true;
      $("shiftRepeatCount").closest("label").hidden = true;
    }
  }

  function invitationResult(result) {
    const payload = "staff_" + result.token;
    const link = boot?.botUsername ? `https://t.me/${boot.botUsername}?start=${payload}` : `/start ${payload}`;
    openDlg("Приглашение создано", "Скопируйте ссылку и передайте сотруднику", `<div class="ad-form"><label>Ссылка или команда<textarea id="inviteLink" readonly rows="3">${esc(link)}</textarea></label><small>Код показывается один раз. Срок действия до ${esc(result.expires_at)}.</small></div>`, btn("copyInvite", "Копировать", "file", "", "primary") + btn("closeDlg", "Закрыть"));
  }

  function extMsgForm(payload) {
    const [rowId, role] = payload.split("|");
    openDlg(
      role === "customer" ? "Сообщение заказчику" : "Сообщение исполнителю",
      rowId,
      `<form class="ad-form"><label>Текст<textarea id="extMsgText" required rows="4" maxlength="4000"></textarea></label><p class="ad-hint">Отправится от имени ответственного менеджера с пометкой администратора.</p></form>`,
      btn("extMsgSend", "Отправить", "chat", payload, "primary") + btn("closeDlg", "Отмена"),
    );
  }

  async function orderChatDlg(value) {
    const [rowId, role] = value.split("|");
    const who = role === "customer" ? "Заказчик" : "Исполнитель";
    const conv = await api().request(
      "/requests/" + encodeURIComponent(rowId) + "/conversation?role=" + encodeURIComponent(role),
    );
    const log =
      conv.messages
        ?.map((m) => {
          const files = (m.fileIds || [])
            .map(
              (fid) =>
                `<div class="ad-attachment"><span>${esc(fid.split("_").pop())}</span>${fileBtns(fid)}</div>`,
            )
            .join("");
          return `<div class="ad-bubble ${m.me ? "mine" : ""}"><small>${m.me ? "Менеджер" : esc(who)}</small>${esc(m.text)}${files}${m.file ? `<div class="ad-attachment"><span>${esc(m.file)}</span></div>` : ""}<time>${esc(m.time)}</time></div>`;
        })
        .join("") || empty("Нет сообщений");
    dlg.classList.add("ad-wide", "ad-chat-dialog");
    openDlg(
      who,
      rowId,
      `<div class="ad-rule">Просмотр переписки заказа. Ответ уходит в чат с пометкой администратора.</div><div class="ad-thread-scroll" style="max-height:42vh">${log}</div><form class="ad-form" id="orderChatForm"><label>Ответ<textarea id="orderChatText" rows="3" maxlength="4000"></textarea></label></form>`,
      btn("orderChatSend", "Отправить", "chat", value, "primary") + btn("closeDlg", "Закрыть"),
    );
  }

  function adminNoteForm(rowId) {
    openDlg(
      "Заметка администратора",
      rowId,
      `<form class="ad-form"><label>Текст<textarea id="adminNoteText" required rows="3" maxlength="2000"></textarea></label></form>`,
      btn("adminNoteSave", "Сохранить", "check", rowId, "primary") + btn("closeDlg", "Отмена"),
    );
  }

  function searchDlg() {
    openDlg(
      "Поиск по CRM",
      "Заявки, менеджеры и файлы",
      `<input id="adGlobalSearch" placeholder="Номер, имя, файл"><div id="adGlobalResults" class="ad-list ad-panel"></div>`,
      btn("closeDlg", "Закрыть"),
    );
    $("adGlobalSearch").oninput = async () => {
      const q = $("adGlobalSearch").value.trim();
      if (!q) return ($("adGlobalResults").innerHTML = "");
      const data = await api().request("/search?" + new URLSearchParams({ q }).toString());
      const blocks = [
        ...(data.rows || []).map(
          (r) =>
            `<div class="ad-item">${ico("file")}<div class="ad-item-main"><b>${esc(r.id)}</b><small>${esc(r.title)} · ${esc(r.statusLabel || "")}</small></div>${btn("detail", "Открыть", "", r.id)}</div>`,
        ),
        ...(data.managers || []).map(
          (m) =>
            `<div class="ad-item">${ico("users")}<div class="ad-item-main"><b>${esc(m.name)}</b><small>Менеджер</small></div>${btn("mgrProfile", "Профиль", "", m.id)}${btn("chat", "Написать", "chat", m.id)}</div>`,
        ),
        ...(data.files || []).map(
          (f) =>
            `<div class="ad-item">${ico("file")}<div class="ad-item-main"><b>${esc(f.name)}</b><small>${esc(f.appId)} · ${esc(f.label)}</small></div>${btn("filePreview", "Просмотр", "file", f.id)}${btn("detail", "Карточка", "", f.appId)}</div>`,
        ),
      ];
      $("adGlobalResults").innerHTML = blocks.join("") || empty("Ничего не найдено");
    };
  }

  function rowMenuDlg(rowId) {
    openDlg(
      rowId,
      "Действия",
      `<div class="ad-actions">${btn("detail", "Открыть карточку", "", rowId, "primary")}${btn("assign", "Назначить менеджера", "transfer", rowId)}${btn("bulkBeginOne", "Передать", "transfer", rowId)}${btn("orderChat", "Чат заказчика", "chat", rowId + "|customer")}</div>`,
      btn("closeDlg", "Закрыть"),
    );
  }

  async function dispatch(act, value) {
    switch (act) {
      case "page":
        page = value;
        query = "";
        selected.clear();
        bulkMode = false;
        if (value === "orders") {
          orderStatus = "all";
          orderArchive = false;
        } else if (value === "apps") {
          appTab = "free";
        } else if (value === "finance") {
          financeFilter = "all";
        }
        await render();
        break;
      case "signal":
        query = "";
        selected.clear();
        if (value === "free") {
          page = "apps";
          appTab = "free";
        } else if (value === "late") {
          page = "orders";
          orderStatus = "late";
          orderArchive = false;
        } else {
          page = "finance";
          financeFilter = "check";
        }
        await render();
        break;
      case "archive":
        orderArchive = !orderArchive;
        await draw();
        break;
      case "finFilter":
        financeFilter = value;
        await draw();
        break;
      case "rowMenu":
        rowMenuDlg(value);
        break;
      case "appTab":
        appTab = value;
        await draw();
        break;
      case "refresh":
        boot = await api().request("/bootstrap");
        await render();
        break;
      case "notices":
        page = "notices";
        await render();
        break;
      case "noticeFilter":
        noticeFilter = value;
        await draw();
        break;
      case "noticeRead": {
        const result = await api().request("/notices/read", {
          method: "POST",
          body: { ids: [value] },
        });
        boot.noticesUnread = Number(result.unread || 0);
        await render();
        break;
      }
      case "noticesReadAll": {
        const result = await api().request("/notices/read", {
          method: "POST",
          body: { ids: notices.filter((notice) => !notice.read).map((notice) => notice.id) },
        });
        boot.noticesUnread = Number(result.unread || 0);
        await render();
        break;
      }
      case "orderView":
        orderView = value;
        await draw();
        break;
      case "detail":
        detailCache = null;
        await showDetail(value);
        break;
      case "detailTab": {
        const [rid, tab] = value.split("|");
        await showDetail(rid, tab);
        break;
      }
      case "macroNew":
        macroForm(null);
        break;
      case "macroEdit": {
        const data = await api().request("/macros");
        macroForm(data.macros.find((x) => x.id === value));
        break;
      }
      case "macroSave":
        await api().request(
          value ? "/macros/" + encodeURIComponent(value) : "/macros",
          {
            method: value ? "PUT" : "POST",
            body: {
              title: $("macroTitle").value.trim(),
              body: $("macroBody").value.trim(),
              role: $("macroRole").value,
            },
          },
        );
        closeDlg();
        toast("Макрос сохранён");
        if (page === "macros") await draw();
        break;
      case "macroDelete":
        await api().request("/macros/" + encodeURIComponent(value), {
          method: "DELETE",
        });
        closeDlg();
        toast("Удалено");
        if (page === "macros") await draw();
        break;
      case "paramSaveAll": {
        if (!paramRegistry) return toast("Параметры не загружены");
        const reason = ($("paramReason")?.value || "").trim() || "Корректировка параметров";
        let saved = 0;
        for (const p of paramRegistry.parameters || []) {
          const el = document.getElementById("param_" + p.key.replace(/[^a-z0-9]/gi, "_"));
          if (!el) continue;
          const value = Number(el.value);
          if (!Number.isFinite(value) || value === Number(p.value)) continue;
          await api().request(`/settings/${encodeURIComponent(p.key)}`, {
            method: "PATCH",
            body: { value, reason },
          });
          saved += 1;
        }
        toast(saved ? `Сохранено параметров: ${saved}` : "Изменений нет");
        await draw();
        break;
      }
      case "settingsSave": {
        const categories = $("setCategories").value.split("\n").map((x) => x.trim()).filter(Boolean);
        const reasons = $("setReasons").value.split("\n").map((x) => x.trim()).filter(Boolean);
        let tariffs;
        try {
          tariffs = JSON.parse($("setTariffs").value);
        } catch {
          return toast("Тарифы должны быть корректным JSON");
        }
        if (!Array.isArray(tariffs)) return toast("Тарифы должны быть массивом");
        const reason = $("setReason").value.trim();
        if (!reason) return toast("Укажите причину изменения");
        const saved = await api().request("/settings", {
          method: "PUT",
          body: {
            categories,
            reasons,
            tariffs,
            threshold: +$("setThreshold").value,
            bot_welcome: $("setWelcome").value.trim(),
            expected_version: settingsVersion,
            reason,
          },
        });
        settingsVersion = Number(saved.version || settingsVersion + 1);
        toast("Настройки сохранены · версия " + settingsVersion);
        await draw();
        break;
      }
      case "assign":
        assignForm(value);
        break;
      case "assignSubmit":
        await assign(value);
        break;
      case "bulkMode":
        bulkMode = !bulkMode;
        selected.clear();
        await draw();
        break;
      case "bulk":
        bulkMode = true;
        selected.clear();
        query = "";
        await beginBulk(value || "all");
        break;
      case "bulkBeginOne":
        await beginBulk("all", [value]);
        break;
      case "bulkWizardReview":
        bulkWizardReview();
        break;
      case "bulkWizardSubmit":
        if (dlg.dataset.busy) break;
        dlg.dataset.busy = "1";
        try {
          await bulkSubmit();
        } finally {
          delete dlg.dataset.busy;
        }
        break;
      case "bulkWizardBack":
        closeDlg();
        bulkScreen();
        break;
      case "bulkSel":
        bulkForm();
        break;
      case "bulkReview":
        bulkReviewDlg();
        break;
      case "bulkFormBack":
        bulkForm();
        break;
      case "bulkSubmit":
        await bulkSubmit();
        break;
      case "disputeNew":
        disputeNewForm();
        break;
      case "disputeCreate":
        await api().request("/disputes", {
          method: "POST",
          body: {
            title: $("dispTitle").value.trim(),
            row: $("dispRow").value.trim(),
            text: $("dispText").value.trim(),
          },
        });
        closeDlg();
        toast("Спор создан");
        if (page === "disputes") await draw();
        break;
      case "issue":
        await showIssue(value);
        break;
      case "issueSubmit":
        await issueSubmit(value);
        break;
      case "issueEscalate":
        await api().request("/issues/" + encodeURIComponent(value) + "/escalate", {
          method: "POST",
          body: { text: $("issueReply")?.value.trim() || "" },
        });
        closeDlg();
        toast("Эскалация отправлена");
        if (page === "disputes") await draw();
        break;
      case "finDetail":
        await finDetailDlg(value);
        break;
      case "finNoteSave":
        {
          const text = $("finNoteText").value.trim();
          if (!text) return toast("Введите комментарий");
          await api().request("/finance/" + encodeURIComponent(value) + "/note", {
            method: "POST",
            body: { text },
          });
          toast("Комментарий к сверке сохранён");
        }
        break;
      case "mgrProfile":
        await mgrProfileDlg(value);
        break;
      case "mgrProfileTab": {
        const [mid, tab] = value.split("|");
        mgrProfileTab = tab;
        if (mgrProfileCache?.mid === mid) mgrProfileDraw(mid, mgrProfileCache.data);
        else await mgrProfileDlg(mid, tab);
        break;
      }
      case "execEdit":
        await execEditDlg(value);
        break;
      case "execSave":
        await api().request("/executors/" + encodeURIComponent(value), {
          method: "PUT",
          body: {
            special: $("execSpec").value.trim(),
            work_limit: +$("execLimit").value,
            paused: $("execPaused").checked,
          },
        });
        closeDlg();
        boot = await api().request("/bootstrap");
        toast("Сохранено");
        if (page === "team") await draw();
        break;
      case "execInvite":
        execInviteForm();
        break;
      case "execInviteSave":
        {
        const name = $("execInviteName").value.trim();
        const rawId = $("execInviteId").value.trim();
        if (!name || (rawId && !/^\d+$/.test(rawId))) return toast("Укажите имя и корректный Telegram ID");
        const result = await api().request("/executors/invites", {
          method: "POST",
          body: { name, bound_id: rawId || null, ttl_hours: +$("execInviteTtl").value, note: $("execInviteNote").value.trim() },
        });
        invitationResult(result);
        break;
        }
      case "ownerInvite":
        ownerInviteForm();
        break;
      case "handoffNew":
        handoffForm();
        break;
      case "handoffPreview":
        await handoffPreview();
        break;
      case "handoffCreate": {
        const payload = JSON.parse(dlg.dataset.handoffPayload || "{}");
        if (!payload.object_ids?.length) return toast("Сначала выполните проверку");
        await api().request("/api/admin/handoffs", { method: "POST", body: payload });
        closeDlg(true);
        toast("Передача создана и ожидает принятия");
        boot = await api().request("/bootstrap");
        page = "handoffs";
        await render();
        break;
      }
      case "handoffCancel":
        handoffCancelForm(value);
        break;
      case "handoffCancelSave": {
        const [id] = value.split("|");
        const reason = $("handoffCancelReason").value.trim();
        if (!reason) return toast("Укажите причину");
        await api().request("/api/admin/handoffs/" + encodeURIComponent(id) + "/cancel", {
          method: "POST",
          body: { reason },
        });
        closeDlg(true);
        toast("Передача отменена");
        await draw();
        break;
      }
      case "shiftView":
        shiftDays = Number(value);
        await draw();
        break;
      case "shiftEdit":
        shiftForm(shiftRows.find((shift) => shift.id === value));
        break;
      case "shiftWeek":
        shiftWeek = new Date(Date.parse(shiftWeek + "T00:00:00Z") + Number(value) * 86400000).toISOString().slice(0, 10);
        await draw();
        break;
      case "shiftNew":
        shiftForm();
        break;
      case "shiftSave": {
        const managerId = $("shiftManager")?.value;
        const start = $("shiftStart")?.value;
        const end = $("shiftEnd")?.value;
        const reason = $("shiftReason")?.value.trim();
        if (!managerId || !start || !end || !reason) return toast("Заполните смену");
        const [id, version] = value.split("|");
        await api().request("/api/admin/shifts" + (id ? "/" + encodeURIComponent(id) : ""), { method: id ? "PATCH" : "POST", body: {
          expected_version: Number(version),
          manager_id: managerId, start_local: start, end_local: end,
          timezone: "Europe/Moscow", reason,
          repeat_count: Number($("shiftRepeatCount").value), repeat_days: Number($("shiftRepeatDays").value),
        } });
        closeDlg();
        toast(id ? "Смена обновлена" : "Смены созданы");
        await draw();
        break;
      }
      case "shiftAction": {
        const [id, version, action] = value.split("|");
        await api().request(`/api/admin/shifts/${encodeURIComponent(id)}/${encodeURIComponent(action)}`, {
          method: "POST", body: { expected_version: Number(version) },
        });
        toast("Смена обновлена");
        await draw();
        break;
      }
      case "ownerInviteSave": {
        const name = $("ownerInviteName").value.trim();
        const rawId = $("ownerInviteId").value.trim();
        if (!name || (rawId && !/^\d+$/.test(rawId))) return toast("Укажите имя и корректный Telegram ID");
        const result = await api().request("/api/owner/invitations", {
          method: "POST",
          body: { name, role: $("ownerInviteRole").value, bound_id: rawId || null, ttl_hours: +$("ownerInviteTtl").value, note: $("ownerInviteNote").value.trim() },
        });
        invitationResult(result);
        break;
      }
      case "ownerThreadSend": {
        const text = $("ownerThreadText")?.value.trim();
        if (!text) return toast("Введите сообщение");
        await api().request("/owner-thread", {
          method: "POST",
          body: { text, row: $("ownerThreadRow")?.value.trim() || "" },
        });
        toast("Сообщение отправлено");
        await draw();
        break;
      }
      case "ownerApprove":
        if (!window.confirm("Подтвердить назначение сотрудника? Проверьте Telegram ID в списке.")) break;
        await api().request("/api/owner/invitations/" + encodeURIComponent(value) + "/approve", { method: "POST" });
        toast("Полномочие назначено");
        await draw();
        break;
      case "ownerAccess": {
        const [telegramId, role, version, action] = value.split("|");
        const title = { suspend: "Приостановить доступ", restore: "Восстановить доступ", revoke: "Отозвать доступ" }[action];
        openDlg(title, `Telegram ID ${telegramId} · ${role}`, `<form class="ad-form"><label>Причина<textarea id="ownerAccessReason" required rows="3" maxlength="500"></textarea></label></form>`, btn("ownerAccessSave", "Подтвердить", "check", value, "primary") + btn("closeDlg", "Отмена"));
        break;
      }
      case "ownerAccessSave": {
        const [telegramId, role, version, action] = value.split("|");
        const reason = $("ownerAccessReason").value.trim();
        if (!reason) return toast("Укажите причину");
        await api().request(`/api/owner/staff/${encodeURIComponent(telegramId)}/${encodeURIComponent(role)}/${encodeURIComponent(action)}`, {
          method: "POST", body: { reason, expected_version: +version },
        });
        closeDlg();
        toast("Доступ обновлён");
        await draw();
        break;
      }
      case "copyInvite": {
        const field = $("inviteLink");
        try {
          await navigator.clipboard.writeText(field.value);
          toast("Скопировано");
        } catch {
          field.select();
          toast("Выделите и скопируйте ссылку");
        }
        break;
      }
      case "orderChat":
        await orderChatDlg(value);
        break;
      case "orderChatSend": {
        const [rowId, role] = value.split("|");
        const text = $("orderChatText")?.value.trim();
        if (!text) return toast("Введите сообщение");
        await api().request("/requests/" + encodeURIComponent(rowId) + "/external-message", {
          method: "POST",
          body: { role, text },
        });
        toast("Отправлено");
        await orderChatDlg(value);
        break;
      }
      case "filePreview":
        await previewFile(value);
        break;
      case "fileDownload": {
        const name =
          dlg.querySelector(`[data-ad=fileDownload][data-av="${CSS.escape(value)}"]`)?.closest(".ad-item")
            ?.querySelector("b")?.textContent || "file";
        await downloadFile(value, name);
        break;
      }
      case "extMsg":
        extMsgForm(value);
        break;
      case "extMsgSend": {
        const [rowId, role] = value.split("|");
        await api().request("/requests/" + encodeURIComponent(rowId) + "/external-message", {
          method: "POST",
          body: { role, text: $("extMsgText").value.trim() },
        });
        closeDlg();
        toast("Сообщение отправлено");
        break;
      }
      case "adminNote":
        adminNoteForm(value);
        break;
      case "adminNoteSave":
        await api().request("/requests/" + encodeURIComponent(value) + "/notes", {
          method: "POST",
          body: { text: $("adminNoteText").value.trim() },
        });
        closeDlg();
        detailCache = null;
        toast("Заметка сохранена");
        if (dlg.open) await showDetail(value);
        break;
      case "ordersMgr":
        orderManager = value;
        page = "orders";
        await render();
        break;
      case "chatPick":
        await window.AdminChat.pick(api(), esc, ico, mname, value);
        break;
      case "chatBack":
        document.querySelector(".ad-chat")?.classList.remove("ad-thread-open");
        break;
      case "chatReply":
        window.AdminChat.reply(value);
        break;
      case "chatSend":
        await window.AdminChat.send(api());
        break;
      case "chatFile":
        await window.AdminChat.download(api(), value);
        break;
      case "announce":
        announceForm();
        break;
      case "announceSend":
        await announceSend();
        break;
      case "search":
        searchDlg();
        break;
      case "chat":
        if (value) window.AdminChat?.setPendingThread(value);
        page = "chat";
        await render();
        if (value) await window.AdminChat?.pick(api(), esc, ico, mname, value);
        break;
      case "reconcile":
        await api().request("/reconcile", { method: "POST", body: { row: value } });
        toast("Запрошена сверка у менеджера");
        break;
      case "dlgBack":
        if (adBulk && dlg.dataset.bulkPayload) {
          closeDlg();
          dlg.dataset.bulkPayload = "";
          bulkScreen();
        } else {
          closeDlg();
        }
        break;
      case "closeDlg":
        dlg.classList.remove("ad-wide", "ad-chat-dialog");
        detailCache = null;
        dlg.dataset.bulkPayload = "";
        closeDlg(true);
        break;
      default:
        break;
    }
  }

  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-ad]");
    if (!b) return;
    e.preventDefault();
    void dispatch(b.dataset.ad, b.dataset.av || "").catch((err) =>
      toast(err?.message || "Не удалось выполнить действие"),
    );
  });
  dlg.addEventListener("click", (e) => {
    const b = e.target.closest("[data-ad]");
    if (!b) return;
    e.preventDefault();
    void dispatch(b.dataset.ad, b.dataset.av || "").catch((err) =>
      toast(err?.message || "Не удалось выполнить действие"),
    );
  });
  root.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches("[data-pick]")) {
      t.checked ? selected.add(t.dataset.pick) : selected.delete(t.dataset.pick);
    }
  });

  (async () => {
    try {
      boot = await api().request("/bootstrap");
      statusLabels = boot.statusLabels || {};
      root.hidden = false;
      document.documentElement.classList.add("ready");
      await render();
    } catch (err) {
      $("boot").textContent = err.message || "Не удалось загрузить панель";
    }
  })();
})();
