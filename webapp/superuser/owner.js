(() => {
  "use strict";

  const api = window.OwnerAPI;
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");

  const money = (value) =>
    value === null || value === undefined || Number.isNaN(Number(value))
      ? "н/д"
      : new Intl.NumberFormat("ru-RU", {
          style: "currency",
          currency: "RUB",
          maximumFractionDigits: 2,
        }).format(Number(value));
  const num = (value) =>
    value === null || value === undefined || Number.isNaN(Number(value))
      ? "н/д"
      : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(value));
  const pct = (value) => (value === null || value === undefined ? "н/д" : `${num(value)}%`);
  const dateText = (value) => {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return esc(value);
    return new Intl.DateTimeFormat("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      year: "2-digit",
      hour: String(value).includes("T") ? "2-digit" : undefined,
      minute: String(value).includes("T") ? "2-digit" : undefined,
    }).format(date);
  };
  const metricValue = (metric) => {
    if (metric.value === null || metric.value === undefined) return "н/д";
    if (metric.unit === "rub") return money(metric.value);
    if (metric.unit === "percent") return pct(metric.value);
    if (metric.unit === "hours") return `${num(metric.value)} ч`;
    if (metric.unit === "days") return `${num(metric.value)} дн.`;
    if (metric.unit === "ms") return `${num(metric.value)} мс`;
    return num(metric.value);
  };
  const quality = (value) => {
    if (value === "complete") return '<span class="ow-pill ok">полные данные</span>';
    if (value === "partial") return '<span class="ow-pill warn">частично</span>';
    return value ? `<span class="ow-pill">${esc(value)}</span>` : "";
  };

  const NAV = [
    ["overview", "Обзор", "◈"],
    ["analytics", "Аналитика", "⌁"],
    ["finance", "Финансы", "₽"],
    ["staff", "Сотрудники", "♙"],
    ["messages", "Сообщения", "✉"],
    ["reports", "Отчёты", "⇩"],
    ["survey", "Опрос заказчиков", "?"],
    ["audit", "Аудит", "≡"],
    ["system", "Инфраструктура", "◫"],
    ["settings", "Настройки", "⚙"],
    ["help", "Инструкция", "?"],
  ];
  const TITLES = {
    overview: ["Обзор бизнеса", "Фактические KPI, обязательства и сигналы"],
    analytics: ["Аналитика", "Продажи, маркетинг, продукт, команда и развитие"],
    finance: ["Финансовый центр", "Деньги, маржа, обязательства и вознаграждения"],
    staff: ["Сотрудники и роли", "Приглашения, гранты и история доступа"],
    messages: ["Рабочие сообщения", "Диалоги с администраторами и менеджерами"],
    survey: ["Опрос заказчиков", "Источники новых заказчиков и ответы"],
    reports: ["Отчёты", "Серверные XLSX, CSV ZIP, JSON и PDF"],
    audit: ["Журнал действий", "Append-only аудит владельца и операций"],
    system: ["Инфраструктура", "Реальные health-статусы, UFS и backup"],
    settings: ["Настройки", "Версионируемые политики и аудит изменений"],
    help: ["Инструкция", "Как читать данные и безопасно работать в кабинете"],
    more: ["Ещё", "Отчёты, сообщения, аудит, система и настройки"],
  };
  const ANALYTICS_TABS = [
    ["sales", "Продажи"],
    ["marketing", "Маркетинг"],
    ["product", "Продукт"],
    ["categories", "Категории"],
    ["team", "Команда"],
    ["repeat", "Повторные"],
    ["seasonality", "Сезонность"],
  ];
  const PRODUCT_TABS = [
    ["funnel", "Воронка"],
    ["buttons", "Кнопки"],
    ["paths", "Пути"],
    ["errors", "Ошибки"],
    ["time", "Время"],
    ["devices", "Устройства"],
    ["feedback", "Отзывы"],
    ["versions", "Версии"],
  ];
  const state = {
    boot: null,
    route: "overview",
    tab: "sales",
    productTab: "funnel",
    period: { from: "", to: "", timezone: "" },
    financeKind: "all",
    auditKind: "all",
    seq: 0,
    marketing: null,
    staff: null,
    finance: null,
    reports: null,
    settings: null,
    messages: null,
  };
  let reportPreviewUrl = "";
  let reportPreviewBlob = null;
  let reportPreviewName = "";

  const fileSize = (bytes) => {
    const size = Number(bytes);
    if (!Number.isFinite(size) || size <= 0) return "размер неизвестен";
    if (size < 1024) return `${num(size)} Б`;
    if (size < 1024 * 1024) return `${num(Math.round(size / 1024))} КБ`;
    return `${num((size / (1024 * 1024)).toFixed(1))} МБ`;
  };
  const reportFileName = (row) => {
    const suffix = row?.format === "csv" ? "csv.zip" : (row?.format || "xlsx");
    const base = String(row?.name || "owner-report").replace(/[\\/:*?"<>|]+/g, " ").trim();
    return `${base || "owner-report"}.${suffix}`;
  };

  const zoneDate = (value, timezone) => {
    try {
      return new Intl.DateTimeFormat("en-CA", {
        timeZone: timezone || "Europe/Moscow",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(value);
    } catch {
      return new Date(value).toISOString().slice(0, 10);
    }
  };
  const startOfMonth = () => `${today().slice(0, 7)}-01`;
  const today = () => zoneDate(new Date(), state.period.timezone || "Europe/Moscow");
  const shiftDay = (value, days) => {
    if (!value) return value;
    const date = new Date(value + "T12:00:00Z");
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0, 10);
  };
  state.period.from = startOfMonth();
  state.period.to = today();

  function periodQuery(extra = {}) {
    const params = new URLSearchParams();
    if (state.period.from) params.set("from", state.period.from);
    if (state.period.to) params.set("to", shiftDay(state.period.to, 1));
    if (state.period.timezone) params.set("timezone", state.period.timezone);
    Object.entries(extra).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") params.set(key, value);
    });
    return params.toString();
  }

  function periodToolbar() {
    return `<div class="ow-toolbar">
      <div class="ow-field"><span>С даты</span><input class="ow-input" type="date" id="owFrom" value="${esc(state.period.from)}"></div>
      <div class="ow-field"><span>По дату</span><input class="ow-input" type="date" id="owTo" value="${esc(state.period.to)}"></div>
      <button class="ow-btn small" data-ow="periodDays" data-v="7">7 дней</button>
      <button class="ow-btn small" data-ow="periodDays" data-v="30">30 дней</button>
      <button class="ow-btn small" data-ow="periodDays" data-v="month">Этот месяц</button>
      <button class="ow-btn primary small" data-ow="periodApply">Применить</button>
      <span class="grow"></span>
      <span class="ow-muted">${esc(state.period.timezone || "Europe/Moscow")} · ${dateText(new Date().toISOString())}</span>
    </div>`;
  }

  function navButton([id, label, icon]) {
    return `<button class="ow-navbtn ${state.route === id ? "active" : ""}" data-ow="nav" data-v="${id}">
      <span class="ow-ico">${esc(icon)}</span><span>${esc(label)}</span>
    </button>`;
  }

  function shell() {
    const app = $("#ownerApp");
    const navPrimary = NAV.slice(0, 6).map(navButton).join("");
    const navSecondary = NAV.slice(6).map(navButton).join("");
    const mobile = NAV.slice(0, 4)
      .concat([["more", "Ещё", "•••"]])
      .map(([id, label, icon]) => {
        const active = state.route === id
          || (id === "more" && !["overview", "analytics", "finance", "staff"].includes(state.route));
        return `<button class="ow-navbtn ${active ? "active" : ""}" data-ow="nav" data-v="${id}">
          <span class="ow-ico">${icon}</span><span>${label}</span>
        </button>`;
      })
      .join("");
    app.innerHTML = `
      <aside class="ow-side">
        <div class="ow-brand"><span class="ow-logo">Б</span><div><b>Биржа</b><small>Кабинет владельца<br>Superuser V1.1</small></div></div>
        <nav class="ow-nav">
          <div class="ow-nav-label">Бизнес</div>${navPrimary}
          <div class="ow-nav-label">Контроль</div>${navSecondary}
        </nav>
        <div class="ow-side-foot">${esc(state.boot?.owner?.name || "Владелец")}<br>${esc(state.boot?.botUsername ? "@" + state.boot.botUsername : "Telegram")}<br><span class="ow-pill gold">superuser</span></div>
      </aside>
      <main class="ow-main">
        <div class="ow-wrap">
          <header class="ow-header">
            <div><div class="ow-eyebrow">Только владелец · реальные данные</div><h1 id="owTitle"></h1><p id="owSubtitle"></p></div>
            <div class="ow-head-actions">
              <button class="ow-btn small" data-ow="theme" title="Сменить тему">◐</button>
              <a class="ow-btn small" href="/admin">Операционная CRM</a>
              <button class="ow-btn small" data-ow="refresh">Обновить</button>
            </div>
          </header>
          <div id="owContent"></div>
        </div>
      </main>
      <nav class="ow-bottom">${mobile}</nav>`;
    app.hidden = false;
    $("#ownerBoot").hidden = true;
  }

  function setHeader() {
    const [title, subtitle] = TITLES[state.route] || ["Кабинет владельца", ""];
    if ($("#owTitle")) $("#owTitle").textContent = title;
    if ($("#owSubtitle")) $("#owSubtitle").textContent = subtitle;
    $$(".ow-navbtn[data-ow='nav']").forEach((button) => {
      button.classList.toggle("active", button.dataset.v === state.route);
    });
  }

  function content(html) {
    const node = $("#owContent");
    if (node) node.innerHTML = html;
  }
  function loading() {
    content(`<div class="ow-grid">${"<div class='ow-skeleton'></div>".repeat(4)}</div>`);
  }
  function showError(error) {
    content(`<div class="ow-error"><b>Не удалось загрузить данные</b><p>${esc(error.message)}</p>
      <button class="ow-btn small" data-ow="refresh">Повторить</button></div>`);
  }
  function empty(text) {
    return `<div class="ow-empty">${esc(text)}</div>`;
  }
  function metricCards(metrics, drill = true) {
    return `<div class="ow-grid">${(metrics || [])
      .map(
        (metric) => `<article class="ow-card ow-metric ${drill && metric.drilldown_ref ? "click" : ""}" ${drill && metric.drilldown_ref ? `data-ow="drill" data-v="${esc(metric.drilldown_ref)}"` : ""}>
          <div class="ow-sub">${esc(metric.label)}</div>
          <div class="ow-kpi ow-value">${metricValue(metric)}</div>
          <div class="ow-sub">${quality(metric.quality)} ${metric.definition ? `<span title="${esc(metric.definition)}">ⓘ</span>` : ""}</div>
        </article>`,
      )
      .join("")}</div>`;
  }
  function funnel(rows) {
    const max = Math.max(1, ...(rows || []).map((row) => Number(row.value) || 0));
    return `<div class="ow-funnel">${(rows || [])
      .map(
        (row) => `<div class="ow-funnel-row"><span>${esc(row.label)}</span>
          <div class="ow-funnel-track"><div class="ow-funnel-fill" style="width:${Math.max(2, ((Number(row.value) || 0) / max) * 100)}%"></div></div>
          <b class="ow-num">${num(row.value)}</b></div>`,
      )
      .join("")}</div>`;
  }
  function table(rows, columns, emptyText = "Нет данных") {
    if (!rows || !rows.length) return empty(emptyText);
    return `<div class="ow-table-wrap"><table class="ow-table"><thead><tr>${columns
      .map((column) => `<th>${esc(column.label)}</th>`)
      .join("")}</tr></thead><tbody>${rows
      .map(
        (row) => `<tr>${columns
          .map((column) => {
            const value = column.render ? column.render(row) : row[column.key];
            return `<td class="${column.num ? "ow-num" : ""}">${value ?? "—"}</td>`;
          })
          .join("")}</tr>`,
      )
      .join("")}</tbody></table></div>`;
  }
  function toast(text, bad = false) {
    const node = $("#ownerToast");
    node.textContent = text;
    node.classList.toggle("bad", bad);
    node.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => (node.hidden = true), 3500);
  }
  async function load(silent = false) {
    const seq = ++state.seq;
    setHeader();
    if (!silent) loading();
    try {
      const routes = {
        overview: renderOverview, analytics: renderAnalytics, finance: renderFinance,
        staff: renderStaff, messages: renderMessages, reports: renderReports,
        audit: renderAudit, system: renderSystem, settings: renderSettings, survey: renderSurvey,
        help: renderHelp, more: renderMore,
      };
      if (routes[state.route]) await routes[state.route](seq);
    } catch (error) {
      if (seq === state.seq) showError(error);
    }
  }
  function go(route) {
    state.route = route;
    setHeader();
    load();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function renderMore(seq) {
    if (seq !== state.seq) return;
    content(`<div class="ow-grid two">${[
      ["messages", "Рабочие сообщения", "Администраторы и менеджеры"],
      ["reports", "Отчёты", "XLSX, CSV ZIP, JSON, PDF"],
      ["survey", "Опрос заказчиков", "Источники и ответы"],
      ["audit", "Аудит", "Append-only журнал"],
      ["system", "Инфраструктура", "Health, UFS, backup"],
      ["settings", "Настройки", "Политики и версии"],
      ["help", "Инструкция", "Как читать данные"],
    ].map(([route, title, text]) => `<button class="ow-card click" data-ow="nav" data-v="${route}" style="text-align:left">
      <h3>${esc(title)}</h3><div class="ow-sub">${esc(text)}</div></button>`).join("")}</div>`);
  }

  async function renderHelp(seq) {
    if (seq !== state.seq) return;
    content(`
      <div class="ow-card">
        <h2>С чего начать</h2>
        <p>Проверьте «Инфраструктуру» и «Настройки», затем откройте «Обзор». Красные сигналы показывают просрочки, свободные заявки и ошибки отчётов; нажмите на сигнал, чтобы перейти к нужному разделу.</p>
        <p class="ow-muted">Данные обновляются по кнопке «Обновить». Период на всех экранах задаётся в часовом поясе владельца.</p>
      </div>
      <div class="ow-sect-head"><h2>Роли и доступ</h2><small>Только суперпользователь</small></div>
      <div class="ow-list">
        <div class="ow-item"><div class="ow-item-main"><b>Сотрудники</b><small>Приглашение создаётся один раз. Ссылка закреплена за Telegram ID и действует 2 часа; приостановка и отзыв доступны в «Сотрудниках».</small></div></div>
        <div class="ow-item"><div class="ow-item-main"><b>Защита</b><small>Последнего владельца нельзя отозвать. Для отзыва роли с активной работой сначала перераспределите заказы.</small></div></div>
      </div>
      <div class="ow-sect-head"><h2>Отчёты и экспорт</h2><small>Серверный снимок</small></div>
      <div class="ow-list">
        <div class="ow-item"><div class="ow-item-main"><b>Форматы</b><small>XLSX, CSV ZIP, JSON и PDF. В CSV ZIP есть manifest.json, dictionary.json и README.txt с кодировкой и правилами чтения.</small></div></div>
        <div class="ow-item"><div class="ow-item-main"><b>Период</b><small>Указывайте даты включительно; сервер переводит их в интервал [from, to) в выбранном часовом поясе.</small></div></div>
      </div>
      <div class="ow-sect-head"><h2>Что означает «н/д»</h2><small>Нет данных ≠ ноль</small></div>
      <p class="ow-muted">Если знаменатель нулевой или выборки нет, показатель показывается как «н/д». Метрики с частичным покрытием помечены значком «частично»; это не ошибка расчёта.</p>
    `);
  }

  async function renderOverview(seq) {
    const data = await api.request(`/overview?${periodQuery()}`);
    if (seq !== state.seq) return;
    const obligations = data.obligations?.totals || {};
    const signals = (data.signals || [])
      .map(
        (signal) => `<div class="ow-signal ${esc(signal.type)}">
          <div class="ow-item-main"><b>${esc(signal.title)}</b><small>${esc(signal.text)}</small></div>
          ${signal.action === "operations"
            ? '<a class="ow-btn small" href="/admin">Открыть CRM</a>'
            : `<button class="ow-btn small ${signal.action === "finance" ? "gold" : ""}" data-ow="nav" data-v="${esc(signal.action)}">Подробнее</button>`}
        </div>`,
      )
      .join("");
    const finance = (data.finance?.metrics || []).slice(0, 8);
    const topRows = (data.obligations?.rows || []).slice(0, 8);
    content(`
      ${periodToolbar()}
      ${metricCards(data.metrics)}
      <div class="ow-sect-head"><h2>Центр внимания</h2><small>${data.counts?.alerts || 0} сигналов</small></div>
      <div class="ow-list">${signals || empty("Критических сигналов нет")}</div>
      <div class="ow-sect-head"><h2>Финансовый снимок</h2><small>${esc(data.finance?.quality?.note || "")}</small></div>
      <div class="ow-grid">${finance
        .map(
          (metric) => `<article class="ow-card ow-metric">
            <div class="ow-sub">${esc(metric.label)}</div><div class="ow-kpi">${metricValue(metric)}</div>
            <div class="ow-sub">${quality(metric.quality)}</div></article>`,
        )
        .join("")}</div>
      <div class="ow-grid two" style="margin-top:14px">
        <div class="ow-card"><h3>Входящие обязательства</h3><div class="ow-kpi">${money(obligations.incoming_rub)}</div><div class="ow-sub">Известные будущие поступления</div></div>
        <div class="ow-card"><h3>Исходящие обязательства</h3><div class="ow-kpi">${money(obligations.outgoing_rub)}</div><div class="ow-sub">Без даты: ${num(obligations.no_date)} · условные: ${num(obligations.conditional)}</div></div>
      </div>
      <div class="ow-sect-head"><h2>Ближайшие обязательства</h2><a class="ow-link" href="#" data-ow="nav" data-v="finance">Все финансы</a></div>
      ${table(topRows, [
        { label: "Тип", render: (row) => esc(row.type_label) },
        { label: "Источник", render: (row) => esc(row.source) },
        { label: "Остаток", num: true, render: (row) => money((row.outstanding_kopecks || 0) / 100) },
        { label: "Срок", render: (row) => row.due_at ? dateText(row.due_at) : "без даты" },
      ], "Обязательств нет")}
      <p class="ow-muted" style="margin-top:16px">Данные: ${dateText(data.as_of)}. ${esc(data.finance?.quality?.note || "")} Прогнозы и калькуляторы окупаемости отсутствуют.</p>
    `);
  }

  function chart(rows) {
    if (!rows || !rows.length) return empty("Нет дневных данных");
    const max = Math.max(1, ...rows.map((row) => Number(row.submitted || row.receipts_rub || row.value || 0)));
    return `<div class="ow-chart">${rows
      .map(
        (row) => `<i title="${esc(row.date)}: ${num(row.submitted || row.receipts_rub || row.value || 0)}"
          style="height:${Math.max(3, ((Number(row.submitted || row.receipts_rub || row.value || 0) / max) * 100))}%"></i>`,
      )
      .join("")}</div>`;
  }

  async function renderAnalytics(seq) {
    const data = await api.request(`/analytics/${state.tab}?${periodQuery()}`);
    if (seq !== state.seq) return;
    if (state.tab === "marketing") state.marketing = data;
    const tabs = `<div class="ow-tabs">${ANALYTICS_TABS.map(
      ([id, label]) => `<button class="ow-tab ${state.tab === id ? "active" : ""}" data-ow="analyticsTab" data-v="${id}">${label}</button>`,
    ).join("")}</div>`;
    let body = "";
    if (state.tab === "sales") {
      body = `${metricCards(data.metrics)}
        <div class="ow-sect-head"><h2>Когортная воронка</h2><small>Одна заявка — одна единица</small></div>
        ${funnel(data.funnel)}
        <div class="ow-sect-head"><h2>Динамика</h2><small>Заявки и первые оплаты</small></div>
        <div class="ow-card">${chart(data.daily)}</div>
        <div class="ow-sect-head"><h2>Детализация</h2><small>${num(data.pending)} ожидают предложения</small></div>
        ${table(data.daily, [
          { label: "Дата", key: "date" },
          { label: "Отправлено", key: "submitted", num: true },
          { label: "Оплачено", key: "paid", num: true },
        ])}`;
    } else if (state.tab === "marketing") {
      body = `<div class="ow-head-actions" style="justify-content:flex-start;margin-bottom:12px">
          <button class="ow-btn primary small" data-ow="campaignNew">Создать кампанию</button>
          <span class="ow-pill ${data.quality?.complete ? "ok" : "warn"}">${data.quality?.complete ? "импорт настроен" : "нет показов/кликов"}</span>
        </div>
        ${metricCards(data.metrics)}
        <div class="ow-sect-head"><h2>Воронка рекламы</h2><small>Переходы, люди и заказы — разные единицы; окно ${num(data.quality?.observation_days)} дн.</small></div>
        ${funnel(data.funnel)}
        ${table(data.rows, [
          { label: "Кампания", render: (row) => `<b>${esc(row.name)}</b><br><small>${esc(row.platform)} · ${esc(row.state)}</small>` },
          { label: "Показы", num: true, render: (row) => num(row.impressions) },
          { label: "Клики площадки", num: true, render: (row) => num(row.platform_clicks) },
          { label: "Переходы", num: true, render: (row) => num(row.tracked_clicks) },
          { label: "Запуски, люди", num: true, render: (row) => num(row.unique_starts) },
          { label: "Заявки, люди/шт", num: true, render: (row) => `${num(row.submitted_people)} / ${num(row.submitted)}` },
          { label: "Платящие люди", num: true, render: (row) => num(row.unique_payers) },
          { label: "Оплаты", num: true, render: (row) => num(row.paid_orders) },
          { label: "Когорта, люди", num: true, render: (row) => num(row.cohort_payers) },
          { label: "Запуск → оплата", num: true, render: (row) => pct(row.cohort_conversion) },
          { label: "CAC", num: true, render: (row) => money(row.cac_rub) },
          { label: "Расход", num: true, render: (row) => money(row.spend_rub) },
          { label: "ROAS факт", num: true, render: (row) => pct(row.gross_roas) },
          { label: "", render: (row) => `<button class="ow-btn small" data-ow="campaignOpen" data-v="${esc(row.id)}">Карточка</button>` },
        ], "Кампаний пока нет. Создайте первую кампанию.")}`;
    } else if (state.tab === "product") {
      const sub = PRODUCT_TABS.map(
        ([id, label]) => `<button class="ow-tab ${state.productTab === id ? "active" : ""}" data-ow="productTab" data-v="${id}">${label}</button>`,
      ).join("");
      let pane = "";
      if (state.productTab === "funnel") {
        pane = `<p class="ow-muted">У каждого шага собственный идентификатор. «Все обязательные шаги» засчитываются только при полном наборе с учётом категории.</p>
          ${funnel(data.funnel)}
          ${table(data.form_steps, [
            { label: "Шаг", render: (row) => `<code class="ow-code">${esc(row.step_id)}</code> ${esc(row.label)}` },
            { label: "Тип", render: (row) => row.optional ? "необязательный" : row.conditional ? "условный" : "обязательный" },
            { label: "Применимо", key: "applicable", num: true },
            { label: "Завершили", key: "value", num: true },
            { label: "Доля", render: (row) => pct(row.completion_rate), num: true },
          ], "Данных по шагам формы нет")}`;
      }
      else if (state.productTab === "buttons") {
        pane = table(data.buttons, [
          { label: "Действие", render: (row) => `<code class="ow-code">${esc(row.action_id)}</code>` },
          { label: "Старт", key: "started", num: true },
          { label: "Успех", key: "success", num: true },
          { label: "Ошибка", key: "failed", num: true },
          { label: "Уникальные", key: "unique_visitors", num: true },
          { label: "Доля ошибок", render: (row) => pct(row.failure_rate), num: true },
        ], "Нет событий кнопок");
      } else if (state.productTab === "paths") {
        pane = table(data.paths, [
          { label: "Откуда", render: (row) => `<code class="ow-code">${esc(row.from)}</code>` },
          { label: "Куда", render: (row) => `<code class="ow-code">${esc(row.to)}</code>` },
          { label: "Переходы", key: "count", num: true },
        ], "Нет данных о путях: экранные события ещё не поступали");
      } else if (state.productTab === "errors") {
        pane = table(data.errors, [
          { label: "Код", render: (row) => `<code class="ow-code">${esc(row.code)}</code>` },
          { label: "События", key: "count", num: true },
          { label: "Затронуто людей", key: "visitors", num: true },
        ], "Ошибок не зафиксировано");
      } else if (state.productTab === "time") {
        pane = `<div class="ow-grid">
          <div class="ow-card"><div class="ow-sub">Замеров производительности</div><div class="ow-kpi">${num(data.time.samples)}</div></div>
          <div class="ow-card"><div class="ow-sub">p50</div><div class="ow-kpi">${num(data.time.p50_ms)} мс</div></div>
          <div class="ow-card"><div class="ow-sub">p90</div><div class="ow-kpi">${num(data.time.p90_ms)} мс</div></div>
          <div class="ow-card"><div class="ow-sub">Замеров шагов</div><div class="ow-kpi">${num(data.time.form_samples)}</div></div>
        </div>
        ${table(data.time.form_steps, [
          { label: "Шаг", render: (row) => `<code class="ow-code">${esc(row.step_id)}</code> ${esc(row.label)}` },
          { label: "Замеров", key: "samples", num: true },
          { label: "p50", render: (row) => `${num(row.p50_ms)} мс`, num: true },
          { label: "p90", render: (row) => `${num(row.p90_ms)} мс`, num: true },
        ], "Длительность шагов ещё не накоплена")}`;
      } else if (state.productTab === "devices") {
        pane = table(data.devices, [
          { label: "Платформа", key: "platform" },
          { label: "События", key: "events", num: true },
          { label: "Люди", key: "visitors", num: true },
          { label: "Сессии", key: "sessions", num: true },
        ], "Устройство неизвестно: нет данных Mini App");
      } else if (state.productTab === "feedback") {
        pane = `<div class="ow-grid">
          <div class="ow-card"><div class="ow-sub">Отправлено опросов</div><div class="ow-kpi">${num(data.feedback.prompted)}</div></div>
          <div class="ow-card"><div class="ow-sub">Ответов</div><div class="ow-kpi">${num(data.feedback.answered)}</div></div>
          <div class="ow-card"><div class="ow-sub">CSAT</div><div class="ow-kpi">${pct(data.feedback.csat)}</div></div>
        </div>`;
      } else {
        pane = table(data.versions, [
          { label: "Версия", key: "version" },
          { label: "События", key: "events", num: true },
          { label: "Ошибки", key: "errors", num: true },
          { label: "Отправки CRM", key: "submitted", num: true },
          { label: "Люди", key: "visitors", num: true },
        ], "Версии интерфейса не зафиксированы");
      }
      body = `${metricCards([
        { label: "Событий телеметрии", value: data.quality?.event_count ?? null, unit: "count", quality: data.quality?.complete ? "complete" : "partial" },
        { label: "Попыток формы", value: data.funnel?.find((row) => row.id === "started")?.value ?? null, unit: "count", quality: "partial" },
        { label: "Заявок создано на сервере", value: data.funnel?.find((row) => row.id === "submitted")?.value ?? null, unit: "count", quality: "partial" },
        { label: "Ошибки действий", value: (data.errors || []).reduce((sum, row) => sum + row.count, 0), unit: "count", quality: "partial" },
      ])}
      <div class="ow-tabs ow-subtabs">${sub}</div>${pane}`;
    } else if (state.tab === "categories") {
      body = `${metricCards(data.metrics)}${table(data.rows, [
        { label: "Категория", key: "category" },
        { label: "Заявки", key: "applications", num: true },
        { label: "Оплачено", key: "paid_orders", num: true },
        { label: "Конверсия", render: (row) => pct(row.conversion), num: true },
        { label: "Поступления", render: (row) => money(row.receipts_rub), num: true },
        { label: "Маржа", render: (row) => money(row.margin_rub), num: true },
        { label: "Маржинальность", render: (row) => pct(row.margin_percent), num: true },
      ], "Категорий с заявками нет")}`;
    } else if (state.tab === "team") {
      body = `${metricCards(data.metrics)}${table(data.rows, [
        { label: "Менеджер", key: "name" },
        { label: "Заявки", key: "applications", num: true },
        { label: "Оплаты", key: "paid_orders", num: true },
        { label: "Завершено", key: "completed", num: true },
        { label: "Конверсия", render: (row) => pct(row.conversion), num: true },
        { label: "Поступления", render: (row) => money(row.receipts_rub), num: true },
        { label: "Сейчас", key: "active_now", num: true },
        { label: "Передачи ↗/↙", render: (row) => `${num(row.transfers_in)}/${num(row.transfers_out)}` },
      ], "Нет менеджеров с работой")}`;
    } else if (state.tab === "repeat") {
      body = `${metricCards(data.metrics)}`;
    } else if (state.tab === "seasonality") {
      body = `${metricCards(data.metrics)}<div class="ow-card">${chart(data.rows)}</div>
        ${table(data.rows, [
          { label: "Дата", key: "date" },
          { label: "Заявки", key: "applications", num: true },
          { label: "Оплаты", key: "paid_orders", num: true },
          { label: "Завершено", key: "completed", num: true },
          { label: "Поступления", render: (row) => money(row.receipts_rub), num: true },
        ])}`;
    }
    const note = String(data.quality?.note || data.quality?.definition || "").trim();
    const dataFrom = data.quality?.data_from ? `Сбор с ${dateText(data.quality.data_from)}.` : "";
    content(`${periodToolbar()}${tabs}${body}${note || dataFrom
      ? `<p class="ow-muted" style="margin-top:18px">${esc(note)}${note && dataFrom ? " " : ""}${esc(dataFrom)}</p>`
      : ""}`);
  }

  async function renderFinance(seq) {
    const query = periodQuery();
    const [summary, operations, obligations, managers, expenses] = await Promise.all([
      api.request(`/finance/summary?${query}`),
      api.request(`/finance/operations?${query}`),
      api.request("/finance/obligations"),
      api.request(`/finance/managers?${query}`),
      api.request("/finance/expenses"),
    ]);
    if (seq !== state.seq) return;
    state.finance = { summary, operations, obligations, managers, expenses };
    const ops = (operations.operations || []).filter(
      (row) => state.financeKind === "all" || row.type === state.financeKind,
    );
    const kindTabs = [
      ["all", "Все"],
      ["customer_receipt", "Поступления"],
      ["customer_refund", "Возвраты"],
      ["executor_payout", "Исполнителям"],
      ["manager_payout", "Менеджерам"],
      ["advertising_payment", "Реклама"],
      ["other_actual_expense", "Прочие"],
    ]
      .map(
        ([id, label]) => `<button class="ow-tab ${state.financeKind === id ? "active" : ""}" data-ow="financeKind" data-v="${id}">${label}</button>`,
      )
      .join("");
    const managerActions = (row) =>
      `<div class="ow-actions">
        <button class="ow-btn small" data-ow="accrualNew" data-v="${row.id}">Начислить</button>
        <button class="ow-btn small primary" data-ow="payoutNew" data-v="${row.id}">Выплатить</button>
      </div>`;
    content(`
      ${periodToolbar()}
      ${metricCards(summary.metrics, false)}
      <div class="ow-sect-head"><h2>Финансовый журнал</h2><span class="ow-pill">append-only факты</span></div>
      <div class="ow-tabs">${kindTabs}</div>
      ${table(ops, [
        { label: "Дата", render: (row) => dateText(row.actual_at) },
        { label: "Тип", render: (row) => esc(row.type_label) },
        { label: "Объект", render: (row) => `<b>${esc(row.title || "—")}</b><br><small class="ow-code">${esc(row.reference || "")}</small>` },
        { label: "Сумма", num: true, render: (row) => money(row.amount_rub) },
        { label: "Качество", render: (row) => quality(row.quality) },
      ], "Операций за период нет")}
      <div class="ow-sect-head"><h2>Расчётные листы менеджеров</h2><small>Ручные начисления</small></div>
      ${table(managers.rows, [
        { label: "Менеджер", key: "name" },
        { label: "Начислено", num: true, render: (row) => money(row.accrued_rub) },
        { label: "Выплачено", num: true, render: (row) => money(row.paid_rub) },
        { label: "Долг", num: true, render: (row) => money(row.outstanding_rub) },
        { label: "За период", num: true, render: (row) => `${money(row.period_accrued_rub)} / ${money(row.period_paid_rub)}` },
        { label: "", render: managerActions },
      ], "Нет менеджеров для начислений")}
      <div class="ow-sect-head"><h2>Обязательства</h2><small>Только известные суммы и сроки</small></div>
      ${table(obligations.rows, [
        { label: "Тип", render: (row) => esc(row.type_label) },
        { label: "Источник", render: (row) => esc(row.source) },
        { label: "Сумма", num: true, render: (row) => money(row.amount_kopecks / 100) },
        { label: "Оплачено", num: true, render: (row) => money(row.paid_kopecks / 100) },
        { label: "Остаток", num: true, render: (row) => money(row.outstanding_kopecks / 100) },
        { label: "Срок", render: (row) => row.due_at ? dateText(row.due_at) : "без даты" },
        { label: "Условие", render: (row) => `<span class="ow-pill ${row.condition === "conditional" ? "warn" : ""}">${esc(row.condition)}</span>` },
      ], "Обязательств нет")}
      <div class="ow-sect-head"><h2>Прочие фактические расходы</h2>
        <button class="ow-btn primary small" data-ow="expenseNew">Добавить расход</button></div>
      ${table(expenses.rows || [], [
        { label: "Название", key: "title" },
        { label: "Категория", key: "category" },
        { label: "Сумма", num: true, render: (row) => money((row.amount_kopecks || 0) / 100) },
        { label: "Состояние", key: "state" },
        { label: "Дата", render: (row) => dateText(row.actual_at) },
      ], "Прочих расходов нет")}
      <p class="ow-muted" style="margin-top:16px">${esc(summary.quality?.note || "")} Рекламный расход входит в ledger ровно один раз.</p>
    `);
  }

  async function renderStaff(seq) {
    const [invitations, staff, audit] = await Promise.all([
      api.request("/api/owner/invitations"),
      api.request("/api/owner/staff"),
      api.request("/api/owner/staff/audit"),
    ]);
    if (seq !== state.seq) return;
    state.staff = { invitations, staff, audit };
    const roles = { manager: "Менеджер", administrator: "Администратор", executor: "Исполнитель", superuser: "Суперпользователь" };
    const states = { active: "активен", suspended: "приостановлен", revoked: "отозван", created: "создано", claimed: "принято", approved: "подтверждено", expired: "истекло" };
    const accessButtons = (row) => {
      if (row.role === "superuser") return '<span class="ow-pill gold">защищён</span>';
      if (row.state === "active") {
        return `<button class="ow-btn small" data-ow="accessChange" data-v="${row.telegram_id}|${row.role}|suspend|${row.version}">Приостановить</button>
          <button class="ow-btn small danger" data-ow="accessChange" data-v="${row.telegram_id}|${row.role}|revoke|${row.version}">Отозвать</button>`;
      }
      if (row.state === "suspended") {
        return `<button class="ow-btn small" data-ow="accessChange" data-v="${row.telegram_id}|${row.role}|restore|${row.version}">Восстановить</button>
          <button class="ow-btn small danger" data-ow="accessChange" data-v="${row.telegram_id}|${row.role}|revoke|${row.version}">Отозвать</button>`;
      }
      return `<span class="ow-pill">${esc(states[row.state] || row.state)}</span>`;
    };
    content(`
      <div class="ow-head-actions" style="justify-content:flex-start;margin-bottom:14px">
        <button class="ow-btn primary" data-ow="staffInvite">Пригласить сотрудника</button>
        <span class="ow-pill ${invitations.invitations?.some((row) => row.state === "claimed") ? "warn" : ""}">
          ${invitations.invitations?.filter((row) => row.state === "claimed").length || 0} ожидают подтверждения
        </span>
      </div>
      <div class="ow-sect-head"><h2>Гранты и роли</h2><small>${staff.staff?.length || 0} записей</small></div>
      <div class="ow-list">${(staff.staff || [])
        .map(
          (row) => `<div class="ow-item">
            <div class="ow-item-main"><b>${esc(roles[row.role] || row.role)} · ${esc(row.telegram_id)}</b>
              <small>${esc(states[row.state] || row.state)} · открытых объектов ${num(row.active_work)} · версия ${num(row.version)} · назначил ${esc(row.issued_by)}</small></div>
            <div class="ow-actions">${accessButtons(row)}</div>
          </div>`,
        )
        .join("") || empty("Сотрудников пока нет")}</div>
      <div class="ow-sect-head"><h2>Приглашения</h2><small>Одноразовые токены</small></div>
      <div class="ow-list">${(invitations.invitations || [])
        .map(
          (row) => `<div class="ow-item">
            <div class="ow-item-main"><b>${esc(row.name)} · ${esc(roles[row.role] || row.role)}</b>
              <small>ID: ${esc(row.claimed_id || row.bound_id || "после принятия")} · ${esc(states[row.state] || row.state)} · до ${dateText(row.expires_at)}</small></div>
            ${row.state === "claimed" ? `<button class="ow-btn small primary" data-ow="inviteApprove" data-v="${esc(row.id)}">Подтвердить</button>` : ""}
          </div>`,
        )
        .join("") || empty("Приглашений пока нет")}</div>
      <div class="ow-sect-head"><h2>История доступа</h2><small>Только чтение</small></div>
      <div class="ow-list">${(audit.events || [])
        .map(
          (event) => `<div class="ow-item"><div class="ow-item-main"><b>${esc(event.action)} · ${esc(roles[event.role] || event.role)}</b>
            <small>${esc(event.subject_id || "—")} · ${dateText(event.occurred_at)} · актор ${esc(event.actor_id)}</small>
            <p class="ow-muted">${esc(event.reason)}</p></div></div>`,
        )
        .join("") || empty("Действий пока нет")}</div>
      <p class="ow-muted" style="margin-top:16px">Последнего владельца нельзя отозвать. Отзыв роли с активной работой требует предварительного перераспределения.</p>
    `);
  }

  async function renderMessages(seq) {
    const data = await api.request("/messages");
    if (seq !== state.seq) return;
    state.messages = data;
    const managers = data.managers || [];
    const rows = (data.messages || [])
      .map((row) => {
        const incoming = row.sender !== "owner";
        return `<div class="ow-item" style="border-left:3px solid ${incoming ? "var(--gold)" : "var(--blue)"}">
          <div class="ow-item-main"><b>${incoming ? "Администратор" : "Вы"} · ${dateText(row.time)}</b>
            <p style="margin:5px 0">${esc(row.text)}</p>
            ${row.row ? `<small>Заявка: ${esc(row.row)}</small>` : ""}</div>
          ${incoming && !row.read ? `<button class="ow-btn small" data-ow="messageRead" data-v="${esc(row.id)}">Прочитано</button>` : ""}
        </div>`;
      })
      .join("");
    content(`
      <div class="ow-split">
        <div>
          <div class="ow-sect-head"><h2>Диалог</h2><small>${data.unread || 0} непрочитанных</small></div>
          <div class="ow-list">${rows || empty("Сообщений пока нет")}</div>
        </div>
        <div class="ow-card">
          <h3>Новое сообщение</h3>
          <form class="ow-form" id="owMessageForm" style="grid-template-columns:1fr">
            <label>Получатель<select class="ow-select" id="owMessageTo">
              <option value="administrator">Администратор</option>
              <option value="manager">Менеджер</option>
            </select></label>
            <label class="full">Менеджер<select class="ow-select" id="owMessageManager">
              <option value="">Выберите при отправке менеджеру</option>
              ${managers.map((row) => `<option value="${row.id}">${esc(row.name)}</option>`).join("")}
            </select></label>
            <label class="full">Заявка, если есть<input class="ow-input" id="owMessageRow" maxlength="80" placeholder="ID или пусто"></label>
            <label class="full">Текст<textarea class="ow-textarea" id="owMessageText" required maxlength="4000" rows="5"></textarea></label>
            <button class="ow-btn primary" type="button" data-ow="messageSend">Отправить</button>
          </form>
          <p class="ow-muted">Сообщение администратору попадает в рабочий диалог. Прочтение не закрывает задачу.</p>
        </div>
      </div>
    `);
  }

  async function renderReports(seq) {
    const [data, templates] = await Promise.all([
      api.request("/reports"),
      api.request("/report-templates"),
    ]);
    if (seq !== state.seq) return;
    state.reports = { data, templates };
    const labels = { queued: "в очереди", running: "формируется", ready: "готов", failed: "ошибка", cancelled: "отменён", expired: "истёк" };
    const actions = (row) => {
      if (row.state === "ready") {
        return `<button class="ow-btn small primary" data-ow="reportDownload" data-v="${row.id}">Скачать</button>
          <button class="ow-btn small" data-ow="reportPreview" data-v="${row.id}">Открыть</button>
          <button class="ow-btn small" data-ow="reportRetry" data-v="${row.id}">Повторить</button>`;
      }
      if (row.state === "failed" || row.state === "expired" || row.state === "cancelled") {
        return `<button class="ow-btn small" data-ow="reportRetry" data-v="${row.id}">Сформировать заново</button>`;
      }
      return `<button class="ow-btn small danger" data-ow="reportCancel" data-v="${row.id}">Отменить</button>`;
    };
    content(`
      <div class="ow-head-actions" style="justify-content:flex-start;margin-bottom:14px">
        <button class="ow-btn primary" data-ow="reportNew">Сформировать отчёт</button>
        <span class="ow-pill">XLSX · CSV ZIP · JSON · PDF</span>
      </div>
      <div class="ow-sect-head"><h2>История отчётов</h2><small>${data.reports?.length || 0}</small></div>
      <div class="ow-list">${(data.reports || [])
        .map(
          (row) => `<div class="ow-item">
            <div class="ow-item-main"><b>${esc(row.name)} · ${esc(row.format.toUpperCase())}</b>
              <small>${esc(labels[row.state] || row.state)} · ${dateText(row.requested_at)} · ${row.bytes ? num(Math.round(row.bytes / 1024)) + " КБ" : ""}</small>
              ${row.state === "running" ? `<div class="ow-progress" style="margin-top:6px"><i style="width:${row.progress || 30}%"></i></div>` : ""}
              ${row.safe_error ? `<p class="ow-muted">${esc(row.safe_error)}</p>` : ""}
              ${row.params?.from ? `<small>${esc(row.params.from)} — ${esc(row.params.to)} · ${esc(row.params.timezone)}</small>` : ""}
            </div>
            <div class="ow-actions">${actions(row)}</div>
          </div>`,
        )
        .join("") || empty("Отчётов пока нет")}</div>
      <div class="ow-sect-head"><h2>Шаблоны</h2><small>Параметры, не снимок денег</small></div>
      <div class="ow-list">${(templates.templates || [])
        .map(
          (row) => `<div class="ow-item"><div class="ow-item-main"><b>${esc(row.name)}</b>
            <small>${esc(row.params?.sections?.join(", ") || "все разделы")} · ${esc(row.params?.format || "xlsx")}</small></div>
            <button class="ow-btn small" data-ow="templateApply" data-v="${esc(row.id)}">Применить</button></div>`,
        )
        .join("") || empty("Сохранённых шаблонов нет")}</div>
      <p class="ow-muted" style="margin-top:16px">PDF и XLSX формируются сервером. Ссылка на скачивание проверяет роль владельца и срок хранения.</p>
    `);
  }

  async function renderAudit(seq) {
    const data = await api.request(`/audit?limit=500&kind=${encodeURIComponent(state.auditKind)}`);
    if (seq !== state.seq) return;
    const tabs = [
      ["all", "Все"], ["owner", "Владелец"], ["settings", "Настройки"],
      ["staff", "Доступ"], ["operations", "Операции"],
    ]
      .map(
        ([id, label]) => `<button class="ow-tab ${state.auditKind === id ? "active" : ""}" data-ow="auditKind" data-v="${id}">${label}</button>`,
      )
      .join("");
    content(`
      <div class="ow-tabs">${tabs}</div>
      ${table(data.events, [
        { label: "Время", render: (row) => dateText(row.occurred_at) },
        { label: "Вид", render: (row) => `<span class="ow-pill">${esc(row.kind)}</span>` },
        { label: "Действие", render: (row) => `<b>${esc(row.action)}</b>` },
        { label: "Объект", render: (row) => `${esc(row.entity_type || "")}<br><small class="ow-code">${esc(row.entity_id || "")}</small>` },
        { label: "Актор", key: "actor_id" },
        { label: "Результат", render: (row) => `<span class="ow-pill ${row.result === "failed" ? "bad" : "ok"}">${esc(row.result || "—")}</span>` },
        { label: "", render: (row) => row.kind === "owner" ? `<button class="ow-btn small" data-ow="auditOpen" data-v="${esc(row.event_id)}">Детали</button>` : "" },
      ], "Событий аудита нет")}
      <p class="ow-muted" style="margin-top:16px">Журнал только для чтения; приложение не предоставляет update/delete.</p>
    `);
  }

  async function renderSystem(seq) {
    const [health, backups, jobs, quarantine] = await Promise.allSettled([
      api.request("/system/health"),
      api.request("/system/backups"),
      api.request("/system/ufs/jobs"),
      api.request("/system/ufs/quarantine"),
    ]);
    if (seq !== state.seq) return;
    const healthData = health.status === "fulfilled" ? health.value : { items: [], overall: "unknown" };
    const backupData = backups.status === "fulfilled" ? backups.value : { backups: [] };
    state.system = { health: healthData, backups: backupData, jobs, quarantine };
    const statusPill = (status) => {
      const cls = status === "healthy" || status === "ok" ? "ok" : status === "degraded" ? "warn" : status === "unavailable" ? "bad" : "";
      return `<span class="ow-pill ${cls}">${esc(status)}</span>`;
    };
    const ufsHealth = (healthData.items || []).find((row) => row.name === "File Service");
    const ufsUsesHealth = ufsHealth?.status === "healthy";
    const ufsDisabled = jobs.status !== "fulfilled" && ufsHealth?.status === "unknown";
    const ufsJobs = jobs.status === "fulfilled" ? jobs.value : null;
    const rows = ufsJobs?.jobs || ufsJobs?.items || (Array.isArray(ufsJobs) ? ufsJobs : []);
    const quarantineRows = quarantine.status === "fulfilled"
      ? (quarantine.value?.files || quarantine.value?.items || (Array.isArray(quarantine.value) ? quarantine.value : []))
      : [];
    content(`
      <div class="ow-grid two">
        <div class="ow-card"><h3>Общее состояние</h3><div class="ow-kpi">${statusPill(healthData.overall)}</div><div class="ow-sub">${dateText(healthData.as_of)}</div></div>
        <div class="ow-card"><h3>Последняя копия</h3><div class="ow-kpi">${backupData.backups?.[0] ? dateText(backupData.backups[0].created_at) : "—"}</div>
          <div class="ow-sub">Проверка: ${esc(backupData.backups?.[0]?.verify_state || "not_checked")}</div></div>
      </div>
      <div class="ow-sect-head"><h2>Health</h2><small>unknown не равен healthy</small></div>
      ${table(healthData.items, [
        { label: "Сервис", key: "name" },
        { label: "Состояние", render: (row) => statusPill(row.status) },
        { label: "Детали", render: (row) => esc(row.detail || "—") },
        { label: "Измерено", render: (row) => dateText(row.measured_at) },
      ], "Нет health-данных")}
      <div class="ow-sect-head"><h2>File Service</h2><small>${jobs.status === "fulfilled" || ufsUsesHealth ? "доступен" : ufsDisabled ? "выключен в настройках" : "недоступен"}</small></div>
      ${jobs.status === "fulfilled"
        ? table(rows, [
            { label: "Job", render: (row) => `<code class="ow-code">${esc(row.id || row.job_id || row)}</code>` },
            { label: "Состояние", render: (row) => esc(row.state || row.status || "—") },
            { label: "Объект", render: (row) => esc(row.file_id || row.object_id || "—") },
            { label: "", render: (row) => `<button class="ow-btn small" data-ow="ufsRetry" data-v="${esc(row.id || row.job_id || row)}">Повторить</button>` },
          ], "Очередь UFS пуста")
        : ufsDisabled
          ? `<div class="ow-info"><b>Файловый сервис отключён</b><small>${esc(ufsHealth.detail || "UFS выключен в настройках")}. Новые файлы не отправляются в UFS, но CRM, переписка и отчёты продолжают работать. Для включения администратор запускает UFS и задаёт UFS_ENABLED=1, UFS_BASE_URL и UFS_INTERNAL_AUTH_KEY.</small></div>`
          : `<div class="ow-error">${esc(jobs.reason?.message || "Файловый сервис недоступен")}</div>`}
      ${quarantineRows.length
        ? table(quarantineRows, [
            { label: "Файл", render: (row) => esc(row.file_id || row.id || "—") },
            { label: "Состояние", render: (row) => esc(row.security_state || row.state || "—") },
            { label: "", render: (row) => `<button class="ow-btn small" data-ow="ufsRescan" data-v="${esc(row.file_id || row.id || "")}">Пересканировать</button>` },
          ])
        : ""}
      <div class="ow-sect-head"><h2>Резервные копии</h2>
        <button class="ow-btn primary small" data-ow="backupNew">Создать копию</button>
        <button class="ow-btn small" data-ow="backupUpload">Загрузить архив</button>
        <button class="ow-btn small" data-ow="backupRefresh">Обновить</button></div>
      ${backupData.stale ? '<p class="ow-error">Статусы резервирования устарели. Дождитесь обновления.</p>' : ''}
      <p class="ow-muted">Копии создаются каждые 6 часов. Скачиваемый архив содержит базы, данные приложения и секретные настройки. Документы и образы сервисов хранятся отдельно в зашифрованном хранилище. Сохраните архив в защищённом месте. Загрузить можно ранее скачанную копию, которая ещё хранится на сервере. Максимум 24 МиБ.</p>
      <p>Резерв восстановлен из ${esc(backupData.standby?.snapshot || '—')}. ${backupData.standby?.manual_hold ? 'Автообновление приостановлено после ручного восстановления.' : 'Автообновление включено.'}</p>
      ${backupData.standby?.manual_hold ? '<button class="ow-btn" data-ow="backupResume">Возобновить обновление резерва</button>' : ''}
      ${table(backupData.backups, [
        { label: "Копия", render: (row) => `<code class="ow-code">${esc(row.id)}</code>` },
        { label: "Создана", render: (row) => dateText(row.created_at) },
        { label: "Действия", render: (row) => `
          <button class="ow-btn small" data-ow="backupVerify" data-v="${esc(row.id)}">Проверить</button>
          <button class="ow-btn small" data-ow="backupExport" data-v="${esc(row.id)}">Подготовить скачивание</button>
          <button class="ow-btn small" data-ow="backupRestore" data-v="${esc(row.id)}">Восстановить на резерве</button>` },
      ], "Копии ещё не опубликованы")}
      <h3>Операции</h3>
      ${table(backupData.jobs || [], [
        { label: "Операция", render: row => esc(({create:'Создание',verify:'Проверка',export:'Скачивание',import:'Загрузка',restore:'Восстановление',resume:'Возобновление'})[row.action] || row.action) },
        { label: "Состояние", render: row => esc(({queued:'В очереди',running:'Выполняется',waiting:'Ожидание резерва',ready:'Готово',failed:'Ошибка'})[row.state] || row.state) },
        { label: "Результат", render: row => esc(row.error || row.snapshot || '') },
        { label: "", render: row => row.action === 'export' && row.state === 'ready' ? `<button class="ow-btn small" data-ow="backupDownload" data-v="${esc(row.id)}">Скачать архив</button>` : '' },
      ], "Операций пока нет")}

    `);
  }

  function surveyQuery(includePage = true) {
    const query = new URLSearchParams();
    if (state.surveyVersion) query.set("version", state.surveyVersion);
    if (includePage && state.surveyPage) query.set("page", state.surveyPage);
    return query.size ? `?${query}` : "";
  }

  function surveyEditor() {
    return {
      question: val("owSurveyQuestion").trim(),
      options: val("owSurveyOptions").split("\n").map(item => item.trim()).filter(Boolean),
      enabled: val("owSurveyEnabled") === "true",
      expected_version: state.surveyEditingVersion,
    };
  }

  function surveyValidation(survey) {
    if (!survey.question || survey.question.length > 250) return "Введите вопрос от 1 до 250 символов";
    if (!survey.options.length || survey.options.length > 8) return "Добавьте от 1 до 8 вариантов ответа";
    if (survey.options.some(option => option.length > 100)) return "Вариант ответа должен содержать до 100 символов";
    const normalized = survey.options.map(option => option.toLocaleLowerCase("ru"));
    if (new Set(normalized).size !== normalized.length) return "Варианты ответа должны отличаться";
    if (normalized.includes("другое")) return "Вариант «Другое» добавляется автоматически";
    return "";
  }

  async function renderSurvey(seq) {
    const data = await api.request(`/api/owner/survey${surveyQuery()}`);
    if (seq !== state.seq) return;
    const survey = state.surveyDraft || data.survey;
    state.surveyEditingVersion = survey.expected_version || survey.id;
    const report = data.report;
    state.surveyPage = report.page || 0;
    const versions = data.versions || [];
    content(`
      <div class="ow-card ow-form">
        <label class="full">Вопрос<input class="ow-input" id="owSurveyQuestion" maxlength="250" value="${esc(survey.question)}"></label>
        <label class="full">Варианты ответа, каждый с новой строки<textarea class="ow-textarea" id="owSurveyOptions" rows="6">${esc(survey.options.join("\n"))}</textarea></label>
        <p class="ow-muted">От 1 до 8 вариантов, до 100 символов каждый. «Другое» с полем ответа добавляется автоматически. Опрос показывается новым заказчикам после первого /start. Изменения применяются к следующим показам, история ответов сохраняется.</p>
        <label>Показывать новым заказчикам<select class="ow-select" id="owSurveyEnabled"><option value="true" ${survey.enabled ? "selected" : ""}>Да</option><option value="false" ${!survey.enabled ? "selected" : ""}>Нет</option></select></label>
        <p class="ow-muted">Заказчики, которые уже получили опрос, могут завершить его после отключения.</p>
        <div class="ow-actions"><button class="ow-btn" data-ow="surveyPreview">Предпросмотр</button>
          <button class="ow-btn primary" data-ow="surveySave">Сохранить</button>
          <button class="ow-btn" data-ow="surveyReload">Загрузить сохранённый опрос</button></div>
      </div>
      <div class="ow-sect-head"><h2>Ответы заказчиков</h2>
        <button class="ow-btn" data-ow="surveyExport">Выгрузить CSV</button></div>
      <div class="ow-toolbar"><label>Версия опроса<select class="ow-select" id="owSurveyVersion">
        <option value="">Все версии</option>
        ${versions.map(version => `<option value="${esc(version.id)}" ${state.surveyVersion === version.id ? "selected" : ""}>${esc(version.id === "initial" ? "Первоначальная" : dateText(version.created_at))} · ${esc(version.question)}</option>`).join("")}
      </select></label><button class="ow-btn" data-ow="surveyFilter">Показать</button></div>
      <p>Показан ${num(report.shown)} · ответили ${num(report.answered)} · без ответа ${num(report.shown - report.answered)} · отклик ${report.shown ? Math.round(report.answered / report.shown * 100) : 0}%</p>
      ${table(report.groups, [
        {label: "Вопрос", render: row => esc(row.question || "—")},
        {label: "Версия", render: row => esc(row.version.slice(0, 8))},
        {label: "Ответ", render: row => esc(row.answer || "—")},
        {label: "Количество", key: "count"},
      ])}
      ${table(report.answers, [
        {label: "Дата", render: row => dateText(row.answered_at)},
        {label: "Telegram ID", key: "user_id"},
        {label: "Вопрос", render: row => esc(row.question || "—")},
        {label: "Ответ", render: row => esc(row.answer || "—")},
        {label: "Другой источник", render: row => esc(row.other || "—")},
      ])}
      <div class="ow-actions">
        <button class="ow-btn" data-ow="surveyPage" data-v="${state.surveyPage - 1}" ${!state.surveyPage ? "disabled" : ""}>Назад</button>
        <span>${state.surveyPage + 1} / ${report.pages || 1}</span>
        <button class="ow-btn" data-ow="surveyPage" data-v="${state.surveyPage + 1}" ${state.surveyPage + 1 >= (report.pages || 1) ? "disabled" : ""}>Далее</button>
      </div>
    `);
  }

  async function renderSettings(seq) {
    const data = await api.request("/settings");
    if (seq !== state.seq) return;
    state.settings = data;
    const values = data.values || {};
    const labels = data.labels || {};
    const rows = Object.keys(labels).map((key) => {
      const value = values[key];
      const display = typeof value === "boolean"
        ? `<span class="ow-pill ${value ? "ok" : ""}">${value ? "включено" : "выключено"}</span>`
        : `<b>${esc(value)}</b>`;
      return { key, label: labels[key], display };
    });
    content(`
      <div class="ow-toolbar"><span class="ow-pill gold">версия ${data.version}</span>
        <span class="ow-muted">Критические изменения требуют причины и аудита</span></div>
      ${table(rows, [
        { label: "Политика", render: (row) => `<b>${esc(row.label)}</b><br><small class="ow-code">${esc(row.key)}</small>` },
        { label: "Текущее значение", render: (row) => row.display },
        { label: "", render: (row) => `<button class="ow-btn small" data-ow="settingEdit" data-v="${esc(row.key)}">Изменить</button>` },
      ])}
      <div class="ow-sect-head"><h2>История настроек</h2><small>Версии и причины</small></div>
      ${table(data.audit, [
        { label: "Время", render: (row) => dateText(row.occurred_at) },
        { label: "Ключ", key: "key" },
        { label: "Было", render: (row) => esc(row.before) },
        { label: "Стало", render: (row) => esc(row.after) },
        { label: "Причина", key: "reason" },
      ], "Изменений нет")}
      <p class="ow-muted" style="margin-top:16px">Нет настроек смен, модели атрибуции, финансового согласования и калькулятора окупаемости. Секреты в UI не хранятся.</p>
    `);
  }

  const dialogNode = () => $("#ownerDialog");
  function openDialog(title, body, footer) {
    const dialog = dialogNode();
    dialog.innerHTML = `<div class="ow-dlg-head"><h2>${esc(title)}</h2>
      <button class="ow-btn small ghost" data-ow="closeDlg" aria-label="Закрыть">×</button></div>
      <div class="ow-dlg-body">${body}</div><div class="ow-dlg-foot">${footer}</div>`;
    if (!dialog.open) dialog.showModal();
  }
  function closeDialog() {
    const dialog = dialogNode();
    if (dialog.open) dialog.close();
    dialog.innerHTML = "";
    if (reportPreviewUrl) {
      const url = reportPreviewUrl;
      reportPreviewUrl = "";
      setTimeout(() => URL.revokeObjectURL(url), 300000);
    }
    reportPreviewBlob = null;
    reportPreviewName = "";
  }

  function openReportPreview(row, blob, saved, filename) {
    if (!row || !blob) throw new Error("Файл отчёта недоступен");
    if (reportPreviewUrl) URL.revokeObjectURL(reportPreviewUrl);
    reportPreviewUrl = URL.createObjectURL(blob);
    reportPreviewBlob = blob;
    reportPreviewName = filename || reportFileName(row);
    const format = String(row.format || "").toLowerCase();
    const canPreviewText = format === "json";
    const canPreviewPdf = format === "pdf";
    const canOpen = canPreviewText || canPreviewPdf;
    let preview = "";
    if (canPreviewPdf) {
      preview = `<iframe class="ow-report-frame" src="${reportPreviewUrl}" title="PDF отчёта ${esc(row.name || "")}"></iframe>`;
    } else if (canPreviewText) {
      preview = '<pre class="ow-report-text" id="owReportPreviewText">Загрузка содержимого…</pre>';
      blob.text()
        .then((text) => {
          const node = $("#owReportPreviewText");
          if (node) node.textContent = text.slice(0, 250000);
        })
        .catch(() => {
          const node = $("#owReportPreviewText");
          if (node) node.textContent = "Не удалось показать текстовое содержимое.";
        });
    } else if (format === "csv") {
      preview = `<div class="ow-info"><b>CSV поставляется архивом</b><small>Внутри ZIP находятся CSV, manifest.json, dictionary.json и README.txt. Распакуйте архив и откройте CSV в таблице.</small></div>`;
    } else {
      preview = `<div class="ow-info"><b>Встроенного просмотра XLSX нет</b><small>Откройте скачанный файл в Excel, LibreOffice или другом табличном редакторе. Скачивание уже запущено.</small></div>`;
    }
    const savedNote = saved
      ? `<div class="ow-info"><b>Скачивание запущено</b><small>Файл ${esc(reportPreviewName)} (${fileSize(blob.size)}) передан браузеру. В Telegram на компьютере он обычно появляется в «Загрузках», на телефоне — в списке файлов Telegram или браузера. Если файл не появился, нажмите «Скачать ещё раз».</small></div>`
      : "";
    openDialog(
      saved ? "Отчёт скачан" : "Просмотр отчёта",
      `<div class="ow-report-preview">
        ${savedNote}
        <div class="ow-report-meta">
          <span class="ow-pill ok">${esc(reportPreviewName)}</span>
          <span class="ow-pill">${esc(String(row.format || "файл").toUpperCase())}</span>
          <span class="ow-pill">${fileSize(blob.size)}</span>
        </div>
        ${preview}
        <p class="ow-report-note">${
          canPreviewPdf
            ? "PDF открыт ниже. Его можно проверить перед повторным скачиванием."
            : "Ссылка на скачивание проверяет роль владельца и срок хранения отчёта."
        }</p>
      </div>`,
      `${canOpen ? `<a class="ow-btn" href="${reportPreviewUrl}" target="_blank" rel="noopener">Открыть в браузере</a>` : ""}
       <button class="ow-btn" data-ow="reportSaveAgain">Скачать ещё раз</button>
       <button class="ow-btn primary" data-ow="closeDlg">Закрыть</button>`,
    );
  }

  const val = (id) => ($("#" + id)?.value || "").trim();
  const numVal = (id) => {
    const raw = val(id);
    return raw === "" ? null : Number(raw);
  };
  const todayValue = () => today();

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("Ссылка скопирована");
    } catch {
      const node = document.createElement("textarea");
      node.value = text;
      document.body.append(node);
      node.select();
      document.execCommand("copy");
      node.remove();
      toast("Ссылка скопирована");
    }
  }

  function campaignForm(campaign = null) {
    const current = campaign || {};
    openDialog(
      campaign ? "Кампания" : "Новая кампания",
      `<form class="ow-form" id="owCampaignForm">
        <label class="full">Название<input class="ow-input" id="owCampaignName" required maxlength="120" value="${esc(current.name || "")}"></label>
        <label>Площадка<select class="ow-select" id="owCampaignPlatform">${(state.boot?.platforms || ["Другое"]).map((platform) => `<option ${platform === current.platform ? "selected" : ""}>${esc(platform)}</option>`).join("")}</select></label>
        <label>Канал / размещение<input class="ow-input" id="owCampaignChannel" maxlength="120" value="${esc(current.channel || "")}"></label>
        <label>Начало<input class="ow-input" type="date" id="owCampaignStart" value="${esc(current.starts_on || "")}"></label>
        <label>Конец<input class="ow-input" type="date" id="owCampaignEnd" value="${esc(current.ends_on || "")}"></label>
        <label>Плановый бюджет, ₽<input class="ow-input" type="number" min="0" step="0.01" id="owCampaignBudget" value="${current.budget_kopecks ? current.budget_kopecks / 100 : ""}"></label>
        <label>Состояние<select class="ow-select" id="owCampaignState">${["draft", "active", "paused", "ended", "archived"].map((status) => `<option ${status === (current.state || "draft") ? "selected" : ""}>${status}</option>`).join("")}</select></label>
        <label class="full">Описание<textarea class="ow-textarea" id="owCampaignDescription" maxlength="1000">${esc(current.description || "")}</textarea></label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="campaignSave" data-v="${esc(campaign?.id || "")}" data-version="${esc(campaign?.version || "")}">Сохранить</button>`,
    );
  }

  async function campaignCard(id) {
    const data = await api.request("/campaigns");
    const campaign = (data.campaigns || []).find((row) => row.id === id);
    if (!campaign) throw new Error("Кампания не найдена");
    const links = (campaign.links || [])
      .map(
        (link) => `<div class="ow-item"><div class="ow-item-main"><b>${esc(link.label)} · ${esc(link.mode)}</b>
          <div class="ow-code">${esc(link.url)}</div><small>${esc(link.state)} · до ${esc(link.valid_until || "бессрочно")}</small></div>
          <div class="ow-actions"><button class="ow-btn small" data-ow="copy" data-v="${esc(link.url)}">Копировать</button>
          ${link.state === "active" ? `<button class="ow-btn small danger" data-ow="linkDisable" data-v="${esc(link.id)}">Отключить</button>` : ""}</div></div>`,
      )
      .join("");
    openDialog(
      campaign.name,
      `<div class="ow-grid two" style="margin-bottom:12px">
        <div class="ow-card"><div class="ow-sub">Площадка</div><div class="ow-kpi" style="font-size:18px">${esc(campaign.platform)}</div><div class="ow-sub">${esc(campaign.state)}</div></div>
        <div class="ow-card"><div class="ow-sub">Прямая ссылка</div><div class="ow-code">${esc(campaign.direct_url || "бот не настроен")}</div>
          <button class="ow-btn small" data-ow="copy" data-v="${esc(campaign.direct_url || "")}">Копировать</button></div>
      </div>
      <div class="ow-head-actions" style="justify-content:flex-start;margin-bottom:12px">
        <button class="ow-btn primary small" data-ow="linkNew" data-v="${esc(campaign.id)}">Новая ссылка</button>
        <button class="ow-btn small" data-ow="importNew" data-v="${esc(campaign.id)}">Импорт показов</button>
        <button class="ow-btn small" data-ow="campaignState" data-v="${esc(campaign.id)}|active|${esc(campaign.version)}">Включить</button>
        <button class="ow-btn small" data-ow="campaignState" data-v="${esc(campaign.id)}|paused|${esc(campaign.version)}">Пауза</button>
        <button class="ow-btn small danger" data-ow="campaignState" data-v="${esc(campaign.id)}|archived|${esc(campaign.version)}">Архив</button>
        <button class="ow-btn small" data-ow="campaignNewEdit" data-v="${esc(campaign.id)}">Редактировать</button>
      </div>
      <div class="ow-list">${links || empty("У кампании пока нет ссылок")}</div>
      <p class="ow-muted">Импорт показов и расхода идемпотентен по external key. Бюджет не считается фактическим расходом.</p>`,
      `<button class="ow-btn" data-ow="closeDlg">Закрыть</button>`,
    );
    state.currentCampaign = campaign;
  }

  function accrualForm(managerId) {
    const managers = state.finance?.managers?.rows || [];
    openDialog(
      "Ручное начисление менеджеру",
      `<form class="ow-form">
        <label>Менеджер<select class="ow-select" id="owAccrualManager">${managers.map((row) => `<option value="${row.id}" ${String(row.id) === String(managerId) ? "selected" : ""}>${esc(row.name)}</option>`).join("")}</select></label>
        <label>Сумма, ₽<input class="ow-input" id="owAccrualAmount" type="number" min="0.01" step="0.01" required></label>
        <label>Период с<input class="ow-input" id="owAccrualFrom" type="date" value="${todayValue()}" required></label>
        <label>Период по<input class="ow-input" id="owAccrualTo" type="date" value="${todayValue()}" required></label>
        <label>Срок выплаты<input class="ow-input" id="owAccrualDue" type="date"></label>
        <label>Заказ / этап<input class="ow-input" id="owAccrualOrder" maxlength="80" placeholder="ID заказа, если есть"></label>
        <label class="full">Основание<textarea class="ow-textarea" id="owAccrualReason" required maxlength="500"></textarea></label>
        <label class="full">Ключ идемпотентности<input class="ow-input" id="owAccrualKey" maxlength="160" placeholder="необязательно"></label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="accrualSave">Начислить</button>`,
    );
  }

  function payoutForm(managerId) {
    const rows = (state.finance?.obligations?.rows || []).filter(
      (row) => row.type === "manager_payable" && String(row.manager_id) === String(managerId),
    );
    if (!rows.length) {
      toast("У менеджера нет непогашенных начислений", true);
      return;
    }
    openDialog(
      "Фактическая выплата менеджеру",
      `<form class="ow-form">
        <label class="full">Начисление<select class="ow-select" id="owPayoutAccrual">${rows.map((row) => {
          const accrualId = String(row.id).replace("manager:", "");
          return `<option value="${esc(accrualId)}" data-amount="${row.outstanding_kopecks / 100}">${esc(row.source)} · остаток ${money(row.outstanding_kopecks / 100)}</option>`;
        }).join("")}</select></label>
        <label>Сумма, ₽<input class="ow-input" id="owPayoutAmount" type="number" min="0.01" step="0.01" required></label>
        <label>Фактическая дата<input class="ow-input" id="owPayoutDate" type="date" value="${todayValue()}" required></label>
        <label>Внешний референс<input class="ow-input" id="owPayoutRef" maxlength="160"></label>
        <label>Документ / комментарий<input class="ow-input" id="owPayoutEvidence" maxlength="500"></label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="payoutSave" data-v="${managerId}">Подтвердить перевод</button>`,
    );
    const select = $("#owPayoutAccrual");
    if (select) {
      const setAmount = () => ($("#owPayoutAmount").value = select.selectedOptions[0]?.dataset.amount || "");
      select.addEventListener("change", setAmount);
      setAmount();
    }
  }

  function expenseForm() {
    openDialog(
      "Прочий фактический расход",
      `<form class="ow-form">
        <label class="full">Название<input class="ow-input" id="owExpenseTitle" required maxlength="120"></label>
        <label>Категория<select class="ow-select" id="owExpenseCategory">${["Реклама", "Инфраструктура", "Комиссии", "Налоги", "Проверки", "Прочее"].map((value) => `<option>${value}</option>`).join("")}</select></label>
        <label>Сумма, ₽<input class="ow-input" id="owExpenseAmount" type="number" min="0.01" step="0.01" required></label>
        <label>Дата<input class="ow-input" id="owExpenseDate" type="date" value="${todayValue()}" required></label>
        <label>Состояние<select class="ow-select" id="owExpenseState"><option value="paid">Оплачено</option><option value="accrued">Начислено</option><option value="planned">План</option></select></label>
        <label class="full">Комментарий<textarea class="ow-textarea" id="owExpenseNote" maxlength="1000"></textarea></label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="expenseSave">Сохранить</button>`,
    );
  }

  function linkForm(campaignId) {
    openDialog(
      "Новая рекламная ссылка",
      `<form class="ow-form">
        <label class="full">Название / размещение<input class="ow-input" id="owLinkLabel" maxlength="120"></label>
        <label>Режим<select class="ow-select" id="owLinkMode"><option value="redirect">Отслеживаемый redirect</option><option value="direct">Прямая t.me ссылка</option></select></label>
        <label>Действует до<input class="ow-input" id="owLinkUntil" type="date"></label>
      </form>
      <p class="ow-muted">Redirect ведёт только на настроенный бот. Произвольный URL невозможен.</p>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="linkSave" data-v="${esc(campaignId)}">Создать ссылку</button>`,
    );
  }

  function importForm(campaignId) {
    openDialog(
      "Импорт показателей рекламы",
      `<form class="ow-form">
        <label>Дата<input class="ow-input" id="owImportDate" type="date" value="${todayValue()}" required></label>
        <label>Внешний ключ<input class="ow-input" id="owImportKey" maxlength="160" placeholder="стабильный ключ строки"></label>
        <label>Показы<input class="ow-input" id="owImportImpressions" type="number" min="0" step="1"></label>
        <label>Клики площадки<input class="ow-input" id="owImportClicks" type="number" min="0" step="1"></label>
        <label>Фактический расход, ₽<input class="ow-input" id="owImportSpend" type="number" min="0" step="0.01"></label>
        <label>Источник<select class="ow-select" id="owImportSource"><option value="manual">Ручной ввод</option><option value="csv">CSV</option><option value="cabinet">Кабинет</option></select></label>
      </form>
      <p class="ow-muted">Сначала preview. Повтор с тем же ключом обновляет строку, а не удваивает расход.</p>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="importPreview" data-v="${esc(campaignId)}">Проверить</button>`,
    );
  }

  function reportForm(prefill = {}) {
    const sections = state.boot?.reportSections || {};
    const selected = prefill.sections || Object.keys(sections);
    openDialog(
      "Новый отчёт",
      `<form class="ow-form">
        <label class="full">Название<input class="ow-input" id="owReportName" required maxlength="120" value="${esc(prefill.name || "")}"></label>
        <label>С даты<input class="ow-input" id="owReportFrom" type="date" value="${esc(prefill.from || state.period.from)}"></label>
        <label>По дату<input class="ow-input" id="owReportTo" type="date" value="${esc(prefill.to ? shiftDay(prefill.to, -1) : state.period.to)}"></label>
        <label>Режим<select class="ow-select" id="owReportMode">${["calendar", "cohort", "snapshot"].map((mode) => `<option ${mode === (prefill.mode || "calendar") ? "selected" : ""}>${mode}</option>`).join("")}</select></label>
        <label>Формат<select class="ow-select" id="owReportFormat">${["xlsx", "csv", "json", "pdf"].map((format) => `<option ${format === (prefill.format || "xlsx") ? "selected" : ""}>${format}</option>`).join("")}</select></label>
        <div class="full ow-form" style="grid-template-columns:1fr 1fr">${Object.entries(sections)
          .map(([key, title]) => `<label class="ow-check"><input type="checkbox" class="owReportSection" value="${esc(key)}" ${selected.includes(key) ? "checked" : ""}> ${esc(title)}</label>`)
          .join("")}</div>
        <label class="ow-check full"><input type="checkbox" id="owReportTemplate"> Сохранить как шаблон</label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="reportSave">Сформировать</button>`,
    );
  }

  function staffInviteForm() {
    openDialog(
      "Пригласить сотрудника",
      `<form class="ow-form">
        <label class="full">Ник сотрудника<input class="ow-input" id="owStaffName" required maxlength="120"></label>
        <label>Роль<select class="ow-select" id="owStaffRole"><option value="manager">Менеджер</option><option value="administrator">Администратор</option><option value="executor">Исполнитель</option></select></label>
        <label>Telegram ID<input class="ow-input" id="owStaffBound" required inputmode="numeric" pattern="[0-9]*"></label>
        <p>Ссылка действует 2 часа и выдаёт роль указанному Telegram ID после принятия.</p>
        <label class="full">Комментарий<textarea class="ow-textarea" id="owStaffNote" maxlength="500"></textarea></label>
      </form>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="staffInviteSave">Создать приглашение</button>`,
    );
  }

  function accessForm(value) {
    const [telegramId, role, action, version] = value.split("|");
    const labels = { suspend: "Приостановить", revoke: "Отозвать", restore: "Восстановить" };
    openDialog(
      labels[action] || "Изменить доступ",
      `<form class="ow-form"><label class="full">Причина<textarea class="ow-textarea" id="owAccessReason" required maxlength="500"></textarea></label></form>
       <p class="ow-muted">Telegram ID ${esc(telegramId)} · роль ${esc(role)} · версия ${esc(version)}</p>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn ${action === "restore" ? "primary" : "danger"}" data-ow="accessSave" data-v="${esc(value)}">Подтвердить</button>`,
    );
  }

  function settingForm(key) {
    const data = state.settings;
    const value = data?.values?.[key];
    const label = data?.labels?.[key] || key;
    const control = typeof value === "boolean"
      ? `<select class="ow-select" id="owSettingValue"><option value="false" ${!value ? "selected" : ""}>выключено</option><option value="true" ${value ? "selected" : ""}>включено</option></select>`
      : `<input class="ow-input" id="owSettingValue" value="${esc(value ?? "")}" ${key === "timezone" ? "" : 'type="number" step="any"'}>`;
    openDialog(
      "Изменить настройку",
      `<form class="ow-form">
        <label class="full">${esc(label)}${control}</label>
        <label class="full">Причина<textarea class="ow-textarea" id="owSettingReason" required maxlength="500"></textarea></label>
      </form>
      <p class="ow-muted">Версия ${esc(data?.version)}. Новое значение применяется после серверной проверки.</p>`,
      `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
       <button class="ow-btn primary" data-ow="settingSave" data-v="${esc(key)}">Сохранить версию</button>`,
    );
  }

  async function handleAction(action, value, element) {
    if (action === "surveyReload") {
      state.surveyDraft = null;
      return load();
    }
    if (action === "surveyExport") return api.download(`/api/owner/survey/export${surveyQuery(false)}`, "acquisition-survey.csv");
    if (action === "surveyFilter" || action === "surveyPage") {
      state.surveyDraft = surveyEditor();
      state.surveyVersion = val("owSurveyVersion");
      state.surveyPage = action === "surveyFilter" ? 0 : Math.max(0, Number(value));
      return load();
    }
    if (action === "surveySave" || action === "surveyPreview") {
      const body = surveyEditor();
      const error = surveyValidation(body);
      if (error) return toast(error, true);
      if (action === "surveyPreview") {
        return openDialog("Предпросмотр опроса", `<p>${esc(body.question)}</p>
          <div class="ow-list">${[...body.options, "Другое"].map(option => `<div class="ow-item">${esc(option)}</div>`).join("")}</div>`,
          '<button class="ow-btn" data-ow="closeDlg">Закрыть</button>');
      }
      await api.request("/api/owner/survey", {method: "PUT", body});
      state.surveyDraft = null;
      toast("Опрос сохранён");
      return load();
    }

    if (action === "closeDlg") return closeDialog();
    if (action === "nav") return go(value);
    if (action === "refresh") {
      if (state.route === "survey" && $("#owSurveyQuestion")) state.surveyDraft = surveyEditor();
      return load();
    }
    if (action === "theme") {
      const current = document.documentElement.dataset.theme;
      document.documentElement.dataset.theme = current === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("owner-theme", document.documentElement.dataset.theme);
      } catch {
        /* storage may be disabled in a WebView preview */
      }
      return;
    }
    if (action === "periodApply") {
      state.period.from = $("#owFrom")?.value || state.period.from;
      state.period.to = $("#owTo")?.value || state.period.to;
      if (state.period.from > state.period.to) return toast("Дата начала позже даты конца", true);
      return load();
    }
    if (action === "periodDays") {
      if (value === "month") {
        state.period.from = startOfMonth();
      } else {
        state.period.from = shiftDay(today(), -Number(value) + 1);
      }
      state.period.to = today();
      return load();
    }
    if (action === "analyticsTab") {
      state.tab = value;
      return load();
    }
    if (action === "productTab") {
      state.productTab = value;
      return load();
    }
    if (action === "financeKind") {
      state.financeKind = value;
      return load();
    }
    if (action === "auditKind") {
      state.auditKind = value;
      return load();
    }
    if (action === "drill") {
      const data = await api.request(`/analytics/drilldown/${encodeURIComponent(value)}?${periodQuery()}`);
      openDialog(
        "Детализация показателя",
        table(data.rows, [
          { label: "Заявка", render: (row) => `<b>${esc(row.displayId)}</b><br><small>${esc(row.title)}</small>` },
          { label: "Категория", key: "category" },
          { label: "Статус", key: "status" },
          { label: "Менеджер", render: (row) => row.managerId || "—" },
          { label: "Сумма", num: true, render: (row) => money(row.amountRub) },
          { label: "Оплата", render: (row) => row.paidAt ? dateText(row.paidAt) : "—" },
        ], "Нет объектов за период"),
        '<button class="ow-btn" data-ow="closeDlg">Закрыть</button>',
      );
      return;
    }
    if (action === "campaignNew") return campaignForm();
    if (action === "campaignNewEdit" && state.currentCampaign) return campaignForm(state.currentCampaign);
    if (action === "campaignSave") {
      const body = {
        name: val("owCampaignName"),
        platform: val("owCampaignPlatform"),
        channel: val("owCampaignChannel"),
        starts_on: val("owCampaignStart"),
        ends_on: val("owCampaignEnd"),
        budget_rub: numVal("owCampaignBudget"),
        description: val("owCampaignDescription"),
        state: val("owCampaignState"),
      };
      if (!body.name) return toast("Укажите название кампании", true);
      if (value) {
        await api.request(`/campaigns/${encodeURIComponent(value)}`, {
          method: "PATCH",
          body: { ...body, expected_version: Number(element.dataset.version) },
        });
      } else {
        await api.request("/campaigns", { method: "POST", body });
      }
      closeDialog();
      toast("Кампания сохранена");
      return load();
    }
    if (action === "campaignOpen") return campaignCard(value);
    if (action === "campaignState") {
      const [id, status, version] = value.split("|");
      await api.request(`/campaigns/${encodeURIComponent(id)}`, {
        method: "PATCH",
        body: { expected_version: Number(version), state: status },
      });
      toast("Состояние кампании обновлено");
      closeDialog();
      return load();
    }
    if (action === "copy") return copyText(value);
    if (action === "linkNew") return linkForm(value);
    if (action === "linkSave") {
      const result = await api.request(`/campaigns/${encodeURIComponent(value)}/links`, {
        method: "POST",
        body: { label: val("owLinkLabel"), mode: val("owLinkMode"), valid_until: val("owLinkUntil") || null },
      });
      closeDialog();
      toast("Ссылка создана");
      await campaignCard(value);
      if (result.url) await copyText(result.url);
      return;
    }
    if (action === "linkDisable") {
      await api.request(`/links/${encodeURIComponent(value)}/disable`, { method: "POST" });
      toast("Ссылка отключена");
      closeDialog();
      return load();
    }
    if (action === "importNew") return importForm(value);
    if (action === "importPreview") {
      const rows = [];
      const keyBase = val("owImportKey");
      const day = val("owImportDate");
      const source = val("owImportSource");
      [["impressions", "owImportImpressions"], ["platform_clicks", "owImportClicks"], ["spend", "owImportSpend"]].forEach(([metric, id]) => {
        const amount = numVal(id);
        if (amount !== null) rows.push({ date: day, metric, value: amount, external_key: keyBase ? `${keyBase}:${metric}` : "" });
      });
      if (!rows.length) return toast("Укажите хотя бы один показатель", true);
      state.importDraft = { campaignId: value, rows, source };
      const preview = await api.request(`/campaigns/${encodeURIComponent(value)}/imports`, {
        method: "POST", body: { rows, apply: false, source },
      });
      openDialog(
        "Preview импорта",
        `<p>Новых строк: <b>${preview.summary.new}</b>, обновлений: <b>${preview.summary.updates}</b>.</p>
         ${table(preview.rows, [
           { label: "Дата", key: "date" },
           { label: "Метрика", key: "metric" },
           { label: "Значение", key: "value", num: true },
           { label: "Было", render: (row) => row.existing ? num(row.existing_value) : "—" },
           { label: "Ключ", render: (row) => `<code class="ow-code">${esc(row.external_key)}</code>` },
         ])}`,
        `<button class="ow-btn" data-ow="closeDlg">Отмена</button>
         <button class="ow-btn primary" data-ow="importApply">Применить</button>`,
      );
      return;
    }
    if (action === "importApply") {
      const draft = state.importDraft;
      if (!draft) return toast("Нет preview импорта", true);
      await api.request(`/campaigns/${encodeURIComponent(draft.campaignId)}/imports`, {
        method: "POST", body: { rows: draft.rows, apply: true, source: draft.source },
      });
      closeDialog();
      toast("Импорт применён");
      state.importDraft = null;
      return load();
    }
    if (action === "accrualNew") return accrualForm(value);
    if (action === "accrualSave") {
      const body = {
        manager_id: Number(val("owAccrualManager")),
        amount_rub: numVal("owAccrualAmount"),
        period_start: val("owAccrualFrom"),
        period_end: val("owAccrualTo"),
        reason: val("owAccrualReason"),
        due_at: val("owAccrualDue") || null,
        order_id: val("owAccrualOrder"),
        basis_key: val("owAccrualKey"),
      };
      if (!body.manager_id || !body.amount_rub || !body.reason) return toast("Заполните обязательные поля", true);
      const result = await api.request("/finance/manager-accruals", { method: "POST", body });
      closeDialog();
      toast(result.duplicate_warning ? "Начисление создано. Похожее уже существует" : "Начисление создано");
      return load();
    }
    if (action === "payoutNew") return payoutForm(value);
    if (action === "payoutSave") {
      const amount = numVal("owPayoutAmount");
      if (!amount) return toast("Укажите сумму выплаты", true);
      await api.request("/finance/manager-payouts", {
        method: "POST",
        body: {
          manager_id: Number(value),
          allocations: [{ accrual_id: val("owPayoutAccrual"), amount_rub: amount }],
          actual_at: val("owPayoutDate"),
          external_ref: val("owPayoutRef"),
          evidence: val("owPayoutEvidence"),
        },
      });
      closeDialog();
      toast("Выплата подтверждена");
      return load();
    }
    if (action === "expenseNew") return expenseForm();
    if (action === "expenseSave") {
      const body = {
        title: val("owExpenseTitle"),
        category: val("owExpenseCategory"),
        amount_rub: numVal("owExpenseAmount"),
        actual_at: val("owExpenseDate"),
        state: val("owExpenseState"),
        note: val("owExpenseNote"),
      };
      if (!body.title || !body.amount_rub) return toast("Заполните название и сумму", true);
      await api.request("/finance/other-expenses", { method: "POST", body });
      closeDialog();
      toast("Расход сохранён");
      return load();
    }
    if (action === "reportNew") return reportForm();
    if (action === "reportSave") {
      const sections = $$(".owReportSection").filter((node) => node.checked).map((node) => node.value);
      if (!sections.length) return toast("Выберите разделы отчёта", true);
      const name = val("owReportName");
      if (!name) return toast("Укажите название отчёта", true);
      const result = await api.request("/reports", {
        method: "POST",
        body: {
          name,
          date_from: val("owReportFrom"),
          date_to: shiftDay(val("owReportTo"), 1),
          mode: val("owReportMode"),
          format: val("owReportFormat"),
          sections,
          save_template: $("#owReportTemplate")?.checked || false,
        },
      });
      closeDialog();
      toast(result.report?.state === "ready" ? "Отчёт готов" : "Отчёт поставлен в очередь");
      state.route = "reports";
      setHeader();
      return load();
    }
    if (action === "reportDownload" || action === "reportPreview") {
      const row = (state.reports?.data?.reports || []).find((item) => item.id === value);
      if (!row) return toast("Отчёт не найден", true);
      const filename = reportFileName(row);
      if (action === "reportDownload") {
        const result = await api.download(
          `/api/superuser/reports/${encodeURIComponent(value)}/download`, filename,
        );
        if (result?.blob) return openReportPreview(row, result.blob, true, result.filename || filename);
        toast(`Файл ${filename} передан браузеру`);
        return;
      }
      const blob = await api.request(
        `/api/superuser/reports/${encodeURIComponent(value)}/download`, { blob: true },
      );
      return openReportPreview(row, blob, false, filename);
    }
    if (action === "reportSaveAgain") {
      if (!reportPreviewBlob) return toast("Файл уже закрыт, скачайте отчёт заново", true);
      api.saveBlob(reportPreviewBlob, reportPreviewName);
      toast(`Файл ${reportPreviewName} передан браузеру`);
      return;
    }
    if (action === "reportCancel") {
      await api.request(`/reports/${encodeURIComponent(value)}/cancel`, { method: "POST" });
      toast("Отчёт отменён");
      return load();
    }
    if (action === "reportRetry") {
      await api.request(`/reports/${encodeURIComponent(value)}/retry`, { method: "POST" });
      toast("Новый отчёт создан");
      return load();
    }
    if (action === "templateApply") {
      const template = (state.reports?.templates?.templates || []).find((item) => item.id === value);
      if (!template) return toast("Шаблон не найден", true);
      return reportForm({ ...template.params, name: template.params?.name || template.name });
    }
    if (action === "staffInvite") return staffInviteForm();
    if (action === "staffInviteSave") {
      const boundId = val("owStaffBound");
      if (!/^[1-9][0-9]*$/.test(boundId) || !Number.isSafeInteger(Number(boundId))) return toast("Укажите корректный Telegram ID", true);
      if (!val("owStaffName").trim()) return toast("Укажите ник сотрудника", true);
      const result = await api.request("/api/owner/invitations", {
        method: "POST",
        body: {
          name: val("owStaffName"),
          role: val("owStaffRole"),
          bound_id: boundId ? Number(boundId) : null,
          ttl_hours: 2,
          note: val("owStaffNote"),
        },
      });
      const username = state.boot?.botUsername || "";
      const link = username && result.token ? `https://t.me/${username}?start=staff_${result.token}` : "";
      openDialog(
        "Приглашение создано",
        `<div class="ow-form"><label class="full">Одноразовая ссылка<input class="ow-input" id="owInviteLink" readonly value="${esc(link)}"></label></div>
         <p class="ow-muted">Ссылка показывается один раз. Передайте её сотруднику защищённым каналом.</p>`,
        `${link ? '<button class="ow-btn primary" data-ow="copy" data-v="' + esc(link) + '">Копировать</button>' : ""}
         <button class="ow-btn" data-ow="closeDlg">Закрыть</button>`,
      );
      return;
    }
    if (action === "inviteApprove") {
      await api.request(`/api/owner/invitations/${encodeURIComponent(value)}/approve`, { method: "POST" });
      toast("Приглашение подтверждено");
      return load();
    }
    if (action === "accessChange") return accessForm(value);
    if (action === "accessSave") {
      const [telegramId, role, accessAction] = value.split("|");
      await api.request(`/api/owner/staff/${telegramId}/${role}/${accessAction}`, {
        method: "POST",
        body: {
          reason: val("owAccessReason"),
          expected_version: Number(value.split("|")[3]),
        },
      });
      closeDialog();
      toast("Доступ обновлён");
      return load();
    }
    if (action === "messageSend") {
      const text = val("owMessageText");
      if (!text) return toast("Введите сообщение", true);
      const to = val("owMessageTo");
      const managerId = val("owMessageManager");
      if (to === "manager" && !managerId) return toast("Выберите менеджера", true);
      await api.request("/messages", {
        method: "POST",
        body: {
          text, to, manager_id: managerId ? Number(managerId) : null,
          row: val("owMessageRow"),
        },
      });
      $("#owMessageText").value = "";
      toast("Сообщение отправлено");
      return load();
    }
    if (action === "messageRead") {
      await api.request("/messages/read", { method: "POST", body: { ids: [value] } });
      return load();
    }
    if (action === "auditOpen") {
      const data = await api.request(`/audit/${encodeURIComponent(value)}`);
      openDialog(
        "Событие аудита",
        `<pre class="ow-code" style="white-space:pre-wrap">${esc(JSON.stringify(data.event, null, 2))}</pre>`,
        '<button class="ow-btn" data-ow="closeDlg">Закрыть</button>',
      );
      return;
    }
    if (action === "backupRefresh") return load();
    if (action === "backupUpload") {
      const input = document.createElement('input');
      input.type = 'file';
      input.accept = '.tar.gz,.tgz';
      input.addEventListener('change', async () => {
        const file = input.files[0];
        if (!file) return;
        try {
          if (file.size > 24 * 1024 * 1024) throw new Error('Максимальный размер архива 24 МиБ');
          const response = await fetch('/api/superuser/system/backups/upload', {
            method: 'POST', headers: window.SharedAPI.authHeaders(), body: file,
          });
          await window.SharedAPI.readResponse(response);
          toast('Архив загружен. Проверка поставлена в очередь.');
          await load();
        } catch (error) { toast(error.message, true); }
      });
      input.click();
      return;
    }
    if (action === "backupRestore") {
      openDialog('Восстановить резервный сервер',
        `<p>Копия ${esc(value)} заменит базы и данные приложения на резервном сервере. После восстановления автоматическое обновление резерва будет приостановлено до вашего подтверждения.</p>
         <p>Введите ВОССТАНОВИТЬ РЕЗЕРВ</p><input id="backupConfirmation" class="ow-input" autocomplete="off">`,
        `<button class="ow-btn" data-ow="closeDlg">Отмена</button><button class="ow-btn danger" data-ow="backupRestoreConfirm" data-v="${esc(value)}">Восстановить</button>`);
      return;
    }
    if (action === "backupRestoreConfirm") {
      await api.request(`/system/backups/${encodeURIComponent(value)}/restore`, {method:'POST', body:{confirmation:$('#backupConfirmation').value}});
      closeDialog();
      toast('Восстановление поставлено в очередь.');
      return load();
    }
    if (action === "backupDownload") {
      await api.download(`/system/backups/jobs/${encodeURIComponent(value)}/download`, `crm-backup-${value}.tar.gz`);
      return;
    }
    if (['backupNew','backupVerify','backupExport','backupResume'].includes(action)) {
      const suffix = {backupNew:'',backupResume:'/resume',backupVerify:`/${encodeURIComponent(value)}/verify`,backupExport:`/${encodeURIComponent(value)}/export`}[action];
      await api.request('/system/backups' + suffix, {method:'POST'});
      toast('Операция поставлена в очередь. Статус обновится автоматически.');
      return load();
    }
    if (action === "ufsRetry") {
      await api.request(`/system/ufs/jobs/${encodeURIComponent(value)}/retry`, { method: "POST" });
      toast("Задание поставлено на повтор");
      return load();
    }
    if (action === "ufsRescan") {
      await api.request(`/system/ufs/quarantine/${encodeURIComponent(value)}/rescan`, { method: "POST" });
      toast("Повторное сканирование запрошено");
      return load();
    }
    if (action === "settingEdit") return settingForm(value);
    if (action === "settingSave") {
      const raw = val("owSettingValue");
      const current = state.settings?.values?.[value];
      const parsed = typeof current === "boolean" ? raw === "true" : (value === "timezone" ? raw : Number(raw));
      await api.request(`/settings/${encodeURIComponent(value)}`, {
        method: "PATCH",
        body: {
          key: value,
          value: parsed,
          expected_version: Number(state.settings?.version || 0),
          reason: val("owSettingReason"),
        },
      });
      closeDialog();
      toast("Настройка сохранена");
      return load();
    }
    toast("Действие недоступно", true);
  }

  document.addEventListener("click", async (event) => {
    const trigger = event.target.closest("[data-ow]");
    if (!trigger) return;
    if (trigger.tagName === "A" && trigger.getAttribute("href") === "#") event.preventDefault();
    const action = trigger.dataset.ow;
    if (["closeDlg", "nav", "periodDays", "analyticsTab", "productTab", "financeKind", "auditKind"].includes(action)) {
      event.preventDefault();
    }
    trigger.disabled = true;
    try {
      await handleAction(action, trigger.dataset.v || "", trigger);
    } catch (error) {
      toast(error.message || "Ошибка операции", true);
    } finally {
      trigger.disabled = false;
    }
  });

  $("#ownerDialog")?.addEventListener("click", (event) => {
    if (event.target === $("#ownerDialog")) closeDialog();
  });

  setInterval(() => {
    if (state.route === 'system' && !document.hidden && !$('#ownerDialog')?.open) load(true);
  }, 15000);

  async function init() {
    try {
      try {
        const savedTheme = localStorage.getItem("owner-theme");
        if (savedTheme) document.documentElement.dataset.theme = savedTheme;
      } catch {
        /* storage may be disabled in a WebView preview */
      }
      state.boot = await api.request("/bootstrap");
      if (state.boot?.timezone) {
        state.period.timezone = state.boot.timezone;
        state.period.from = startOfMonth();
        state.period.to = today();
      }
      if (!state.boot?.owner) throw new Error("Доступ только владельцу");
      shell();
      await load();
    } catch (error) {
      $("#ownerBoot").hidden = false;
      $("#ownerBoot").innerHTML = `<div class="ow-error"><b>Кабинет недоступен</b><p>${esc(error.message)}</p>
        <a class="ow-btn" href="/admin">Операционная панель</a></div>`;
    }
  }

  init();
})();
