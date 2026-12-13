const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icons = {
  tasks:
    '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="m8 12 3 3 5-6"/>',
  apps: '<path d="M6 3h8l4 4v14H6zM14 3v5h5M9 12h6M9 16h6"/>',
  orders:
    '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V3h8v4M3 12h18"/>',
  chats: '<path d="M4 4h16v13H9l-5 4zM8 9h8M8 13h5"/>',
  finance:
    '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3 10h18M7 15h4"/>',
};
const navs = [
  ["tasks", "Задачи"],
  ["apps", "Заявки"],
  ["orders", "Заказы"],
  ["finance", "Финансы"],
];
let rows = [];

const info = {
  new: [
    "Новая заявка",
    "Взять заявку",
    "Закрепите заявку за собой, чтобы начать работу.",
  ],
  quote: [
    "Формирование заказа",
    "Сформировать заказ",
    "Соберите ТЗ и материалы, укажите цену для клиента и вознаграждение исполнителя до оплаты и рассылки.",
  ],
  wait: [
    "Ожидает перевода",
    "",
    "Заказчик получил реквизиты. Следующий шаг — получение чека.",
  ],
  verify: [
    "Проверить чек",
    "Проверить оплату",
    "Сверьте сумму, реквизиты и фактическое поступление средств.",
  ],
  assign: [
    "Поиск исполнителя",
    "",
    "Система рассылает предложение с готовой суммой. Исполнитель принимает его самостоятельно.",
  ],
  found: [
    "Исполнитель найден",
    "",
    "Исполнитель уже взял заказ. Подтверждение кандидатуры менеджером не требуется.",
  ],
  agree: [
    "Согласование работы",
    "Отказать исполнителю",
    "Уточняйте детали работы. Если исполнитель не подходит, откажите ему: заказ автоматически вернётся в поиск, а этому исполнителю больше не предложат заказ.",
  ],
  work: [
    "В работе",
    "",
    "Исполнитель выполняет заказ. Следите за сроком и сообщениями.",
  ],
  revision: [
    "На доработке",
    "",
    "Исполнитель исправляет замечания. Ожидается новая версия.",
  ],
  review: [
    "На проверке",
    "Проверить работу",
    "Откройте последнюю версию. Примите её или верните с комментарием.",
  ],
  ready: [
    "Готов к выдаче",
    "Передать результат",
    "Отправьте файлы заказчику, затем отметьте выдачу.",
  ],
  delivered: [
    "Ожидает принятия",
    "",
    "Результат выдан. Ожидается подтверждение или замечания заказчика.",
  ],
  payout: [
    "Выплата исполнителю",
    "Подтвердить выплату",
    "Проверьте реквизиты, выполните перевод и приложите чек.",
  ],
  refund: [
    "Возврат оплаты",
    "Отметить возврат",
    "Подтвердите только фактически выполненный возврат.",
  ],
  closed: ["В архиве", "", "Заказ закрыт. Доступна история."],
};
let views = { tasks: "list", apps: "board", orders: "board" },
  stageFocus = {},
  boardFilters = { tasks: "all", apps: "all", orders: "active" },
  listFilters = { tasks: "all", apps: "all", orders: "active" };
const isBoard = () => page !== "finance" && views[page] === "board";
let page = "tasks",
  filter = "all",
  selected = rows[0]?.id || null,
  tab = "overview",
  chatRole = "customer",
  search = "",
  mobileDetail = false;
const logs = {};
const hot = (r) =>
  !!r.customerFeedbackPending ||
  materialPending226(r) > 0 ||
  pendingPayouts(r).length > 0 ||
  !!deadlineState(r) ||
  !!r.paymentStages?.some(
    (x) => x.revisionState === "pending" || x.revisionState === "search",
  ) ||
  [
    "verify",
    "review",
    "refund",
    "agree",
    "new",
    "quote",
    "payout",
    "ready",
  ].includes(r.status);
const money = (n) => (n ? `${n.toLocaleString("ru-RU")} ₽` : "Не назначена");
const get = () => rows.find((r) => r.id === selected);
const order = [
  "verify",
  "review",
  "refund",
  "assign",
  "found",
  "agree",
  "new",
  "quote",
  "ready",
  "payout",
  "work",
  "revision",
  "wait",
  "delivered",
  "closed",
];
let timer;

const drafts = {},
  attachments = {},
  lastRole = {};
const unreadByRole = {};

const unreadRole = (r, role) => unreadByRole[r.id]?.[role] || 0;
const chatKey = (r, role) => r.id + "|" + role;
const roleTitle = (role) => (role === "executor" ? "Исполнитель" : "Заказчик");
const roleName = (r, role) => (role === "executor" ? r.executor : r.person);
function countBadge(n) {
  return n
    ? `<span class="chat-count" aria-label="${n} непрочитанных">${n}</span>`
    : "";
}
function chatPreview(r) {
  return `<div class="chat-list-preview"><span class="${unreadRole(r, "customer") ? "has" : ""}">Заказчик ${unreadRole(r, "customer") || ""}</span>${r.executor ? `<span class="${unreadRole(r, "executor") ? "has" : ""}">Исполнитель ${unreadRole(r, "executor") || ""}</span>` : ""}</div>`;
}
function chatEntry(r) {
  return r.owner
    ? `<div class="chat-entry">${["customer", "executor"]
        .filter((role) => role === "customer" || r.kind === "order")
        .map(
          (role) =>
            `<button data-open-chat="${role}" ${!roleName(r, role) ? "disabled" : ""}><span class="avatar ${role}">${esc((roleName(r, role) || "—")[0])}</span><span><small>${roleTitle(role)}</small>${esc(roleName(r, role) || "Не назначен")}</span>${countBadge(unreadRole(r, role))}</button>`,
        )
        .join("")}</div>`
    : "";
}
function initialMessages(r, role) {
  return [];
}
function openChat(role) {
  const r = get();
  if (!r || !isMine(r) || !roleName(r, role)) return;
  tab = "chat";
  chatRole = role;
  lastRole[r.id] = role;
  mobileDetail = true;
  renderDetail();
}
function refreshRead(r, role) {
  if (!unreadByRole[r.id])
    unreadByRole[r.id] = { customer: r.unread || 0, executor: 0 };
  unreadByRole[r.id][role] = 0;
  r.unread = unreadRole(r, "customer") + unreadRole(r, "executor");
  let btn = [...document.querySelectorAll("[data-row]")].find(
    (x) => x.dataset.row === r.id,
  );
  if (btn) {
    let prev = btn.querySelector(".chat-list-preview");
    if (prev) prev.outerHTML = chatPreview(r);
    let dot = btn.querySelector(".dot");
    if (dot) {
      if (r.unread) dot.parentNode.innerHTML = `<i class="dot"></i>${r.unread}`;
      else dot.parentNode.remove();
    }
  }
  let metric = document.querySelector('[data-metric="unread"] strong');
  if (metric)
    metric.textContent = rows.filter((x) => isMine(x) && x.unread).length;
  let quick = [...document.querySelectorAll("[data-quick-row]")].find(
    (x) => x.dataset.quickRow === r.id && x.dataset.quickRole === role,
  );
  if (quick) {
    quick.classList.remove("unread");
    quick.querySelector(".chat-count")?.remove();
  }
  let taskBadge = document.querySelector('[data-nav="tasks"] .n');
  if (taskBadge)
    taskBadge.textContent = rows.filter(
      (x) => scopeRow(x) && (hot(x) || x.unread),
    ).length;
  let badge = document.querySelector('[data-nav="chats"] .n');
  if (badge) {
    const total = rows.reduce((n, x) => n + (x.unread || 0), 0);
    badge.textContent = total;
    badge.hidden = !total;
  }
}
const scrollByChat = {};
function chatMessages(r, role) {
  const k = chatKey(r, role);
  return logs[k] || (logs[k] = initialMessages(r, role));
}
function roleButton(r, k) {
  let name = roleName(r, k),
    key = chatKey(r, k),
    n = unreadRole(r, k),
    last = name ? chatMessages(r, k).at(-1) : null;
  let preview = name
    ? drafts[key]
      ? "Черновик: " + drafts[key]
      : last
        ? (last.me ? "Вы: " : "") + (last.text || last.file || "Вложение")
        : "Нет сообщений"
    : r.kind === "app"
      ? "После создания заказа"
      : "Ожидает назначения";
  return `<button data-chat-role="${k}" aria-pressed="${k === chatRole}" class="${k === chatRole ? "active" : ""} ${n ? "has-unread" : ""}" ${name ? "" : "disabled"}><span class="avatar ${k}">${esc((name || "—")[0])}</span><span class="role-info"><strong>${roleTitle(k)}</strong><span class="role-name">${esc(name || "Не назначен")}</span><small class="role-preview">${esc(preview)}</small></span><span class="role-status">${countBadge(n)}${drafts[key] || attachments[key] ? '<span class="draft-dot" aria-label="Есть черновик" title="Есть черновик">✎</span>' : ""}</span></button>`;
}
function demoReceive(r, role) {
  if (!roleName(r, role)) return;
  const msgs = chatMessages(r, role),
    samples =
      role === "executor"
        ? [
            "Уточните, пожалуйста, срок сдачи.",
            "Я подготовил промежуточный результат.",
            "Есть вопрос по техническому заданию.",
          ]
        : [
            "Спасибо! Подскажите, когда будет готово?",
            "Можно уточнить один момент по заказу?",
            "Я на связи, жду вашего ответа.",
          ];
  const idx = msgs.filter((m) => m.demoIncoming).length,
    msg = {
      text: samples[idx % samples.length],
      me: false,
      demoIncoming: true,
      time: new Date().toLocaleTimeString("ru-RU", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    };
  msgs.push(msg);
  if (!unreadByRole[r.id]) unreadByRole[r.id] = { customer: 0, executor: 0 };
  const thread = $("thread"),
    active =
      get()?.id === r.id &&
      tab === "chat" &&
      mobileDetail &&
      role === chatRole &&
      !!thread;
  const atEnd =
    active &&
    thread.scrollHeight - thread.scrollTop - thread.clientHeight < 70 &&
    !document.querySelector("dialog[open]") &&
    !document.hidden;
  if (!atEnd) unreadByRole[r.id][role]++;
  r.unread = unreadRole(r, "customer") + unreadRole(r, "executor");
  if (active) {
    thread.insertAdjacentHTML(
      "beforeend",
      `<div class="msg"><div>${esc((msg.text || "").replace(/📎\s*/gu, ""))}</div><div class="msg-meta"><span>${esc(roleName(r, role))}</span><span>${esc(msg.time)}</span></div></div>`,
    );
    if (atEnd) thread.scrollTop = thread.scrollHeight;
    else {
      let jump = $("liveJump");
      if (!jump) {
        document
          .querySelector(".chat-compose")
          ?.insertAdjacentHTML(
            "afterbegin",
            '<button id="liveJump" type="button" class="secondary live-jump">↓ Новые сообщения</button>',
          );
        jump = $("liveJump");
        if (jump)
          jump.onclick = () => {
            thread.scrollTop = thread.scrollHeight;
            refreshRead(r, role);
            patchUnread(r);
            jump.remove();
          };
      }
      if (jump) jump.textContent = "↓ Новые сообщения · " + unreadRole(r, role);
    }
  }
  patchUnread(r);
  if (
    scopeRow(r) &&
    !active &&
    get()?.id === r.id &&
    tab === "chat" &&
    mobileDetail
  ) {
    const announce = $("chatNotice");
    if (announce)
      announce.textContent =
        "Новое сообщение: " + roleTitle(role) + " · " + roleName(r, role);
  }
  if (
    !document.querySelector('[data-row="' + CSS.escape(r.id) + '"]') &&
    visible().some((x) => x.id === r.id)
  )
    markBoardUpdate(r.id);
}

const sectionStates = {};
let chatActionPending = false;
function macrosFor(r, role) {
  const deadline = currentStage(r)
      ? fmtDue(
          role === "executor"
            ? currentStage(r).execDue
            : currentStage(r).clientDue,
        )
      : r.due,
    customer = role === "customer";
  let general = customer
    ? [
        [
          "Сообщить статус",
          `Здравствуйте, ${r.person}! Текущий статус вашего ${r.kind === "app" ? "запроса" : "заказа"} ${r.id}: ${info[r.status][0]}.`,
        ],
        [
          "Уточнить требования",
          "Подскажите, пожалуйста, есть ли дополнительные требования к результату?",
        ],
        ["Сообщить срок", `Ориентир по сроку: ${deadline} (МСК).`],
      ]
    : [
        [
          "Уточнить ТЗ",
          "Есть ли вопросы по техническому заданию? Давайте уточним требования до начала работы.",
        ],
        [
          "Запросить прогресс",
          `Подскажите, пожалуйста, как продвигается работа по ${r.id}? Пришлите промежуточный результат, если он готов.`,
        ],
        [
          "Напомнить о сроке",
          `Напоминаю о согласованном сроке: ${deadline} (МСК). Сообщите, если есть риск задержки.`,
        ],
      ];
  let special = customer
    ? {
        quote: [
          [
            "Уточнить объём",
            "Подскажите, пожалуйста, ожидаемый объём работы и формат результата.",
          ],
        ],
        wait: [
          [
            "Напомнить об оплате",
            `Напоминаю: сумма к оплате ${rub(currentStage(r)?.price ?? r.amount)}. После перевода пришлите, пожалуйста, чек.`,
          ],
        ],
        verify: [
          [
            "Чек на проверке",
            "Спасибо, чек получен. Проверяем поступление оплаты.",
          ],
        ],
        assign: [
          [
            "Сообщить о поиске",
            "Сейчас подбираем исполнителя для вашего заказа. Сообщу, как только согласуем дальнейшие шаги.",
          ],
        ],
        review: [
          [
            "Сообщить о проверке",
            "Исполнитель передал результат. Сейчас проверяем его перед выдачей.",
          ],
        ],
        delivered: [
          [
            "Запросить обратную связь",
            "Получили ли вы материалы? Подскажите, всё ли в порядке с результатом?",
          ],
        ],
      }
    : {
        found: [
          [
            "Уточнить детали",
            "Спасибо, что взяли заказ! Есть ли вопросы по техническому заданию?",
          ],
        ],
        agree: [
          [
            "Уточнить ТЗ и срок",
            `Давайте уточним требования и срок ${deadline}. Вознаграждение по предложению: ${money(r.payout)}.`,
          ],
        ],
        revision: [
          [
            "Запросить исправления",
            `Пожалуйста, исправьте замечания и пришлите обновлённую версию. ${r.revisionNote || ""}`,
          ],
        ],
        review: [
          [
            "Уточнить версию",
            "Подтвердите, пожалуйста, что переданные материалы являются актуальной версией.",
          ],
        ],
      };
  return [...(special[r.status] || []), ...general].slice(0, 4);
}
const notesByOrder = {},
  noteDrafts = {};
const rub = (n) =>
  Number.isFinite(n) ? n.toLocaleString("ru-RU") + " ₽" : "Не согласовано";
function financeSnapshot(r) {
  let fee = Number.isFinite(r.payout) ? r.payout : null,
    price = r.amount || null,
    margin =
      price !== null && fee !== null && r.status !== "refund"
        ? price - fee
        : null;
  let refunded =
    r.status === "closed" &&
    (r.events || []).some((x) => x.startsWith("Отметить возврат"));
  if (refunded) margin = null;
  return `<section class="context-section"><div class="tool-label">ФИНАНСЫ ЗАКАЗА</div><div class="finance-mini"><div><span>Заказчик</span><strong>${price === null ? "Не назначена" : rub(price)}</strong></div><div><span>Исполнитель</span><strong>${rub(fee)}</strong></div><div class="margin-line"><span>Маржа до расходов</span><strong class="${margin !== null && margin >= 0 ? "margin-positive" : ""}">${margin === null ? "—" : rub(margin)}${margin !== null && price ? ` <small>${((margin / price) * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 })}%</small>` : ""}</strong></div></div><div class="finance-state">${r.paymentStages ? "Получено " + rub(r.paymentStages.reduce((a, x) => a + (x.paid ? x.price : 0), 0)) + " из " + rub(r.amount) : r.kind === "app" ? (r.status === "verify" ? "Чек на проверке" : "Оплата не подтверждена") : refunded ? "Возврат подтверждён" : r.status === "refund" ? "Ожидает возврата" : "Оплата подтверждена"}${r.status === "payout" ? " · Ожидает выплаты" : r.status === "closed" && !refunded ? " · Выплата подтверждена" : ""}</div></section>`;
}
const transitionLabels = {
  quote: "Ожидание оплаты",
  verify: "Поиск исполнителя",
  assign: "Исполнитель найден",
  found: "Согласование работы",
  agree: "Поиск исполнителя",
  review: "Готов к выдаче",
  ready: "Выдан",
  payout: "В архиве",
  refund: "В архиве",
};
const alternateTransitions = {
  verify: "Ожидание оплаты",
  review: "На доработке",
};
function notesHTML(r) {
  let notes = notesByOrder[r.id] || [];
  return `<section class="context-section notes-section"><div class="tool-label">ВНУТРЕННИЕ ЗАМЕТКИ <span class="private-label">🔒 Только менеджеру</span></div><div class="note-list" id="noteList">${notes.map((n) => `<div class="private-note"><div>${esc(n.text)}</div><small>${esc(n.author || "Менеджер")} · ${esc(n.time)}</small></div>`).join("") || '<small class="muted">Нет заметок по заказу</small>'}</div><form id="noteForm"><textarea id="noteText" rows="2" maxlength="1000" placeholder="Заметка о заказе…" aria-label="Внутренняя заметка">${esc(noteDrafts[r.id] || "")}</textarea><button type="submit" class="secondary note-save">＋ Сохранить заметку</button></form></section>`;
}
function sectionOpen(r, k) {
  let states =
    sectionStates[r.id] ||
    (sectionStates[r.id] = {
      finance: false,
      status: window.innerWidth > 850,
      notes: false,
      files: false,
      stages: false,
    });
  return states[k];
}
function toolSection(r, k, label, preview, body) {
  return `<details class="tool-section" data-section="${k}" ${sectionOpen(r, k) ? "open" : ""}><summary><span>${label}<small class="section-preview">${esc(preview)}</small></span></summary><div class="section-body">${body}</div></details>`;
}
function toolsHTML(r) {
  let active =
    currentStage(r)?.revisionState === "pending" ? "" : info[r.status][1];
  let status = `<section class="context-section">${deadlineHTML(r)}<div class="current-status"><span>Текущий статус</span><b>${esc(info[r.status][0])}</b></div>${active ? `<button class="tool-primary" id="chatNext" data-decision="accept">${esc(active)} →</button>${transitionLabels[r.status] ? `<small class="transition-hint">Следующий: ${currentStage(r) && r.status === "payout" ? "Архив после всех выплат" : currentStage(r) && r.kind === "order" && r.status === "verify" && r.executor ? "В работе" : transitionLabels[r.status]}</small>` : ""}` : '<small class="transition-hint">Ожидается действие другой стороны</small>'}${alternateTransitions[r.status] ? `<button class="secondary" id="chatAlt" data-decision="reject">${r.status === "review" ? "Вернуть на доработку" : r.status === "found" ? "Продолжить поиск" : "Отклонить чек"} →</button><small class="transition-hint">Следующий: ${alternateTransitions[r.status]}</small>` : ""}${r.status === "agree" ? "" : ""}${["work", "revision"].includes(r.status) && r.executor ? '<button class="secondary" id="chatProgress">Запросить результат</button>' : ""}</section>`;
  status += ordinaryDelivery(r);
  let finance =
    financeSnapshot(r).replace(
      '<div class="tool-label">ФИНАНСЫ ЗАКАЗА</div>',
      "",
    ) + editTermsButton(r);
  let notes = notesHTML(r).replace(
    '<div class="tool-label">ВНУТРЕННИЕ ЗАМЕТКИ <span class="private-label">🔒 Только менеджеру</span></div>',
    '<small class="muted">🔒 Только менеджеру</small>',
  );
  let files = `<section class="context-section quick-links"><button data-chat-info="overview">▤ ТЗ и файлы · ${r.files.length}</button><button data-chat-info="history">◷ История</button></section>`;
  return `<div class="chat-tools" id="chatTools"><div class="tool-label management-title">УПРАВЛЕНИЕ ЗАКАЗОМ</div><div class="chat-tool-inner">${toolSection(r, "finance", "Финансы", r.amount ? money(r.amount) : "Цена не назначена", finance)}${r.paymentStages ? toolSection(r, "stages", "Этапы и платежи", stageLabel(r), stagePanel(r)) : ""}${toolSection(r, "status", "Статус и переходы", info[r.status][0], status)}${toolSection(r, "notes", "Внутренние заметки", (notesByOrder[r.id] || []).length + " · только менеджеру", notes)}${toolSection(r, "files", "ТЗ, файлы и история", r.files.length + " файл(ов)", files)}</div></div>`;
}

function macroBar(r, role) {
  const items =
    window.ManagerTemplates?.chatTemplatesFor(r, role) ||
    macrosFor(r, role).map(([name, text], i) => ({
      id: `b${i}`,
      name,
      text,
      builtin: true,
    }));
  return `<div class="macro-strip" aria-label="Быстрые шаблоны для ${roleTitle(role)}"><span class="macro-label">ϟ Макросы</span>${items
    .map(
      (m) =>
        `<button type="button" class="secondary" data-chat-tpl="${esc(m.id)}">${esc(m.name)}</button>`,
    )
    .join("")}<button type="button" class="secondary" data-open-template-manager>Изменить</button></div>`;
}
function applyChatTemplate(r, role, id) {
  const items = window.ManagerTemplates?.chatTemplatesFor(r, role) || [];
  const m = items.find((x) => x.id === id);
  if (!m) return;
  const text = window.ManagerTemplates
    ? window.ManagerTemplates.resolveTemplate(r, role, m)
    : m.text;
  insertMacro(r, role, text);
}
function insertMacro(r, role, text) {
  const key = chatKey(r, role),
    before = drafts[key] || "";
  drafts[key] = before.trim() ? before + "\n\n" + text : text;
  if (chatRole !== role) openChat(role);
  else {
    let el = $("message");
    if (el) el.value = drafts[key];
  }
  $("message")?.focus();
  toast("Макрос добавлен в черновик");
}
function showChatInfo(r, type) {
  $("chatInfoTitle").textContent = {
    overview: "ТЗ и файлы",
    finance: "Финансы",
    history: "История действий",
  }[type];
  $("chatInfoBody").innerHTML =
    type === "overview"
      ? `<p>${esc(r.desc)}</p>${r.files.map((f) => `<div class="file">▤ ${esc(f)} <small>Имя файла</small></div>`).join("") || "<p>Нет вложений</p>"}${paymentFileLibrary(r)}`
      : type === "finance"
        ? `<div class="file"><span>Стоимость заказчика</span><b>${money(r.amount)}</b></div>${r.payout ? `<div class="file"><span>Вознаграждение</span><b>${money(r.payout)}</b></div>` : ""}<p>${esc(info[r.status][0])}</p>`
        : "<h3>История финансовых условий</h3>" +
          (financialHistory(r) ||
            '<p class="muted">Нет изменений условий в этом сеансе.</p>') +
          "<h3>История действий</h3>" +
          (r.events || [])
            .map((e) => `<div class="file">${esc(e)}</div>`)
            .join("") +
          (r.archivedChats || [])
            .map(
              (a) =>
                `<details><summary>Архив переписки: ${esc(a.name)}</summary>${a.messages.map((m) => `<p>${m.me ? "Менеджер" : esc(a.name)}: ${esc(m.text || m.file)}</p>`).join("")}</details>`,
            )
            .join("");
  $("chatInfo").showModal();
}
$("chatInfoClose").onclick = () => $("chatInfo").close();

function renderChat(r) {
  const oldTools = $("chatTools");
  const panelScroll = oldTools?.dataset.order === r.id ? oldTools.scrollTop : 0;
  $("main").classList.add("chat-mode", "mobile-detail");
  let role = chatRole;
  if (!roleName(r, role)) role = chatRole = "customer";
  lastRole[r.id] = role;
  if (unreadRole(r, role)) delete scrollByChat[chatKey(r, role)];
  refreshRead(r, role);
  const key = chatKey(r, role),
    who = roleName(r, role),
    msgs = chatMessages(r, role),
    other = role === "customer" ? "executor" : "customer",
    current = info[r.status];
  $("detail").innerHTML =
    `<div class="chat-shell"><header class="chat-top"><button class="secondary" id="chatBack" aria-label="Назад к списку">←</button><div class="chat-top-info"><b>${esc(r.displayId || r.id)} · ${esc(r.title)}</b><small>${current[0]} · ${esc(r.due)} · ${esc(ownerText(r))}</small></div><button class="secondary" id="chatCard">Карточка ↗</button></header><aside class="chat-switch" role="group" aria-label="Собеседники по заказу"><div class="chat-people"><div class="role-kicker">ПЕРЕПИСКИ ПО ЗАКАЗУ</div>${["customer", "executor"].map((k) => roleButton(r, k)).join("")}</div>${toolsHTML(r)}<span id="chatNotice" role="status" aria-live="polite" style="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)"></span></aside><div class="chat-thread" id="thread" role="log" aria-label="Переписка: ${esc(who)}"><div class="chat-date">Сегодня</div>${msgs.map((m) => `<div class="msg ${m.me ? "me" : ""}"><div>${esc((m.text || "").replace(/📎\s*/gu, ""))}</div>${m.fileIds?.length ? fileStack(m.fileIds, false, true) : m.file ? `<div class="file">▤ ${esc(m.file)} · содержимое не загружено</div>` : ""}<div class="msg-meta"><span>${m.me ? esc(m.manager || "Менеджер") : esc(who)}</span><span>${esc(m.time || "")}</span></div></div>`).join("")}</div>${r.status !== "closed" ? `<div class="chat-compose">${macroBar(r, role)}<div class="recipient">Отправка: <b>${roleTitle(role)} · ${esc(who)}</b></div>${attachments[key]?.length ? fileStack(attachments[key], true, true) : ""}<form id="chatForm" class="compose"><button id="attach" type="button" class="chat-attach" aria-label="Прикрепить файл">＋</button><input id="chatFile" type="file" multiple hidden><textarea rows="1" id="message" placeholder="Сообщение…" aria-label="Сообщение для ${esc(who)}">${esc(drafts[key] || "")}</textarea><button type="submit" class="primary" aria-label="Отправить сообщение">➤</button></form></div>` : '<div class="chat-compose muted">Переписка закрыта</div>'}</div>`;
  $("chatTools").dataset.order = r.id;
  $("chatTools").scrollTop = panelScroll;
  $("chatTools")
    .querySelectorAll("[data-section]")
    .forEach((d) => {
      d.ontoggle = () => {
        sectionStates[r.id][d.dataset.section] = d.open;
      };
    });
  $("chatTools").onclick = (e) => {
    let b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.chatTpl) {
      applyChatTemplate(r, role, b.dataset.chatTpl);
    } else if (b.dataset.openTemplateManager) {
      window.openManagerChatTemplates?.(r, role);
    } else if (b.dataset.macro !== undefined) {
      insertMacro(r, role, macrosFor(r, role)[Number(b.dataset.macro)][1]);
    } else if (b.dataset.chatInfo) {
      showChatInfo(r, b.dataset.chatInfo);
    } else if (b.id === "chatNext" || b.id === "chatAlt") {
      chatActionPending = true;
      showModal();
      if ($("decision")) {
        $("decision").value = b.dataset.decision;
        if (action === "verify") refreshVerify();
      }
    } else if (b.id === "chatDemoStart") {
      startWork(r);
      renderChat(r);
    } else if (b.id === "chatDemoResult") {
      r.status = "review";
      addStageResult(r);
      r.events = [...(r.events || []), "Демо: исполнитель сдал работу"];
      renderChat(r);
      toast("Работа поступила на проверку (демо)");
    } else if (b.id === "chatProgress") {
      insertMacro(
        r,
        "executor",
        macrosFor(r, "executor").find((x) => x[0] === "Запросить прогресс")[1],
      );
    }
  };
  const noteForm = $("noteForm");
  $("noteText").oninput = (e) => {
    noteDrafts[r.id] = e.target.value;
  };
  noteForm.onsubmit = (e) => {
    e.preventDefault();
    let text = $("noteText").value.trim();
    if (!text) return;
    (notesByOrder[r.id] || (notesByOrder[r.id] = [])).push({
      text,
      author: managerName(managerId),
      time: new Date().toLocaleString("ru-RU", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }),
    });
    delete noteDrafts[r.id];
    renderChat(r);
    toast("Внутренняя заметка сохранена в демо");
  };
  document.querySelector(".macro-strip")?.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.chatTpl) applyChatTemplate(r, role, b.dataset.chatTpl);
    else if (b.dataset.openTemplateManager) window.openManagerChatTemplates?.(r, role);
    else if (b.dataset.macro)
      insertMacro(r, role, macrosFor(r, role)[Number(b.dataset.macro)][1]);
  });
  const thread = $("thread");
  thread.scrollTop = scrollByChat[key] ?? thread.scrollHeight;
  thread.onscroll = () => {
    scrollByChat[key] = thread.scrollTop;
  };
  if ($("simulateIncoming"))
    $("simulateIncoming").onclick = () => demoReceive(r, other);
  const form = $("chatForm");
  if (form) {
    $("message").oninput = (e) => {
      drafts[key] = e.target.value;
    };
    $("attach").onclick = () => $("chatFile").click();
    $("chatFile").onchange = (e) => {
      if (e.target.files.length) {
        attachments[key] = [
          ...(attachments[key] || []),
          ...registerFiles(e.target.files),
        ];
        renderChat(r);
      }
    };
    form.onsubmit = (e) => {
      e.preventDefault();
      const text = $("message").value.trim(),
        fileIds = attachments[key] || [];
      if (!text && !fileIds.length) return;
      msgs.push({
        text,
        me: true,
        manager: managerName(managerId),
        fileIds: [...fileIds],
        time: new Date().toLocaleTimeString("ru-RU", {
          hour: "2-digit",
          minute: "2-digit",
        }),
      });
      delete drafts[key];
      delete attachments[key];
      delete scrollByChat[key];
      renderChat(r);
      $("message")?.focus();
      toast("Добавлено в демо-чат: " + who);
    };
  }
}

function toast(t) {
  $("toast").textContent = t;
  $("toast").classList.remove("hidden");
  clearTimeout(timer);
  timer = setTimeout(() => $("toast").classList.add("hidden"), 2600);
}
function navigate(p, f = "all") {
  page = p;
  filter = p === "orders" && f === "all" ? "active" : f;
  if (p !== "finance") {
    if (f !== "all") {
      views[p] = "list";
      listFilters[p] = filter;
    } else filter = isBoard() ? boardFilters[p] : listFilters[p] || filter;
  }
  chatRole = "customer";
  search = "";
  $("search").value = "";
  mobileDetail = false;
  selected = null;
  tab = p === "finance" ? "finance" : "overview";
  render();
}
function visible() {
  let a = rows
    .filter(scopeRow)
    .filter((r) =>
      page === "tasks"
        ? isBoard() || hot(r) || r.unread
        : page === "apps"
          ? inApps(r)
          : page === "orders"
            ? r.kind === "order" && !isContinuation(r)
            : page === "chats"
              ? r.owner && r.status !== "closed"
              : page === "finance"
                ? ["verify", "payout", "refund"].includes(r.status) ||
                  pendingPayouts(r).length > 0
                : true,
    );
  if (filter === "continuation") a = a.filter(isContinuation);
  if (filter === "mine")
    a = a.filter((r) => isMine(r) && r.status !== "closed");
  if (filter === "others") a = a.filter((r) => r.owner && !isMine(r));
  if (page === "tasks" && !isBoard())
    a = a.filter((r) => !r.owner || isMine(r));
  if (filter === "new") a = a.filter((r) => !r.owner);
  if (filter === "archive") a = a.filter((r) => r.status === "closed");
  if (filter === "active") a = a.filter((r) => r.status !== "closed");
  if (filter === "unread") a = a.filter((r) => r.unread);
  if (filter === "deadline") a = a.filter((r) => deadlineState(r));
  if (filter === "materials") a = a.filter((r) => materialPending226(r) > 0);
  if (filter === "feedback") a = a.filter((r) => r.customerFeedbackPending);
  if (["verify", "review", "payout", "refund"].includes(filter))
    a = a.filter(
      (r) =>
        r.status === filter ||
        (filter === "payout" && pendingPayouts(r).length > 0),
    );
  if (search)
    a = a.filter((r) =>
      [r.id, r.title, r.person, r.executor]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
    );
  return a.sort(compareRows);
}
function renderBase() {
  if (page === "orders" && filter === "all") filter = "active";
  const a = visible();
  if (!a.some((r) => r.id === selected)) selected = a[0]?.id || null;
  $("main").classList.toggle("mobile-detail", mobileDetail);
  $("main").classList.remove("chat-mode");
  $("nav").innerHTML = navs
    .map(
      ([k, t]) =>
        `<button class="${page === k ? "active" : ""}" data-nav="${k}" ${page === k ? 'aria-current="page"' : ""}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons[k]}</svg><span>${t}</span>${k === "tasks" ? `<span class="n">${rows.filter((r) => (!r.owner || isMine(r)) && (hot(r) || r.unread)).length}</span>` : k === "chats" && rows.some((r) => r.unread) ? `<span class="n">${rows.reduce((n, r) => n + (r.unread || 0), 0)}</span>` : ""}</button>`,
    )
    .join("");
  $("title").textContent = navs.find((n) => n[0] === page)[1];
  $("listTitle").textContent =
    page === "tasks"
      ? "Требуют внимания"
      : page === "chats"
        ? "Переписки по заказам и заявкам"
        : page === "finance"
          ? "Финансовые операции"
          : "Список " + (page === "apps" ? "заявок" : "заказов");
  $("main").classList.toggle("task-home", page === "tasks");
  $("main").classList.toggle("request-page", page === "apps");
  $("summary").innerHTML = [
    ["Проверить оплату", "verify"],
    ["Проверить работу", "review"],
    ["Новые сообщения", "unread"],
    ["Сроки ≤ 24 ч", "deadline"],
  ]
    .map(
      ([t, f]) =>
        `<button class="metric" data-metric="${f}"><strong>${rows.filter((r) => (!r.owner || isMine(r)) && (f === "unread" ? r.unread : f === "deadline" ? deadlineState(r) : r.status === f)).length}</strong><span>${t}</span></button>`,
    )
    .join("");
  let filters =
    page === "apps"
      ? [
          ["all", "Все"],
          ["new", "Свободные"],
          ["mine", "Мои"],
          ["continuation", "Следующие этапы"],
        ]
      : page === "orders"
        ? [
            ["active", "Активные"],
            ["mine", "Мои"],
            ["review", "На проверке"],
            ["archive", "Архив"],
          ]
        : page === "chats"
          ? [
              ["all", "Все"],
              ["unread", "Непрочитанные"],
            ]
          : page === "finance"
            ? [
                ["all", "Все"],
                ["verify", "Чеки на проверке"],
                ["payout", "Выплаты"],
                ["refund", "Возвраты"],
              ]
            : [
                ["all", "Все задачи"],
                ["deadline", "Сроки"],
                ["unread", "Сообщения"],
                ["verify", "Оплата"],
                ["review", "Работы"],
                ["materials", "Материалы"],
                ["feedback", "Замечания"],
                ["payout", "Выплаты"],
              ];
  $("filters").innerHTML = filters
    .map(
      ([k, t]) =>
        `<button data-filter="${k}" class="${filter === k ? "active" : ""}">${t}${page === "apps" ? ` <span class="filter-count">${rows.filter((r) => scopeRow(r) && inApps(r) && (k === "all" || (k === "continuation" ? isContinuation(r) : k === "new" ? !r.owner : k === "others" ? r.owner && !isMine(r) : isMine(r)))).length}</span>` : ""}</button>`,
    )
    .join("");
  $("list").innerHTML = a.length
    ? a
        .slice(listOffset, listOffset + 30)
        .map(
          (r) =>
            `<div class="record ${selected === r.id ? "selected" : ""}"><button class="item ${selected === r.id ? "active" : ""}" data-row="${esc(r.id)}"><div class="line"><small>${esc(r.displayId || r.id)} · ${esc(r.person)}${draftMark(r)}</small><span class="tag ${hot(r) ? "hot" : r.status === "closed" ? "good" : ""}">${info[r.status][0]}</span></div><h3>${esc(r.title)}</h3><div class="line"><small>${esc(r.due)}${r.amount ? " · " + money(r.amount) : ""}</small><span class="item-arrow" aria-hidden="true">›</span></div>${ownerChip(r)}${deadlineHTML(r)}${continuationHTML(r)}${stageBadge(r)}</button>${
              isMine(r) && r.status !== "closed"
                ? `<div class="record-actions">${["customer", "executor"]
                    .filter((role) => roleName(r, role))
                    .map(
                      (role) =>
                        `<button class="quick-chat ${unreadRole(r, role) ? "unread" : ""}" data-quick-row="${esc(r.id)}" data-quick-role="${role}" aria-label="Чат: ${roleTitle(role)} ${esc(roleName(r, role))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons.chats}</svg><span>${roleTitle(role)}</span>${countBadge(unreadRole(r, role))}</button>`,
                    )
                    .join("")}</div>`
                : ""
            }</div>`,
        )
        .join("")
    : '<div class="empty">Ничего не найдено. Измените фильтр.</div>';
  if (!isBoard() && a.length > 30)
    $("list").insertAdjacentHTML("beforeend", listPager(a.length));
  renderDetail();
}

const stages = [
  { id: "new", name: "Новые", statuses: ["new"], color: "#8493a8" },
  { id: "quote", name: "Согласование", statuses: ["quote"], color: "#7a69c3" },
  { id: "pay", name: "Оплата", statuses: ["wait", "verify"], color: "#c68a30" },
  {
    id: "work",
    name: "Исполнение",
    statuses: ["assign", "found", "agree", "work", "revision"],
    color: "#3973d2",
  },
  { id: "review", name: "Проверка", statuses: ["review"], color: "#b76c38" },
  {
    id: "delivery",
    name: "Выдача",
    statuses: ["ready", "delivered"],
    color: "#219477",
  },
  {
    id: "settle",
    name: "Расчёты",
    statuses: ["payout", "refund"],
    color: "#6b809c",
  },
  { id: "closed", name: "Архив", statuses: ["closed"], color: "#8594a5" },
];
let expandedExecution = true;
const executionStages = [
  {
    id: "assign",
    name: "Поиск исполнителя",
    statuses: ["assign"],
    color: "#8493a8",
  },
  {
    id: "found",
    name: "Исполнитель найден",
    statuses: ["found"],
    color: "#7a69c3",
  },
  {
    id: "agree",
    name: "Согласование работы",
    statuses: ["agree"],
    color: "#c68a30",
  },
  { id: "inwork", name: "В работе", statuses: ["work"], color: "#3973d2" },
  {
    id: "revision",
    name: "Доработка",
    statuses: ["revision"],
    color: "#b76c38",
  },
];
const detailed = () => page === "orders" && expandedExecution;
const currentStages = () =>
  detailed()
    ? stages.flatMap((x) => (x.id === "work" ? executionStages : [x]))
    : stages;
const stageFor = (r) =>
  currentStages().find((x) => x.statuses.includes(r.status));
function boardStages() {
  return currentStages()
    .filter((x) =>
      page === "apps"
        ? ["new", "quote", "pay", "closed"].includes(x.id)
        : page === "orders"
          ? [
              "pay",
              "work",
              "assign",
              "found",
              "agree",
              "inwork",
              "revision",
              "review",
              "delivery",
              "settle",
              "closed",
            ].includes(x.id)
          : true,
    )
    .filter((x) =>
      page === "orders"
        ? filter === "archive"
          ? x.id === "closed"
          : x.id !== "closed"
        : true,
    );
}
function boardCard(r) {
  return `<article class="board-card ${selected === r.id && mobileDetail ? "selected" : ""}" ${canAct(r) && info[r.status][1] && !["assign", "found", "agree"].includes(r.status) ? 'draggable="true"' : ""} data-drag-row="${esc(r.id)}"><button class="item" data-row="${esc(r.id)}"><div class="line"><small>${esc(r.displayId || r.id)} · ${esc(r.person)}${draftMark(r)}</small><span class="item-arrow">›</span></div><h3>${esc(r.title)}</h3><div class="line"><small>${esc(r.due)}</small>${r.amount ? `<b style="font-size:12px">${money(r.amount)}</b>` : ""}</div><span class="tag ${hot(r) ? "hot" : r.status === "closed" ? "good" : ""}">${info[r.status][0]}</span>${ownerChip(r)}${deadlineHTML(r)}${continuationHTML(r)}${stageBadge(r)}${r.status === "assign" ? `<small class="search-pool" data-pool="${esc(r.id)}">${r.eligibleCount || 0} предложений ожидают ответа</small>` : ""}${Number.isFinite(r.payout) ? `<div class="line" style="margin-top:6px;gap:8px"><small>Исп. ${rub(r.payout)}</small><small>Маржа ${rub(r.amount - r.payout)}</small></div>` : ""}</button>${
    isMine(r) && r.status !== "closed"
      ? `<div class="record-actions">${["customer", "executor"]
          .filter((role) => roleName(r, role))
          .map(
            (role) =>
              `<button class="quick-chat ${unreadRole(r, role) ? "unread" : ""}" data-quick-row="${esc(r.id)}" data-quick-role="${role}" aria-label="Чат: ${roleTitle(role)} ${esc(roleName(r, role))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">${icons.chats}</svg><span>${roleTitle(role)}</span>${countBadge(unreadRole(r, role))}</button>`,
          )
          .join("")}</div>`
      : ""
  }${canAct(r) && info[r.status][1] ? `<button class="board-next" data-next-row="${esc(r.id)}">${info[r.status][1]} →</button>` : ""}</article>`;
}
function renderBoard() {
  let a = visible(),
    ss = boardStages();
  if (!ss.some((x) => x.id === stageFocus[page]))
    stageFocus[page] =
      ss.find((x) => a.some((r) => x.statuses.includes(r.status)))?.id ||
      ss[0]?.id;
  let f = stageFocus[page];
  if (page === "tasks") {
    $("filters").innerHTML = [
      ["all", "Все"],
      ["mine", "Мои"],
      ["unread", "Непрочитанные"],
    ]
      .map(
        ([k, t]) =>
          `<button data-filter="${k}" class="${filter === k ? "active" : ""}">${t}</button>`,
      )
      .join("");
  }
  if (page === "orders") {
    $("filters").innerHTML = [
      ["active", "Активные"],
      ["mine", "Мои"],
      ["archive", "Архив"],
    ]
      .map(
        ([k, t]) =>
          `<button data-filter="${k}" class="${filter === k ? "active" : ""}">${t}</button>`,
      )
      .join("");
  }
  $("list").innerHTML =
    `<div class="stage-strip" aria-label="Этапы воронки">${ss.map((x) => `<button data-stage="${esc(x.id)}" class="${x.id === f ? "active" : ""}"><i class="stage-dot" style="--stage:${x.color}"></i>${x.name} <b>${a.filter((r) => x.statuses.includes(r.status)).length}</b></button>`).join("")}</div><p class="board-help">Карточка открывает детали. Перетаскивание на следующий этап открывает подтверждение действия.</p>${boardControls(a.length)}<div class="board-scroll ${compactBoard ? "compact-board" : ""}" id="boardScroll">${ss
      .map((x) => {
        let items = a.filter((r) => x.statuses.includes(r.status));
        let key = page + "|" + x.id,
          lim = boardPageSize(),
          offset = Math.min(
            laneOffsets[key] || 0,
            Math.max(0, Math.floor((items.length - 1) / lim) * lim),
          );
        laneOffsets[key] = offset;
        return `<section class="lane" id="lane-${esc(x.id)}" data-lane="${esc(x.id)}" style="--stage:${x.color}"><div class="lane-head"><b>${x.name}</b><span class="lane-count">${items.length}</span></div>${lanePager(x.id, items.length, offset, lim)}${items
          .slice(offset, offset + lim)
          .map(boardCard)
          .join(
            "",
          )}${["assign", "work"].includes(x.id) ? futureSearchCards(a) : ""}${!items.length && !(["assign", "work"].includes(x.id) && futureSearchCards(a)) ? '<div class="lane-empty">Нет карточек</div>' : ""}</section>`;
      })
      .join("")}</div>`;
  const scroll = $("boardScroll"),
    lane = $("lane-" + f);
  if (scroll && lane) scroll.scrollLeft = lane.offsetLeft - scroll.offsetLeft;
  document.querySelectorAll(".lane").forEach((l) => {
    l.ondragover = (e) => {
      e.preventDefault();
      l.classList.add("drag-over");
    };
    l.ondragleave = () => l.classList.remove("drag-over");
    l.ondrop = (e) => {
      e.preventDefault();
      l.classList.remove("drag-over");
      const id = e.dataTransfer.getData("text/plain"),
        r = rows.find((z) => z.id === id);
      if (!r) return;
      const target = {
        new: "quote",
        quote: "wait",
        verify:
          r.kind === "order" && currentStage(r) && r.executor
            ? "work"
            : "assign",
        review: "ready",
        payout:
          currentStage(r) && r.stageIndex + 1 < r.paymentStages.length
            ? "wait"
            : "closed",
        refund: "closed",
      }[r.status];
      const next = target && stageFor({ status: target })?.id;
      if (next !== l.dataset.lane || stageFor(r).id === next) {
        toast("Этап меняется только после допустимого действия");
        return;
      }
      selected = r.id;
      tab = "overview";
      mobileDetail = true;
      render();
      showModal();
    };
  });
  document
    .querySelectorAll("[data-drag-row][draggable]")
    .forEach(
      (c) =>
        (c.ondragstart = (e) =>
          e.dataTransfer.setData("text/plain", c.dataset.dragRow)),
    );
}
function render() {
  let board = isBoard();
  $("main").classList.toggle("board-mode", board);
  $("viewbar").innerHTML =
    page === "finance"
      ? ""
      : `<div class="view-toggle" role="group" aria-label="Режим просмотра"><button data-view="list" class="${!board ? "active" : ""}">${page === "tasks" ? "Очередь" : "Список"}</button><button data-view="board" class="${board ? "active" : ""}">${page === "tasks" ? "Воронка" : "Доска"}</button></div>${board && page === "orders" ? `<button class="secondary execution-toggle" data-execution aria-pressed="${expandedExecution}">${expandedExecution ? "Свернуть исполнение" : "Раскрыть исполнение"}</button>` : ""}<small>${board ? "Этапы и движение карточек" : "Быстрый доступ к карточкам и чатам"}</small>`;
  let sc = $("boardScroll");
  if (board && sc) {
    let left = sc.getBoundingClientRect().left;
    let nearest = [...sc.querySelectorAll(".lane")].sort(
      (a, b) =>
        Math.abs(a.getBoundingClientRect().left - left) -
        Math.abs(b.getBoundingClientRect().left - left),
    )[0];
    if (nearest && !stageFocus[page]) stageFocus[page] = nearest.dataset.lane;
  }
  renderBase();
  renderCapacity();
  if (board) {
    renderBoard();
    if (tab === "chat" && mobileDetail && get()) refreshRead(get(), chatRole);
  }
  if (typeof pendingBoard !== "undefined") {
    pendingBoard.clear();
    refreshLiveBoard();
  }
}

function renderDetail() {
  $("main").classList.remove("chat-mode");
  let r = get();
  if (!r) {
    $("detail").innerHTML =
      '<div class="empty">Выберите запись из списка.</div>';
    return;
  }
  if (tab === "chat" && r.owner && mobileDetail) {
    renderChat(r);
    return;
  }
  if (tab === "chat") tab = "overview";
  let i = info[r.status];
  if (r.quoteStatus === "awaiting_requisites") {
    i = {
      0: "Цена принята",
      1: "Отправить реквизиты",
      2: "Заказчик принял цену. Отправьте реквизиты для первого платежа.",
    };
  }
  let tabs = [
    ["overview", "Обзор"],
    ...(r.owner ? [["finance", "Оплата"]] : []),
    ["history", "История"],
  ];
  if (!tabs.some((t) => t[0] === tab)) tab = "overview";
  if (chatRole === "executor" && !r.executor) chatRole = "customer";
  $("detail").innerHTML =
    `<button class="back" id="back">← К списку</button><div class="line"><small>${esc(r.displayId || r.id)} · ${r.kind === "app" ? "Заявка" : "Заказ"}</small><span class="tag ${hot(r) ? "hot" : ""}">${i[0]}</span></div><h2>${esc(r.title)}</h2><small>${esc(r.person)} · ${esc(ownerText(r))}</small><div class="facts"><div><small>Стоимость</small><b>${money(r.amount)}</b></div><div><small>Срок (МСК)</small><b>${esc(r.due)}</b></div></div>${chatEntry(r)}${deadlineHTML(r)}${r.paymentStages ? stagePanel(r) : ""}<div class="next"><small>СЛЕДУЮЩИЙ ШАГ</small><h3>${i[1] || i[0]}</h3><p>${i[2]}</p>${i[1] ? `<button class="primary" id="${r.quoteStatus === "awaiting_requisites" ? "sendRequisites" : "next"}">${i[1]}</button>` : ""}${editTermsButton(r)}${ordinaryDelivery(r)}${r.status === "agree" ? "" : ""}${["work", "revision"].includes(r.status) ? `` : ""}${r.status === "revision" && r.revisionNote ? `<p>Замечания: ${esc(r.revisionNote)}</p>` : ""}</div><div class="tabs">${tabs.map(([k, t]) => `<button data-tab="${k}" class="${tab === k ? "active" : ""}">${t}</button>`).join("")}</div><div class="body" id="body"></div>`;
  if (tab === "overview")
    $("body").innerHTML =
      `<h3>Техническое задание</h3><p>${esc(r.desc)}</p>${r.kind === "order" ? `<div class="file"><div><small>Исполнитель</small><br><b>${esc(r.executor || "Не назначен")}</b></div>${r.executor && r.status !== "closed" ? '<button class="secondary" id="exchat">Написать</button>' : ""}</div>` : ""}<h3>Материалы · ${r.files.length}</h3>${r.files.map((f) => `<div class="file"><span>▤ ${esc(f)}</span><small>Имя файла</small></div>`).join("") || '<p class="muted">Нет вложений</p>'}${paymentFileLibrary(r)}`;
  if (tab === "finance")
    $("body").innerHTML =
      `<h3>Финансовые сведения</h3><div class="file"><span>Стоимость для заказчика</span><b>${money(r.amount)}</b></div>${r.payout ? `<div class="file"><span>Исполнителю</span><b>${money(r.payout)}</b></div><div class="file"><span>Маржа до расходов</span><b>${rub(r.amount - r.payout)}</b></div>` : ""}${r.requisites ? `<h3>${r.paymentStages ? "Реквизиты первого этапа (история)" : "Реквизиты заказчику"}</h3><p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(r.requisites)}</p>` : ""}<p class="muted">${i[0]}</p>${paymentFileLibrary(r)}`;
  if (tab === "history")
    $("body").innerHTML =
      `<h3>История финансовых условий</h3>${financialHistory(r) || '<p class="muted">Нет изменений условий в этом сеансе.</p>'}<h3>История действий</h3>${(r.events || []).map((s, i) => `<div class="step ${i === (r.events || []).length - 1 ? "current" : "done"}"><i></i>${esc(s)}</div>`).join("")}`;
}
function startWork(r) {
  if (
    r.status !== "agree" ||
    (currentStage(r) &&
      (!currentStage(r).paid ||
        currentStage(r).revisionState === "pending" ||
        currentStage(r).revisionState === "search"))
  ) {
    toast("Сначала подтвердите оплату и согласуйте актуальное ТЗ");
    return;
  }
  r.status = "work";
  (r.events || (r.events = [])).push("Исполнитель начал работу (демо)");
  toast("Исполнитель начал работу (демо)");
}
const capacityPeople = [];
let candidatePool = [];
function eligible(r) {
  return candidatePool.filter(
    (n) =>
      !(r.excluded || []).includes(n) &&
      !(currentStage(r)?.excludedExecutors || []).includes(n),
  );
}
function rejectExecutor(r, reason) {
  const old = r.executor;
  if (!old) return;
  const k = chatKey(r, "executor");
  (r.excluded || (r.excluded = [])).push(old);
  (r.archivedChats || (r.archivedChats = [])).push({
    name: old,
    messages: [...chatMessages(r, "executor")],
    reason,
  });
  (r.events || (r.events = [])).push(
    "Отказ исполнителю " +
      old +
      " — " +
      reason +
      ". Исключён из дальнейшей рассылки этого заказа.",
  );
  if (r.paymentStages) {
    r.paymentStages.slice(r.stageIndex || 0).forEach((x) => {
      if (x.assignee === old) {
        x.assignee = null;
        if (x.revisionState === "pending") x.revisionState = "search";
      }
    });
  }
  delete r.executor;
  delete logs[k];
  delete drafts[k];
  delete attachments[k];
  delete scrollByChat[k];
  if (unreadByRole[r.id]) unreadByRole[r.id].executor = 0;
  r.unread = unreadRole(r, "customer");
  lastRole[r.id] = "customer";
  r.status = "assign";
  (r.events || (r.events = [])).push(
    "Автоматический возврат в поиск; предложение доступно другим исполнителям.",
  );
}

const reqMacroKey = "manager-demo-payment-macros-v1";
let reqMacros = [];
function saveReqMacros() {
  return false;
}
function initReqMacros(r) {
  let selectedMacro = null,
    editing = null,
    generated = null;
  const list = $("reqMacroList"),
    panel = $("reqMacroPanel"),
    req = $("req"),
    manage = $("manageReqMacros");
  const fill = (t) =>
    t.replace(
      /\{(order|amount|customer)\}/g,
      (_, k) =>
        ({
          order: reserveQuote(r),
          amount: quotePaymentAmount(),
          customer: r.person,
        })[k],
    );
  function drawList() {
    list.innerHTML =
      reqMacros
        .map(
          (m) =>
            `<button type="button" class="secondary ${selectedMacro === m.id ? "selected" : ""}" data-req-use="${esc(m.id)}" aria-pressed="${selectedMacro === m.id}">ϟ ${esc(m.name)}</button>`,
        )
        .join("") +
      '<button type="button" class="secondary" id="newReqMacro">＋ Создать</button>';
  }
  function togglePanel(show) {
    panel.hidden = !show;
    manage.setAttribute("aria-expanded", String(show));
    manage.textContent = show ? "× Закрыть" : "⚙ Макросы";
    if (show) drawPanel();
  }
  function drawPanel() {
    let m = reqMacros.find((x) => x.id === editing);
    panel.innerHTML = `<h3>Мои макросы реквизитов</h3><p class="req-macro-hint">Хранятся только в текущем сеансе. Не вводите реальные платёжные данные.</p>${reqMacros.map((x) => `<div class="req-macro-row"><div><b>${esc(x.name)}</b><small>${esc(x.text)}</small></div><button type="button" class="secondary" data-req-edit="${esc(x.id)}" aria-label="Редактировать ${esc(x.name)}">Изменить</button><button type="button" class="danger" data-req-delete="${esc(x.id)}" aria-label="Удалить ${esc(x.name)}">×</button></div>`).join("") || '<p class="muted">Нет сохранённых макросов</p>'}<div class="req-macro-edit"><label for="reqMacroName">Название макроса</label><input id="reqMacroName" maxlength="80" placeholder="Например: ВТБ или СБП" value="${esc(m?.name || "")}"><label for="reqMacroText">Текст шаблона</label><textarea id="reqMacroText" maxlength="4000" placeholder="Введите текст реквизитов">${esc(m?.text || "")}</textarea><small>Переменные: {amount} — сумма, {order} — номер, {customer} — имя клиента.</small><div class="req-macro-error" id="reqMacroError" role="alert"></div><div class="actions"><button type="button" class="secondary" id="reqMacroReset">Очистить</button><button type="button" class="primary" id="reqMacroSave">${m ? "Сохранить изменения" : "Сохранить макрос"}</button></div></div>`;
  }
  list.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id === "newReqMacro") {
      editing = null;
      togglePanel(true);
      $("reqMacroName").focus();
      return;
    }
    const m = reqMacros.find((x) => x.id === b.dataset.reqUse);
    if (!m) return;
    if (
      req.value.trim() &&
      req.value !== generated &&
      !window.confirm("Заменить введённые реквизиты выбранным макросом?")
    )
      return;
    selectedMacro = m.id;
    req.dataset.template = m.text;
    generated = fill(m.text);
    req.value = generated;
    drawList();
    req.focus();
  };
  manage.onclick = () => {
    editing = null;
    togglePanel(panel.hidden);
  };
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.id === "reqMacroName") e.preventDefault();
  });
  req.oninput = () => {
    selectedMacro = null;
    generated = null;
    delete req.dataset.template;
    drawList();
  };
  const refreshGenerated = () => {
    if (selectedMacro && req.value === generated) {
      const m = reqMacros.find((x) => x.id === selectedMacro);
      if (m) {
        generated = fill(m.text);
        req.value = generated;
      }
    }
  };
  $("price").addEventListener("input", refreshGenerated);
  $("stagePlan").addEventListener("input", refreshGenerated);
  $("stagePlan").addEventListener("stage-change", refreshGenerated);
  $("paymentMode").addEventListener("change", refreshGenerated);
  panel.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.reqEdit) {
      editing = b.dataset.reqEdit;
      drawPanel();
      $("reqMacroName").focus();
      return;
    }
    if (b.dataset.reqDelete) {
      const m = reqMacros.find((x) => x.id === b.dataset.reqDelete);
      if (!m || !window.confirm("Удалить макрос «" + m.name + "»?")) return;
      reqMacros = reqMacros.filter((x) => x.id !== m.id);
      if (editing === m.id) editing = null;
      if (selectedMacro === m.id) {
        selectedMacro = null;
        generated = null;
      }
      const persisted = saveReqMacros();
      drawList();
      drawPanel();
      $("reqMacroError").textContent = persisted
        ? ""
        : "Хранилище недоступно: изменения только в текущем сеансе.";
      return;
    }
    if (b.id === "reqMacroReset") {
      editing = null;
      drawPanel();
      return;
    }
    if (b.id === "reqMacroSave") {
      const name = $("reqMacroName").value.trim(),
        text = $("reqMacroText").value.trim(),
        error = $("reqMacroError");
      if (!name || !text) {
        error.textContent = "Укажите название и текст шаблона.";
        return;
      }
      if (
        reqMacros.some(
          (x) =>
            x.id !== editing &&
            x.name.toLocaleLowerCase("ru") === name.toLocaleLowerCase("ru"),
        )
      ) {
        error.textContent = "Макрос с таким названием уже существует.";
        return;
      }
      const m = {
        id:
          editing || "m" + Date.now() + Math.random().toString(36).slice(2, 7),
        name,
        text,
      };
      if (editing) reqMacros = reqMacros.map((x) => (x.id === editing ? m : x));
      else reqMacros.push(m);
      if (selectedMacro === m.id && req.value === generated) {
        generated = fill(m.text);
        req.value = generated;
      }
      const persisted = saveReqMacros();
      editing = null;
      drawList();
      drawPanel();
      $("reqMacroError").textContent = persisted
        ? "Макрос сохранён."
        : "Макрос сохранён только на текущий сеанс.";
    }
  };
  drawList();
}

const quoteDraftKey = "manager-quote-drafts-v212";
let quoteDrafts = Object.create(null);
let quoteEdit = false,
  quoteRow = null,
  quoteInitial = null,
  quoteFileNames = [],
  quoteSaving = false;
const quoteIds = [
  "orderTitle",
  "orderDesc",
  "customerDeadline",
  "executorDeadline",
  "price",
  "fee",
  "req",
  "paymentComment",
  "requireAcceptance",
];
function persistQuoteDrafts() {
  return false;
}
function quoteValues() {
  syncStageBudgetMode();
  return {
    ...Object.fromEntries(quoteIds.map((id) => [id, $(id).value])),
    stageMode: $("paymentMode")?.value || "single",
    budgetMode: $("budgetMode")?.value || "fixed",
    stagePlan: readStagePlan(),
    reqTemplate: $("req").dataset.template || "",
  };
}
function quoteNames() {
  return [
    ...new Set([
      ...quoteFileNames,
      ...Array.from($("orderFiles")?.files || [], (f) => f.name),
    ]),
  ];
}
function reserveQuote(r) {
  return r.pendingOrderId || quoteDrafts[r.id]?.number || nextOrderId();
}
function saveQuoteDraft(announce = false) {
  if (!quoteRow || !$("orderTitle")) return;
  captureMaterials(quoteRow);
  let values = quoteValues(),
    files = quoteNames();
  if (
    JSON.stringify(values) === JSON.stringify(quoteInitial) &&
    !files.length &&
    !quoteDrafts[quoteRow.id] &&
    !announce
  )
    return;
  quoteDrafts[quoteRow.id] = {
    number: reserveQuote(quoteRow),
    values,
    files,
    edit: quoteEdit,
  };
  const saved = persistQuoteDrafts();
  $("quoteDraftState").textContent = saved
    ? "Черновик сохранён в браузере"
    : "Черновик сохранён в этом сеансе";
  if (announce) toast("Черновик сохранён");
}
function clearQuoteDraft(r) {
  delete quoteDrafts[r.id];
  persistQuoteDrafts();
}
function deadlineState(r) {
  if (
    !r.owner ||
    ![
      "quote",
      "wait",
      "verify",
      "assign",
      "found",
      "agree",
      "work",
      "revision",
      "review",
      "ready",
    ].includes(r.status)
  )
    return null;
  const isExec =
    r.kind === "order" &&
    ["assign", "found", "agree", "work", "revision"].includes(r.status);
  const d = currentStage(r)
    ? isExec
      ? currentStage(r).execDue
      : currentStage(r).clientDue
    : isExec
      ? r.executorDeadline || r.customerDeadline || demoDue(r)
      : r.customerDeadline || demoDue(r);
  if (!d) return null;
  const hours = (Date.parse(d + "+03:00") - Date.now()) / 3600000;
  if (!Number.isFinite(hours) || hours > 24) return null;
  return {
    late: hours <= 0,
    text:
      hours <= 0
        ? "Срок " + (isExec ? "исполнителя" : "заказчика") + " просрочен"
        : "Срок " +
          (isExec ? "исполнителя" : "заказчика") +
          " через " +
          Math.max(1, Math.ceil(hours)) +
          " ч.",
  };
}
function deadlineHTML(r) {
  let d = deadlineState(r);
  return d
    ? `<span class="deadline-alert ${d.late ? "" : "soon"}">◷ ${esc(d.text)}</span>`
    : "";
}
function draftMark(r) {
  return quoteDrafts[r.id]
    ? '<span class="draft-marker"> · Черновик</span>'
    : "";
}
function editTermsButton(r) {
  return r.owner && r.kind === "app" && r.status === "wait"
    ? '<button type="button" class="secondary edit-terms" data-edit-terms="' +
        esc(r.displayId || r.id) +
        '">Изменить условия до оплаты</button>'
    : "";
}
function financialHistory(r) {
  return (r.financialHistory || [])
    .map(
      (h) =>
        `<div class="history-fin"><b>${esc(h.label)}</b><br><small>${esc(h.time)}</small><p>${h.before ? "Было: " + rub(h.before.amount) + " / исполнителю " + rub(h.before.payout) + " / маржа " + rub(h.before.amount - h.before.payout) + "<br>" : ""}Стало: ${rub(h.after.amount)} / исполнителю ${rub(h.after.payout)} / маржа ${rub(h.after.amount - h.after.payout)}</p></div>`,
    )
    .join("");
}
function nextOrderId() {
  return (
    "О-" +
    (Math.max(
      0,
      ...Object.values(quoteDrafts).map(
        (x) => Number((x.number || "").split("-")[1]) || 0,
      ),
      ...rows.flatMap((x) => [
        x.kind === "order" ? Number(x.id.split("-")[1]) || 0 : 0,
        Number((x.pendingOrderId || "").split("-")[1]) || 0,
      ]),
    ) +
      1)
  );
}
function unusedDemoDue(r) {
  if (r.customerDeadline) return r.customerDeadline;
  let m = (r.due || "").match(/(\d{1,2}) дек\., (\d{2}:\d{2})/);
  if (m) return `2026-12-${m[1].padStart(2, "0")}T${m[2]}`;
  let t = (r.due || "").match(/Сегодня, (\d{2}:\d{2})/);
  return t ? "2026-12-08T" + t[1] : "";
}
function demoDue(r) {
  return r.customerDeadline || "";
}
function fmtDue(d) {
  let [date, time] = d.split("T");
  let [y, m, day] = date.split("-");
  return `${Number(day)} ${["янв.", "фев.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сен.", "окт.", "ноя.", "дек."][Number(m) - 1]} ${y}, ${time}`;
}
function quoteFields(r) {
  return `<div class="quote-draft-state" id="quoteDraftState" aria-live="polite"></div><div class="quote-grid"><div class="quote-col"><section class="quote-group"><h3><i>01</i> Данные заказа</h3><div class="quote-meta"><div><small>Заказчик</small><b>${esc(r.person)}</b></div><div><small>Тип работы · из заявки</small><b>${esc(r.workType || "Не указан")}</b></div></div><label for="orderTitle">Название заказа *</label><input id="orderTitle" required value="${esc(r.title)}"><label for="orderDesc">Техническое задание *</label><textarea id="orderDesc" rows="3" required>${esc(r.desc)}</textarea><label for="orderFiles">Материалы заказчика</label>${r.files.map((f) => `<div class="file">▤ ${esc(f)}</div>`).join("") || '<p class="muted">Файлы пока не добавлены</p>'}<div id="draftFiles" class="field-note"></div><input id="orderFiles" type="file" multiple></section><section class="quote-group"><h3><i>02</i> Сроки выполнения</h3><div class="quote-dates"><div><label for="customerDeadline">Срок для заказчика *</label><input id="customerDeadline" type="datetime-local" value="${esc(demoDue(r))}" required></div><div><label for="executorDeadline">Срок для исполнителя</label><input id="executorDeadline" type="datetime-local" value="${esc(r.executorDeadline || "")}"><p class="field-note" id="deadlineHint">Если не указан — совпадает со сроком заказчика.</p></div></div><small>Часовой пояс: МСК</small></section></div><div class="quote-col"><section class="quote-group"><h3><i>03</i> Финансовые условия</h3><div id="budgetModeControls" hidden><span>Расчёт стоимости</span><input id="budgetMode" type="hidden" value="fixed"><div class="payment-mode-buttons" role="group" aria-label="Расчёт стоимости"><button type="button" class="secondary" data-budget-mode="fixed">Общий бюджет</button><button type="button" class="secondary" data-budget-mode="stages">Сумма этапов</button></div><p id="budgetModeHint" class="field-note"></p></div><div class="quote-fin-fields"><div><label for="price">Платит заказчик, ₽ *</label><input id="price" type="number" min="1" step="1" placeholder="0" value="${r.amount || ""}" required></div><div><label for="fee">Получит исполнитель, ₽ *</label><input id="fee" type="number" min="0" step="1" placeholder="0" value="${r.payout || ""}" required disabled></div></div><p class="field-note" id="feeHint">Сначала укажите цену заказчика.</p><div class="receipt" id="marginPreview"><small>Маржа до расходов</small><strong>—</strong></div><p id="lowMargin" class="low-margin" hidden></p></section><section class="quote-group"><h3><i>04</i> Оплата</h3><div id="stageModeHost"></div><label class="verify-check"><input id="requireAcceptance" type="checkbox" checked><span>Заказчик должен принять цену и график до отправки реквизитов</span></label><div class="req-macro-head"><label for="req">Реквизиты для заказчика *</label><button type="button" class="secondary" id="manageReqMacros" aria-expanded="false" aria-controls="reqMacroPanel">⚙ Макросы</button></div><div class="req-macro-list" id="reqMacroList" aria-label="Шаблоны реквизитов"></div><div id="reqMacroPanel" hidden></div><textarea id="req" required placeholder="Выберите макрос или введите реквизиты вручную">${esc(r.requisites || "")}</textarea><p class="req-macro-hint">Проверьте реквизиты перед отправкой. После перевода заказчик прикладывает чек.</p></section><section class="quote-group"><h3><i>06</i> Комментарий к оплате</h3><label for="paymentComment">Сообщение заказчику (необязательно)</label><textarea id="paymentComment" rows="3" maxlength="2000" placeholder="Например: после оплаты приложите чек. Первый этап включает анализ материалов.">${esc(r.paymentComment || "")}</textarea><p class="field-note">Клиент увидит этот комментарий в форме оплаты. Он добавляется и к последующим платежам. Это не внутренняя заметка.</p></section></div><section class="quote-group stage-plan" id="stagePlan" hidden></section></div>`;
}
function updateMargin() {
  syncStageBudgetMode();
  const priceEl = $("price"),
    feeEl = $("fee"),
    price = Number(priceEl.value),
    fee = Number(feeEl.value),
    priceOK = priceEl.validity.valid && price > 0;
  feeEl.disabled = !priceOK;
  feeEl.max = priceOK ? String(price) : "";
  feeEl.setCustomValidity(
    priceOK && fee > price
      ? "Вознаграждение не может превышать цену заказа"
      : "",
  );
  let valid = priceOK && feeEl.validity.valid && feeEl.value !== "" && fee >= 0;
  $("feeHint").textContent = !priceOK
    ? "Сначала укажите цену заказчика."
    : fee > price
      ? "Вознаграждение не может превышать цену заказчика."
      : "Вознаграждение фиксируется до рассылки.";
  $("marginPreview").innerHTML =
    `<small>Маржа до расходов</small><strong>${valid ? rub(price - fee) + " · " + (((price - fee) / price) * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + "%" : "—"}</strong>${valid ? `<div class="margin-bar" aria-hidden="true"><span style="width:${(100 * fee) / price}%"></span><b style="width:${(100 * (price - fee)) / price}%"></b></div>` : ""}`;
  $("lowMargin").hidden = !(valid && (price - fee) / price < 0.2);
  $("lowMargin").textContent =
    "Низкая маржа: менее 20%. Проверьте экономику заказа (не блокирует).";
  validateQuote();
}
function validateQuote() {
  const c = $("customerDeadline"),
    e = $("executorDeadline");
  e.max = c.value || "";
  e.setCustomValidity(
    e.value && c.value && e.value > c.value
      ? "Срок исполнителя не может быть позже срока заказчика"
      : "",
  );
  $("deadlineHint").textContent =
    e.value && c.value && e.value > c.value
      ? "Укажите срок не позже срока заказчика."
      : e.value
        ? "Отдельный срок для исполнителя."
        : "Если не указан — совпадает со сроком заказчика.";
  const required = [
    ["orderTitle", "название"],
    ["orderDesc", "ТЗ"],
    ["customerDeadline", "срок заказчика"],
    ["price", "цену заказчика"],
    ["fee", "вознаграждение"],
    ["req", "реквизиты"],
  ];
  let missing = required
    .filter(
      ([id]) => !$(id).value.trim() || !$(id).validity.valid || $(id).disabled,
    )
    .map((x) => x[1]);
  if (!e.validity.valid) missing.push("корректный срок исполнителя");
  if (!validateStagePlan()) missing.push("корректный график этапов");
  $("confirm").disabled = missing.length > 0;
  $("quoteFooter").textContent = missing.length
    ? "Заполните: " + missing.join(", ")
    : "Все обязательные поля заполнены";
  refreshQuoteSections();
  return !missing.length;
}

function setupQuoteSections() {
  const groups = [
    ...$("fields").querySelectorAll(".quote-col > .quote-group"),
    $("stagePlan"),
  ];
  const order = ["data", "dates", "money", "pay", "comment", "stages"];
  groups.forEach((g, i) => {
    const h = g.querySelector("h3"),
      d = document.createElement("details"),
      sum = document.createElement("summary"),
      body = document.createElement("div");
    d.className = "quote-fold";
    d.dataset.quoteBlock = order[i];
    sum.className = "quote-summary";
    body.className = "quote-body";
    sum.innerHTML = `<span class="quote-step">${h.querySelector("i")?.textContent || ""}</span><span class="quote-summary-text"><b>${esc(h.textContent.replace(/^\d+\s*/, ""))}</b><small data-quote-sub></small></span><span data-quote-state class="quote-state"></span><span class="quote-chevron" aria-hidden="true"></span>`;
    h.remove();
    while (g.firstChild) body.append(g.firstChild);
    d.append(sum, body);
    g.append(d);
  });
  const grid = $("fields").querySelector(".quote-grid");
  const comment = groups[4];
  grid.append(comment);
  grid.insertBefore($("stagePlan"), comment);
  const progress = document.createElement("div");
  progress.id = "quoteProgress";
  progress.className = "quote-progress";
  $("quoteDraftState").after(progress);
  // Open any collapsed block containing an invalid field (including keyboard submissions).
  $("form").addEventListener(
    "invalid",
    (e) => {
      let d = e.target.closest("details");
      while (d) {
        d.open = true;
        d = d.parentElement.closest("details");
      }
    },
    true,
  );
}
function refreshQuoteSections() {
  if (!$("quoteProgress")) return;
  const ok = (id) => {
    let el = $(id);
    return !!el && el.value.trim() && el.validity.valid && !el.disabled;
  };
  const c = $("customerDeadline"),
    e = $("executorDeadline"),
    p = Number($("price").value),
    f = Number($("fee").value),
    multi = $("paymentMode").value === "stages";
  const checks = {
    data: !!(ok("orderTitle") && ok("orderDesc")),
    dates: !!(ok("customerDeadline") && e.validity.valid),
    money: !!(ok("price") && ok("fee")),
    pay: !!ok("req"),
    stages: !multi || !$("stageError").textContent.trim(),
    comment: true,
  };
  const summary = {
    data: $("orderTitle").value.trim() || "Название и ТЗ",
    dates: c.value ? fmtDue(c.value) : "Укажите срок заказчика",
    money: checks.money
      ? `${rub(p)} · исполнителю ${rub(f)} · маржа ${rub(p - f)}`
      : "Цена и вознаграждение",
    pay:
      (multi ? "По этапам" : $("paymentMode").value === "fifty_fifty" ? "50% / 50%" : "Единовременно") +
      (checks.pay ? " · реквизиты заполнены" : " · нужны реквизиты"),
    stages: `${readStagePlan().length} этапов · ${checks.stages ? "график готов" : "проверьте сроки и суммы"}`,
    comment: $("paymentComment").value.trim()
      ? "Комментарий добавлен"
      : "Необязательно",
  };
  let keys = ["data", "dates", "money", "pay", ...(multi ? ["stages"] : [])],
    done = keys.filter((k) => checks[k]).length;
  $("quoteProgress").innerHTML =
    `<div><b>${done} из ${keys.length} обязательных блоков готовы</b><small>${done === keys.length ? "Можно выставить оплату" : "Раскройте незаполненные разделы"}</small></div><div class="quote-progress-track"><i style="width:${(100 * done) / keys.length}%"></i></div>`;
  document.querySelectorAll("[data-quote-block]").forEach((d) => {
    let k = d.dataset.quoteBlock;
    d.dataset.ready = checks[k] ? "yes" : "no";
    d.querySelector("[data-quote-sub]").textContent = summary[k];
    let state = d.querySelector("[data-quote-state]");
    state.textContent =
      k === "comment"
        ? $("paymentComment").value.trim()
          ? "Добавлен"
          : "Необязательно"
        : checks[k]
          ? "Готово"
          : "Заполнить";
    state.classList.toggle("is-ready", checks[k] && k !== "comment");
  });
}
function openInitialQuoteSection() {
  const d = [...document.querySelectorAll("[data-quote-block]")].find(
    (x) => x.dataset.ready === "no" && !x.closest("[hidden]"),
  );
  if (d) d.open = true;
}
function sendCustomerDemo(r, text) {
  chatMessages(r, "customer").push({
    text,
    me: true,
    time: new Date().toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
    }),
  });
  delete scrollByChat[chatKey(r, "customer")];
}
function sendInitialInvoice(r, edit) {
  const st = currentStage(r),
    id = r.pendingOrderId || r.id;
  const text = `Заказ ${id} · ${r.title}${st ? "\nЭтап 1/" + r.paymentStages.length + ": " + st.name : ""}\nК оплате: ${rub(st?.price ?? r.amountDue ?? r.amount)}\n${r.requisites}${r.paymentComment ? "\nКомментарий менеджера: " + r.paymentComment : ""}\nПосле оплаты приложите чек.`;
  if (st) st.invoiceText = text;
  sendCustomerDemo(
    r,
    `[${edit ? "Обновлённая" : "Новая"} форма оплаты · демо]\n${text}`,
  );
  specLog(
    r,
    edit ? "Обновлена форма оплаты (демо)" : "Выставлена форма оплаты (демо)",
  );
}
function verifyFields(r) {
  const st = currentStage(r),
    expected = st?.price ?? r.amount,
    receipt = !st ? r.files.find((f) => /чек/i.test(f)) : st.receiptName;
  return `<div class="verify-context"><div><small>${esc(r.pendingOrderId || r.id)} · ${esc(r.person)}</small><b>${esc(r.title)}</b>${st ? `<small>Этап ${(r.stageIndex || 0) + 1}/${r.paymentStages.length} · ${esc(st.name)}</small>` : ""}</div><div class="verify-wait">Чек на проверке</div></div><div class="verify-grid"><section class="verify-pane"><h3>Платёж заказчика</h3><small>Ожидаемая сумма</small><strong class="verify-amount">${rub(expected)}</strong><div><b>Документы платежа · ${receiptIds(r).length}</b>${fileStack(receiptIds(r))}<small>Сумма сверяется по всем переводам, а не по одному чеку.</small></div><details class="verify-req"><summary>Реквизиты для сверки</summary><p>${esc(r.requisites || "Реквизиты не сохранены в демонстрационной записи.")}</p></details>${r.paymentComment ? `<div class="field-note">Комментарий к оплате: ${esc(r.paymentComment)}</div>` : ""}</section><section class="verify-pane"><h3>Решение менеджера</h3><select id="decision" hidden><option value="accept">Подтвердить</option><option value="reject">Отклонить</option></select><div class="verify-decisions" role="group" aria-label="Решение"><button type="button" class="secondary" data-verify-choice="accept">✓ Подтвердить</button><button type="button" class="secondary" data-verify-choice="reject">× Отклонить</button></div><div id="verifyAccept"><label for="actualAmount">Фактически поступило, ₽ *</label><input id="actualAmount" type="number" min="1" step="1" placeholder="Введите сумму"><p class="field-note" id="verifyDifference"></p><label class="verify-check"><input id="verifyBank" type="checkbox"><span>Проверено поступление средств по реквизитам, а не только изображение чека</span></label></div><div id="verifyReject" hidden><label for="reason">Причина отклонения *</label><textarea id="reason" rows="3" placeholder="Например: сумма не совпадает"></textarea><small>Причина будет отправлена заказчику.</small></div><p class="hint" id="verifyHint"></p></section></div>`;
}
let verifyRow = null;
function initVerify(r) {
  verifyRow = r;
  if ($("receiptDemoInput"))
    $("receiptDemoInput").onchange = (e) => {
      if (!e.target.files.length) return;
      const ids = registerFiles(e.target.files);
      receiptIds(r).push(...ids);
      chatMessages(r, "customer").push({
        text: "Дополнительные документы к оплате (демо)",
        me: false,
        fileIds: ids,
        time: nowFileTime(),
      });
      const values = {
        amount: $("actualAmount").value,
        bank: $("verifyBank").checked,
        decision: $("decision").value,
        reason: $("reason").value,
      };
      $("fields").innerHTML = verifyFields(r);
      initVerify(r);
      $("actualAmount").value = values.amount;
      $("verifyBank").checked = values.bank;
      $("decision").value = values.decision;
      $("reason").value = values.reason;
      refreshVerify();
    };
  $("fields").onclick = (e) => {
    let b = e.target.closest("[data-verify-choice]");
    if (!b) return;
    $("decision").value = b.dataset.verifyChoice;
    refreshVerify();
  };
  $("fields").oninput = $("fields").onchange = refreshVerify;
  refreshVerify();
}
function refreshVerify() {
  if (!$("verifyAccept") || !verifyRow) return false;
  const r = verifyRow,
    accept = $("decision").value === "accept",
    expected = currentStage(r)?.price ?? r.amountDue ?? r.amount,
    actual = Number($("actualAmount").value),
    actualEntered = $("actualAmount").value !== "" && Number.isFinite(actual) && actual > 0,
    same = actualEntered && actual === expected;
  $("verifyAccept").hidden = !accept;
  $("verifyReject").hidden = accept;
  $("actualAmount").disabled = !accept;
  $("verifyBank").disabled = !accept;
  $("reason").disabled = accept;
  $("reason").required = !accept;
  $("reason").setCustomValidity("");
  document.querySelectorAll("[data-verify-choice]").forEach((b) => {
    let active = b.dataset.verifyChoice === $("decision").value;
    b.classList.toggle("chosen", active);
    b.setAttribute("aria-pressed", String(active));
  });
  $("verifyDifference").textContent = !actualEntered
    ? "Сверьте с фактическим поступлением."
    : same
      ? "Сумма совпадает."
      : actual < expected
        ? `Недоплата ${rub(expected - actual)}. Платёж будет частичным, заказчику уйдёт сумма доплаты.`
        : `Переплата ${rub(actual - expected)}. Излишек будет учтён отдельно.`;
  $("verifyDifference").classList.toggle(
    "bad",
    !actualEntered && $("actualAmount").value !== "",
  );
  $("verifyHint").textContent = accept
    ? r.kind === "app"
      ? "После подтверждения заказ перейдёт в поиск исполнителя."
      : "После подтверждения откроется выполнение или поиск исполнителя этапа."
    : "Карточка вернётся в ожидание оплаты. Причина будет видна заказчику.";
  let valid = accept
    ? actualEntered && $("verifyBank").checked
    : !!$("reason").value.trim();
  $("confirm").disabled = !valid;
  $("confirm").textContent = accept ? "Подтвердить оплату" : "Отклонить чек";
  $("confirm").classList.toggle("reject-submit", !accept);
  return valid;
}
let action = "";
function showModal(edit = false) {
  let r = get();
  if (!r) return;
  if (r.status === "payout" && r.paymentStages) {
    openPayout(r, pendingPayouts(r)[0]?.i);
    return;
  }
  if (r.status === "assign" && currentStage(r)?.revisionState === "search") {
    toast("Откройте поиск конкретного этапа в блоке «Этапы и платежи»");
    return;
  }
  if (r.status === "agree" && currentStage(r)?.revisionState === "pending") {
    toast("Согласуйте новую редакцию в блоке «Этапы и платежи»");
    return;
  }
  quoteEdit =
    edit === true && r.kind === "app" && r.status === "wait" && r.owner;
  quoteRow = null;
  action = quoteEdit ? "quote" : r.status;
  $("modal").classList.toggle("quote-modal", action === "quote");
  $("modal").classList.toggle("verify-modal", action === "verify");
  $("quoteFooter").hidden = action !== "quote";
  $("saveQuoteDraft").hidden = action !== "quote";
  $("confirm").disabled = false;
  $("confirm").classList.remove("reject-submit");
  $("modalTitle").textContent = info[action][1];
  if (action === "quote")
    $("modalTitle").innerHTML =
      (quoteEdit ? "Изменить условия " : "Сформировать заказ ") +
      '<span style="color:var(--blue)">' +
      esc(reserveQuote(r)) +
      "</span><small>Из заявки " +
      esc(r.displayId || r.id) +
      " · " +
      esc(r.person) +
      " · номер резервируется в черновике</small>";
  $("confirm").textContent = "Подтвердить";
  let fields = {
    new: "<p>Заявка будет закреплена за вами.</p>",
    quote: quoteFields(r),
    verify: verifyFields(r),
    review: `<p>${currentStage(r) ? "Результат этапа " + (r.stageIndex + 1) + " · " + esc(currentStage(r).name) : "Последняя версия работы · 2 файла (демо)"}</p>${currentStage(r) ? (currentStage(r).results || []).map((f) => `<div class="file">▤ ${esc(f)}</div>`).join("") : '<div class="file">▤ Отчёт_v2.pdf</div><div class="file">▤ Данные.xlsx</div>'}<label for="decision">Решение</label><select id="decision"><option value="accept">Принять работу</option><option value="reject">Вернуть на доработку</option></select><label for="reason">Комментарий</label><textarea id="reason" placeholder="Обязательно при доработке"></textarea><p class="hint">Принятие работы не отправляет её заказчику.</p>`,
    assign: `<div class="receipt"><small>Предложение исполнителю</small><strong>${rub(r.paymentStages ? r.paymentStages.filter((x, i) => i >= (r.stageIndex || 0) && !x.assignee).reduce((a, x) => a + x.fee, 0) : r.payout)}</strong><small>${esc(r.title)} · ${esc(r.executorDeadline ? fmtDue(r.executorDeadline) : r.due)}</small></div><p>${esc(r.desc)}</p>${r.paymentStages ? `<p>График вознаграждения исполнителя:</p>${r.paymentStages.map((x, i) => (i >= (r.stageIndex || 0) && !x.assignee ? `<div class="file">${i + 1}. ${esc(x.name)} · ${rub(x.fee)} · ${esc(fmtDue(x.execDue))}</div>` : "")).join("")}` : ""}${(r.excluded || []).length ? `<p class="hint">Исключены из рассылки этого заказа: ${esc(r.excluded.join(", "))}</p>` : ""}<label for="candidate">Демо: кто из исполнителей самостоятельно взял заказ</label><select id="candidate" required><option value="">Выберите для симуляции</option>${eligible(
      r,
    )
      .map((n) => `<option>${esc(n)}</option>`)
      .join(
        "",
      )}</select><p class="hint">Это симуляция отклика со стороны исполнителя, не назначение менеджером.</p>`,
    found: `<p><b>${esc(r.executor || "—")}</b> самостоятельно взял заказ за ${rub(r.payout)}.</p><p>Демо: началось обсуждение ТЗ. Подтверждение кандидатуры не требуется.</p>`,
    agree: `<p>Отказать исполнителю <b>${esc(r.executor || "—")}</b>?</p><p>Заказ вернётся в поиск автоматически. Этот исполнитель больше не получит предложение по данному заказу. Вознаграждение и стоимость останутся прежними.</p><label for="reason">Причина отказа (внутренняя)</label><textarea id="reason" required></textarea>`,
    ready:
      '<p>Сначала отправьте материалы заказчику в переписке.</p><label><input id="checked" type="checkbox" required style="width:auto"> Материалы переданы заказчику</label>',
    payout: `<p>Сумма выплаты: <b>${rub(currentStage(r)?.fee ?? r.payout)}</b></p><label for="receipt">Чек перевода (демо-файл)</label><input id="receipt" type="file" accept="image/*,.pdf" multiple required><div id="ordinaryPayoutPreview"></div><label><input id="checked" type="checkbox" required style="width:auto"> Перевод выполнен</label><p class="hint">${currentStage(r) && r.stageIndex + 1 < r.paymentStages.length ? "После выплаты откроется ожидание оплаты следующего этапа." : "Заказ перейдёт в архив."}</p>`,
    refund: `<p>Сумма возврата: <b>${money(r.amount)}</b></p><label><input id="checked" type="checkbox" required style="width:auto"> Деньги возвращены заказчику</label>`,
  };
  $("fields").oninput = $("fields").onchange = $("fields").onclick = null;
  $("fields").innerHTML = fields[action] || "";
  if (action === "verify") initVerify(r);
  if (action === "quote") {
    quoteRow = r;
    quoteFileNames = [];
    const saved = quoteDrafts[r.id];
    initStageForm(r, saved && saved.edit === quoteEdit ? saved.values : null);
    setupQuoteSections();
    quoteInitial = quoteValues();
    if (saved && saved.edit === quoteEdit) {
      quoteFileNames = saved.files || [];
      for (const id of quoteIds)
        if (id in saved.values) {
          if (id === "requireAcceptance") {
            $(id).checked =
              saved.values[id] === true ||
              saved.values[id] === "on" ||
              saved.values[id] === "true";
          } else {
            $(id).value = saved.values[id];
          }
        }
      $("quoteDraftState").textContent = "Восстановлен черновик";
    } else
      $("quoteDraftState").textContent = "Черновик сохраняется автоматически";
    $("draftFiles").textContent = quoteFileNames.length
      ? "Из черновика (имена, не содержимое): " + quoteFileNames.join(", ")
      : "";
    initReqMacros(r);
    if (saved && saved.edit === quoteEdit && saved.values.reqTemplate)
      $("req").dataset.template = saved.values.reqTemplate;
    else if (quoteEdit && !saved && r.requisitesTemplate)
      $("req").dataset.template = r.requisitesTemplate;
    const sync = () => {
      updateMargin();
      saveQuoteDraft();
    };
    $("fields").oninput = sync;
    $("fields").onchange = sync;
    $("fields").onclick = () =>
      queueMicrotask(() => {
        if (action === "quote" && $("price") && $("modal").open) sync();
      });
    updateMargin();
    openInitialQuoteSection();
    $("confirm").textContent = quoteEdit
      ? "Сохранить и обновить оплату"
      : "Сформировать и выставить оплату";
  }
  if (action === "agree")
    $("confirm").textContent = "Отказать и вернуть в поиск";
  if (["found", "assign"].includes(action))
    $("confirm").textContent = "Симулировать событие";
  $("modal").showModal();
}
$("form").onsubmit = (e) => {
  e.preventDefault();
  let r = get();
  if (!r) return;
  let decision = $("decision")?.value;
  let reason = $("reason")?.value.trim();
  if (action === "verify" && !refreshVerify()) return;
  if (decision === "reject" && !reason) {
    $("reason").setCustomValidity("Укажите причину");
    $("reason").reportValidity();
    $("reason").oninput = () => $("reason").setCustomValidity("");
    return;
  }
  if (action === "new") {
    r.owner = true;
    r.managerId = managerId;
    r.status = "quote";
  } else if (action === "quote") {
    if (!validateQuote()) return;
    captureMaterials(r);
    if (quoteEdit && r.status !== "wait") return;
    const before = quoteEdit ? { amount: r.amount, payout: r.payout } : null;
    const oldPlan = JSON.stringify(r.paymentStages || []);
    r.pendingOrderId = reserveQuote(r);
    r.title = $("orderTitle").value.trim();
    r.customerDeadline = $("customerDeadline").value;
    r.executorDeadline = $("executorDeadline").value || r.customerDeadline;
    r.due = fmtDue(r.customerDeadline);
    r.amount = Number($("price").value);
    r.payout = Number($("fee").value);
    r.desc = $("orderDesc").value.trim();
    r.requisites = $("req").value.trim();
    r.paymentComment = $("paymentComment").value.trim();
    r.requisitesTemplate = $("req").dataset.template || "";
    r.paymentStages =
      $("paymentMode").value === "stages"
        ? readStagePlan().map((x) => ({
            ...x,
            price: Number(x.price),
            fee: Number(x.fee),
            paid: false,
            paidOut: false,
            accepted: false,
            issued: false,
            results: [],
          }))
        : null;
    r.stageIndex = 0;
    if (oldPlan !== JSON.stringify(r.paymentStages || []))
      (r.events || (r.events = [])).push(
        "График этапов: " +
          (r.paymentStages
            ? r.paymentStages
                .map(
                  (x, i) =>
                    `${i + 1}. ${x.name}: ${rub(x.price)} / ${rub(x.fee)}; сроки ${fmtDue(x.execDue)} / ${fmtDue(x.clientDue)}`,
                )
                .join("; ")
            : "Единовременная оплата"),
      );
    r.files = [...new Set([...r.files, ...quoteNames()])];
    r.status = "wait";
    const after = { amount: r.amount, payout: r.payout };
    if (
      !before ||
      before.amount !== after.amount ||
      before.payout !== after.payout
    )
      (r.financialHistory || (r.financialHistory = [])).push({
        label: quoteEdit
          ? "Изменены финансовые условия до оплаты"
          : "Первоначальные финансовые условия",
        time:
          new Date().toLocaleString("ru-RU", { timeZone: "Europe/Moscow" }) +
          " МСК",
        before,
        after,
      });
    sendInitialInvoice(r, quoteEdit);
    clearQuoteDraft(r);
    quoteRow = null;
  } else if (action === "verify") {
    if (decision === "accept") {
      if (currentStage(r)) {
        currentStage(r).paid = true;
        (r.events || (r.events = [])).push(
          "Подтверждена оплата этапа " +
            (r.stageIndex + 1) +
            ": " +
            rub(currentStage(r).price),
        );
      }
      if (r.kind === "order" && currentStage(r)) {
        syncStageExecutor(r);
        r.status = r.executor
          ? currentStage(r).revisionState === "pending"
            ? "agree"
            : "work"
          : "assign";
      } else {
        r.kind = "order";
        r.status = "assign";
        let oldId = r.id;
        r.id = r.pendingOrderId || nextOrderId();
        for (let store of [drafts, attachments, logs])
          for (let role of ["customer", "executor"]) {
            let oldKey = oldId + "|" + role;
            if (oldKey in store) {
              store[chatKey(r, role)] = store[oldKey];
              delete store[oldKey];
            }
          }
        for (let store of [notesByOrder, noteDrafts])
          if (oldId in store) {
            store[r.id] = store[oldId];
            delete store[oldId];
          }
        unreadByRole[r.id] = unreadByRole[oldId];
        delete unreadByRole[oldId];
        selected = r.id;
      }
    } else {
      r.status = "wait";
      sendCustomerDemo(
        r,
        "Чек отклонён. Причина: " +
          reason +
          ". Пожалуйста, пришлите корректный чек.",
      );
    }
  } else if (action === "assign") {
    let c = $("candidate").value;
    if (!c || !eligible(r).includes(c)) return;
    r.executor = c;
    if (currentStage(r)) {
      const st = currentStage(r);
      st.assignee = c;
      st.revisionState = "accepted";
      r.paymentStages.slice(r.stageIndex + 1).forEach((x) => {
        if (!x.assignee && !x.revisionState) x.assignee = c;
      });
    }
    r.status = "found";
    (r.events || (r.events = [])).push(
      "Исполнитель " +
        c +
        " самостоятельно принял предложение на " +
        rub(r.payout),
    );
  } else if (action === "found") {
    r.status = "agree";
  } else if (action === "agree") {
    if (!reason) return;
    rejectExecutor(r, reason);
  } else if (action === "review") {
    r.status = decision === "accept" ? "ready" : "revision";
    if (decision === "reject") r.revisionNote = reason;
  } else if (action === "ready") {
    if (currentStage(r)) currentStage(r).issued = true;
    r.status = "delivered";
  } else if (action === "payout" && currentStage(r)) {
    const st = currentStage(r);
    if (!st.paid || !st.accepted || !st.issued) return;
    st.paidOut = true;
    (r.events || (r.events = [])).push(
      "Выплата этапа " + (r.stageIndex + 1) + ": " + rub(st.fee),
    );
    if (r.stageIndex + 1 < r.paymentStages.length) {
      r.stageIndex++;
      syncStageExecutor(r);
      r.status = "wait";
      (r.events || (r.events = [])).push("Ожидается оплата следующего этапа");
    } else r.status = "closed";
  } else if (action === "payout" || action === "refund") r.status = "closed";
  r.events = [
    ...(r.events || ["Запись создана"]),
    `${info[action][1]}${reason ? " — " + reason : ""}`,
  ];
  $("modal").close();
  toast("Действие выполнено в прототипе");
  if (!visible().some((x) => x.id === r.id)) {
    page = inApps(r) ? "apps" : "orders";
    filter = r.status === "closed" ? "archive" : inApps(r) ? "all" : "active";
    (isBoard() ? boardFilters : listFilters)[page] = filter;
    search = "";
    $("search").value = "";
  }
  if (isBoard()) {
    stageFocus[page] = stageFor(r)?.id || "pay";
    mobileDetail = false;
    tab = "overview";
  }
  const resume = chatActionPending;
  chatActionPending = false;
  if (resume) {
    selected = r.id;
    tab = "chat";
    mobileDetail = true;
    if (!roleName(r, chatRole)) chatRole = "customer";
  }
  render();
};
$("saveQuoteDraft").onclick = () => {
  saveQuoteDraft(true);
  quoteRow = null;
  chatActionPending = false;
  $("modal").close();
  render();
};
$("cancel").onclick = () => {
  saveQuoteDraft();
  quoteRow = null;
  chatActionPending = false;
  $("modal").close();
  render();
};
$("modal").addEventListener("cancel", () => {
  saveQuoteDraft();
  quoteRow = null;
  chatActionPending = false;
});
$("search").oninput = (e) => {
  search = e.target.value;
  render();
};
document.addEventListener("click", (e) => {
  let b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.editTerms) {
    selected = b.dataset.editTerms;
    chatActionPending = tab === "chat";
    showModal(true);
  } else if (b.dataset.view) {
    if (page === "finance") return;
    let was = isBoard();
    (was ? boardFilters : listFilters)[page] = filter;
    views[page] = b.dataset.view;
    filter = (isBoard() ? boardFilters : listFilters)[page] || "all";
    selected = null;
    tab = "overview";
    mobileDetail = false;
    render();
  } else if (b.hasAttribute("data-execution")) {
    expandedExecution = !expandedExecution;
    stageFocus[page] = expandedExecution ? "assign" : "work";
    render();
  } else if (b.dataset.stage) {
    stageFocus[page] = b.dataset.stage;
    const sc = $("boardScroll"),
      lane = $("lane-" + b.dataset.stage);
    if (sc && lane)
      sc.scrollTo({
        left: lane.offsetLeft - sc.offsetLeft,
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
      });
    document
      .querySelectorAll("[data-stage]")
      .forEach((x) => x.classList.toggle("active", x === b));
  } else if (b.dataset.nextRow) {
    selected = b.dataset.nextRow;
    mobileDetail = true;
    tab = "overview";
    render();
    showModal();
  } else if (b.dataset.nav) navigate(b.dataset.nav);
  else if (b.dataset.metric)
    navigate(
      ["unread", "deadline"].includes(b.dataset.metric)
        ? "tasks"
        : b.dataset.metric === "verify"
          ? "finance"
          : "orders",
      b.dataset.metric,
    );
  else if (b.dataset.filter) {
    filter = b.dataset.filter;
    (isBoard() ? boardFilters : listFilters)[page] = filter;
    stageFocus[page] = null;
    selected = null;
    tab = page === "finance" ? "finance" : "overview";
    mobileDetail = false;
    render();
  } else if (b.dataset.quickRow) {
    selected = b.dataset.quickRow;
    openChat(b.dataset.quickRole);
  } else if (b.dataset.row) {
    selected = b.dataset.row;
    mobileDetail = true;
    let r = get();
    chatRole =
      lastRole[r.id] ||
      (unreadRole(r, "executor") && !unreadRole(r, "customer")
        ? "executor"
        : "customer");
    tab =
      page === "chats" ? "chat" : page === "finance" ? "finance" : "overview";
    render();
  } else if (b.dataset.openChat) {
    openChat(b.dataset.openChat);
  } else if (b.dataset.chatRole) {
    openChat(b.dataset.chatRole);
  } else if (b.dataset.tab) {
    if (b.dataset.tab === "chat") {
      openChat(lastRole[get().id] || "customer");
    } else {
      tab = b.dataset.tab;
      renderDetail();
    }
  } else if (b.id === "back") {
    mobileDetail = false;
    tab = "overview";
    render();
  } else if (b.id === "chatBack") {
    tab = "overview";
    mobileDetail = false;
    render();
  } else if (b.id === "chatCard") {
    tab = "overview";
    mobileDetail = true;
    renderDetail();
  } else if (b.id === "simulateStart") {
    let r = get();
    if (r?.status === "agree") {
      startWork(r);
      render();
    }
  } else if (b.id === "simulateResult") {
    let r = get();
    if (!r || !["work", "revision"].includes(r.status)) return;
    r.status = "review";
    r.events = [...(r.events || []), "Демо: получена новая версия работы"];
    addStageResult(r);
    stageFocus[page] = "review";
    mobileDetail = false;
    render();
    toast("Демо: работа поступила на проверку");
  } else if (b.id === "next") showModal();
  else if (b.id === "exchat") openChat("executor");
});

function currentStage(r) {
  return r?.paymentStages?.[r.stageIndex || 0] || null;
}
function stageLabel(r) {
  return r.status === "closed"
    ? "Все этапы завершены"
    : `Этап ${(r.stageIndex || 0) + 1} из ${r.paymentStages.length}`;
}
function stageBadge(r) {
  if (!r.paymentStages) return "";
  return `<div class="stage-summary"><span>${stageLabel(r)} · оплачено ${r.paymentStages.filter((x) => x.paid).length}/${r.paymentStages.length}</span>${stageAlerts(r)}<div class="stage-bars">${r.paymentStages.map((x, i) => `<i class="${x.accepted ? (x.paidOut ? "complete" : "accepted") : i === (r.stageIndex || 0) ? "current" : ""}"></i>`).join("")}</div></div>`;
}
function stagePanelBase(r) {
  const st = currentStage(r);
  if (!st) return "";
  const paid = r.paymentStages.reduce((a, x) => a + (x.paid ? x.price : 0), 0),
    out = r.paymentStages.reduce((a, x) => a + (x.paidOut ? x.fee : 0), 0);
  return `<div class="stage-summary">${stageBadge(r)}<div class="stage-ledger"><div><span>Получено</span><b>${rub(paid)} / ${rub(r.amount)}</b></div><div><span>Выплачено</span><b>${rub(out)} / ${rub(r.payout)}</b></div><div><span>Разница поступлений и выплат</span><b>${rub(paid - out)}</b></div></div>${r.paymentStages
    .map((x, i) => {
      const cur = i === (r.stageIndex || 0),
        label = x.accepted
          ? x.paidOut
            ? "Завершён · выплачен"
            : "Принят · ожидает выплаты"
          : x.revisionState === "pending"
            ? "ТЗ на согласовании"
            : x.revisionState === "search"
              ? "Поиск исполнителя"
              : cur
                ? info[r.status][0]
                : "Ожидает";
      return `<details class="stage-record" ${cur ? "open" : ""}><summary><b>${i + 1}. ${esc(x.name)}</b><br><small>${esc(label)} · ${rub(x.price)}</small></summary><p>${esc(x.result)}</p><p>Исполнителю: <b>${rub(x.fee)}</b><br>Маржа: ${rub(x.price - x.fee)}<br>Срок исполнителя: ${esc(fmtDue(x.execDue))}<br>Срок заказчика: ${esc(fmtDue(x.clientDue))}</p><small>Оплата: ${x.paid ? "подтверждена" : "не получена"} · выдача: ${x.issued ? "выполнена" : "нет"} · выплата: ${x.paidOut ? "выполнена" : "нет"}</small>${x.results?.length ? `<p>${x.results.map(esc).join("<br>")}</p>` : ""}${stageRevisionControls(r, x, i)}${x.accepted && !x.paidOut ? `<button class="secondary" data-pay-stage="${i}" data-pay-order="${esc(r.id)}">Подтвердить выплату · ${rub(x.fee)}</button>` : ""}${x.invoiceText ? `<div class="stage-invoice"><small>Форма оплаты отправлена (демо)</small><br>${esc(x.invoiceText)}</div>` : ""}${cur && r.status === "wait" ? `<label class="field-note">Макрос реквизитов<select data-stage-macro><option value="">Только сумма и номер этапа</option>${reqMacros.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("")}</select></label><button class="secondary" data-stage-event="invoice" data-stage-order="${esc(r.id)}">Повторно подготовить реквизиты</button>` : ""}${cur && r.status === "delivered" ? `` : ""}</details>`;
    })
    .join("")}</div>`;
}
function addStageResult(r) {
  let st = currentStage(r);
  const f = st
    ? `Этап_${r.stageIndex + 1}_результат_v${(st.results || []).length + 1}.pdf`
    : "Результат_v" + (r.files.length + 1) + ".pdf";
  r.files.push(f);
  if (st) (st.results || (st.results = [])).push(f);
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-stage-event]");
  if (!b) return;
  const r = rows.find((x) => x.id === b.dataset.stageOrder),
    st = currentStage(r);
  if (!isMine(r) || !st) return;
  if (b.dataset.stageEvent === "invoice" && r.status === "wait") {
    const m = reqMacros.find(
      (x) =>
        x.id ===
        b.closest(".stage-record").querySelector("[data-stage-macro]").value,
    );
    const text = `${r.pendingOrderId || r.id} · Этап ${r.stageIndex + 1} из ${r.paymentStages.length}: ${st.name}\nК оплате: ${rub(st.price)}.\n${m ? m.text.replace(/\{(order|amount|customer)\}/g, (_, k) => ({ order: r.pendingOrderId || r.id, amount: st.price, customer: r.person })[k]) : "Уточните реквизиты перед отправкой."}`;
    selected = r.id;
    openChat("customer");
    insertMacro(r, "customer", text);
    return;
  } else if (b.dataset.stageEvent === "receipt" && r.status === "wait") {
    r.status = "verify";
    (r.events || (r.events = [])).push(
      "Демо: чек этапа " + (r.stageIndex + 1) + " получен",
    );
  } else if (
    b.dataset.stageEvent === "accept" &&
    r.status === "delivered" &&
    st.paid &&
    st.issued
  ) {
    acceptCurrentStage(r);
    return;
  } else if (b.dataset.stageEvent === "revision" && r.status === "delivered") {
    st.issued = false;
    st.accepted = false;
    r.status = "revision";
    (r.events || (r.events = [])).push(
      "Демо: заказчик запросил доработку этапа " + (r.stageIndex + 1),
    );
  } else return;
  render();
  toast("Событие этапа обновлено (демо)");
});
function quotePaymentAmount() {
  return $("paymentMode")?.value === "stages"
    ? readStagePlan()[0]?.price || ""
    : $("price").value;
}
function readStagePlan() {
  return Array.from(
    document.querySelectorAll("#stagePlan [data-stage-editor]"),
    (el) =>
      Object.fromEntries(
        Array.from(el.querySelectorAll("[data-stage-field]"), (f) => [
          f.dataset.stageField,
          f.value,
        ]),
      ),
  );
}
function defaultStage(i) {
  return {
    name: `Этап ${i + 1}`,
    result: "",
    price: "",
    fee: "",
    execDue: "",
    clientDue: "",
  };
}
function syncFinalStageDeadlines() {
  const editors = [...document.querySelectorAll("#stagePlan [data-stage-editor]")];
  if ($("stageDeadlineSummary")) $("stageDeadlineSummary").textContent = `Общие сроки · исполнитель — ${$("executorDeadline")?.value || $("customerDeadline")?.value ? fmtDue($("executorDeadline")?.value || $("customerDeadline")?.value) : "не задан"} · заказчик — ${$("customerDeadline")?.value ? fmtDue($("customerDeadline").value) : "не задан"}. Время московское.`;
  editors.forEach((editor, index) => {
    const last = index === editors.length - 1;
    for (const [field, source] of [["clientDue", "customerDeadline"], ["execDue", "executorDeadline"]]) {
      const input = editor.querySelector(`[data-stage-field="${field}"]`);
      input.readOnly = last;
      if (last) input.value = $(source)?.value || $("customerDeadline")?.value || "";
      input.max = $(source)?.value || $("customerDeadline")?.value || "";
    }
    let hint = editor.querySelector("[data-stage-date-hint]");
    if (!hint) {
      hint = document.createElement("p");
      hint.className = "stage-wide field-note";
      hint.dataset.stageDateHint = "";
      editor.querySelector(".stage-fields").append(hint);
    }
    hint.textContent = last ? "Финальный этап — сроки из раздела 2 «Сроки выполнения». Измените общий срок там, чтобы перенести завершение заказа." : "Сроки этого этапа должны идти после предыдущего и укладываться в общие сроки заказа из раздела 2.";
  });
}
function syncStageBudgetMode() {
  const active = $("paymentMode")?.value === "stages";
  const calculated = active && $("budgetMode")?.value === "stages";
  if (!$("price") || !$("fee")) return;
  $("price").readOnly = calculated;
  $("fee").readOnly = calculated;
  if (calculated) {
    const plan = readStagePlan();
    $("price").value = String(plan.reduce((sum, stage) => sum + Number(stage.price), 0));
    $("fee").value = String(plan.reduce((sum, stage) => sum + Number(stage.fee), 0));
  }
  if ($("budgetModeControls")) $("budgetModeControls").hidden = !active;
  if ($("budgetModeHint")) $("budgetModeHint").textContent = calculated
    ? "Итоги рассчитываются из цен и выплат этапов в разделе 5."
    : "Общая цена и выплата распределяются между этапами в разделе 5.";
  document.querySelectorAll("[data-budget-mode]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.budgetMode === ($("budgetMode")?.value || "fixed")));
  });
  document.querySelectorAll("#stageSplit, [data-stage-remainder]").forEach(button => { button.hidden = calculated; });
  if ($("stageBudgetExplanation")) $("stageBudgetExplanation").textContent = calculated
    ? "Укажите цену и выплату каждого этапа. Общие суммы в разделе «Финансовые условия» рассчитываются автоматически."
    : "Распределите бюджет из раздела «Финансовые условия» между этапами.";
}
function stageMarginCard(price, fee) {
  const margin = price - fee;
  const share = price > 0 ? Math.max(0, Math.min(100, fee / price * 100)) : 0;
  return `<div class="stage-margin-card"><div><span>Заказчик<strong>${rub(price)}</strong></span><span>Исполнитель<strong>${rub(fee)}</strong></span><span>Маржа до расходов<strong>${rub(margin)}${price > 0 ? ` · ${(margin / price * 100).toLocaleString("ru-RU", {maximumFractionDigits: 1})}%` : ""}</strong></span></div><div class="stage-margin-bar" aria-hidden="true"><i style="width:${share}%"></i></div></div>`;
}
function stageBudgetRow(label, total, allocated) {
  const remaining = total - allocated;
  const progress = total > 0 ? Math.max(0, Math.min(100, allocated / total * 100)) : 0;
  return `<div class="stage-budget-row ${remaining < 0 ? "over-budget" : ""}"><div><b>${label}</b><span>${rub(allocated)} из ${rub(total)}</span></div><progress max="100" value="${progress}" aria-label="Распределено — ${label}"></progress><small>${remaining < 0 ? `Превышение на ${rub(-remaining)}` : remaining > 0 ? `Осталось распределить ${rub(remaining)}` : "Распределено полностью"}</small></div>`;
}
function initStageForm(r, saved) {
  const mode = saved?.stageMode || (r.paymentStages ? "stages" : "fifty_fifty"),
    initial = saved?.stagePlan?.length
      ? saved.stagePlan
      : r.paymentStages || [];
  $("stageModeHost").innerHTML =
    `<div class="stage-mode"><span>Режим оплаты</span><select id="paymentMode" hidden><option value="single">Единовременно</option><option value="fifty_fifty">50% / 50%</option><option value="stages">По этапам</option></select><div class="payment-mode-buttons" role="group" aria-label="Режим оплаты">${[["single", "Единовременно"], ["fifty_fifty", "50% / 50%"], ["stages", "По этапам"]].map(([value, label]) => `<button type="button" class="secondary" data-payment-mode="${value}" aria-pressed="false">${label}</button>`).join("")}</div></div><p class="field-note" id="firstPayHint"></p>`;
  $("paymentMode").value = mode;
  $("budgetMode").value = saved?.budgetMode === "stages" ? "stages" : "fixed";
  $("budgetModeControls").onclick = event => {
    const button = event.target.closest("[data-budget-mode]");
    if (!button || button.dataset.budgetMode === $("budgetMode").value) return;
    if (button.dataset.budgetMode === "stages") {
      const plan = readStagePlan();
      const price = plan.reduce((sum, stage) => sum + Number(stage.price), 0);
      const fee = plan.reduce((sum, stage) => sum + Number(stage.fee), 0);
      if ((price !== Number($("price").value) || fee !== Number($("fee").value)) && !confirm(
        `Пересчитать бюджет по этапам?\nЗаказчик: ${rub(Number($("price").value))} → ${rub(price)}\nИсполнитель: ${rub(Number($("fee").value))} → ${rub(fee)}`
      )) return;
    }
    $("budgetMode").value = button.dataset.budgetMode;
    updateMargin();
    saveQuoteDraft();
  };

  $("stagePlan").innerHTML =
    `<h3><i>05</i> График этапов</h3><p class="field-note">Один заказ, отдельные этапы и расчёты. Первый этап оплачивается до поиска, каждый следующий — до начала выполнения. <span id="stageBudgetExplanation">Распределите бюджет из раздела «Финансовые условия» между этапами.</span></p><div id="stageBudget" aria-live="polite"></div><p id="stageDeadlineSummary" class="field-note"></p><button type="button" class="secondary" id="stageSpreadDates">Распределить сроки равномерно</button><div class="stage-controls"><label>Количество этапов<br><input id="stageCount" type="number" min="2" max="30" step="1" value="${initial.length >= 2 ? initial.length : 3}"></label><button type="button" class="secondary" id="stageResize">Применить количество</button><button type="button" class="secondary" id="stageSplit">Разделить суммы поровну</button></div><div id="stageEditors"></div><div id="stageTotals" class="stage-totals"></div><p id="stageError" class="stage-error" aria-live="polite"></p>`;
  function draw(plan) {
    $("stageEditors").innerHTML = plan
      .map(
        (x, i) =>
          `<details class="stage-editor" data-stage-editor ${i === 0 ? "open" : ""}><summary>Этап ${i + 1} · <span data-stage-summary>${esc(x.name || "Без названия")}</span></summary><div class="stage-fields"><div class="stage-wide"><label>Название *</label><input data-stage-field="name" value="${esc(x.name)}" placeholder="Название этапа"></div><div class="stage-wide"><label>Что получает заказчик *</label><textarea rows="2" data-stage-field="result" placeholder="Конкретный результат и критерии приёмки">${esc(x.result)}</textarea></div><div><label>Платит заказчик, ₽ *</label><input data-stage-field="price" type="number" min="1" step="1" value="${esc(x.price)}"><small data-stage-budget-price class="stage-field-error"></small></div><div><label>Получит исполнитель, ₽ *</label><input data-stage-field="fee" type="number" min="0" step="1" value="${esc(x.fee)}"><small data-stage-budget-fee class="stage-field-error"></small></div><div class="stage-wide"><button type="button" class="secondary" data-stage-remainder="${i}">Остаток в этот этап</button></div><div><label>Срок исполнителя *</label><input data-stage-field="execDue" type="datetime-local" value="${esc(x.execDue)}"></div><div><label>Срок заказчика *</label><input data-stage-field="clientDue" type="datetime-local" value="${esc(x.clientDue)}"></div><div class="stage-wide field-note" data-stage-margin></div></div></details>`,
      )
      .join("");
  }
  $("stageModeHost").addEventListener("click", event => {
    const button = event.target.closest("[data-payment-mode]");
    if (!button) return;
    $("paymentMode").value = button.dataset.paymentMode;
    $("paymentMode").dispatchEvent(new Event("change", {bubbles:true}));
  });
  function modeChange() {
    syncStageBudgetMode();
    document.querySelectorAll("[data-payment-mode]").forEach(button => {
      button.setAttribute("aria-pressed", String(button.dataset.paymentMode === $("paymentMode").value));
    });
    const enabled = $("paymentMode").value === "stages";
    $("stagePlan").hidden = !enabled;
    $("stagePlan")
      .querySelectorAll("input,textarea,button")
      .forEach((el) => (el.disabled = !enabled));
    validateStagePlan();
  }
  draw(
    initial.length >= 2
      ? initial
      : Array.from({ length: 3 }, (_, i) => defaultStage(i)),
  );
  modeChange();
  $("paymentMode").addEventListener("change", modeChange);
  $("stageEditors").onclick = event => {
    const button = event.target.closest("[data-stage-remainder]");
    if (!button) return;
    const index = Number(button.dataset.stageRemainder);
    const plan = readStagePlan();
    const others = plan.filter((_, i) => i !== index);
    const price = Number($("price").value) - others.reduce((sum, stage) => sum + Number(stage.price), 0);
    const fee = Number($("fee").value) - others.reduce((sum, stage) => sum + Number(stage.fee), 0);
    if (!Number.isSafeInteger(price) || !Number.isSafeInteger(fee) || price < 1 || fee < 0 || fee > price) {
      toast("Проверьте общие суммы и распределение остальных этапов. Остаток должен покрывать выплату исполнителю.");
      return;
    }
    const editor = button.closest("[data-stage-editor]");
    editor.querySelector('[data-stage-field="price"]').value = String(price);
    editor.querySelector('[data-stage-field="fee"]').value = String(fee);
    $("stagePlan").dispatchEvent(new Event("stage-change"));
    updateMargin();
    saveQuoteDraft();
  };
  $("stageSpreadDates").onclick = () => {
    const editors = [...document.querySelectorAll("[data-stage-editor]")];
    const nowText = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow", year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", hour12:false}).format(new Date()).replace(" ", "T");
    const start = Date.parse(nowText + "Z");
    const customer = Date.parse($("customerDeadline").value + "Z");
    const executor = Date.parse(($("executorDeadline").value || $("customerDeadline").value) + "Z");
    if (!Number.isFinite(customer) || !Number.isFinite(executor) || executor > customer || executor - start < editors.length * 60000) {
      toast("Укажите общие сроки в разделе 2. До срока исполнителя должно оставаться хотя бы по минуте на каждый этап.");
      return;
    }
    if (readStagePlan().slice(0, -1).some(stage => stage.execDue || stage.clientDue) && !confirm("Заменить введённые сроки промежуточных этапов равномерным графиком?")) return;
    editors.forEach((editor, index) => {
      for (const [field, end] of [["execDue", executor], ["clientDue", customer]]) {
        editor.querySelector(`[data-stage-field="${field}"]`).value = new Date(start + Math.floor((end - start) * (index + 1) / editors.length / 60000) * 60000).toISOString().slice(0, 16);
      }
    });
    updateMargin();
    saveQuoteDraft();
  };
  $("stageResize").onclick = () => {
    let n = Number($("stageCount").value),
      old = readStagePlan();
    if (!Number.isInteger(n) || n < 2 || n > 30) {
      toast("Укажите от 2 до 30 этапов");
      return;
    }
    if (
      n < old.length &&
      old.slice(n).some((x) => x.result || x.price || x.fee) &&
      !confirm("Удалить последние этапы и их данные?")
    ) {
      $("stageCount").value = old.length;
      return;
    }
    draw(Array.from({ length: n }, (_, i) => old[i] || defaultStage(i)));
    $("stagePlan").dispatchEvent(new Event("stage-change"));
    updateMargin();
    saveQuoteDraft();
  };
  $("stageSplit").onclick = () => {
    let plan = readStagePlan(),
      a = Number($("price").value),
      b = Number($("fee").value),
      n = plan.length;
    if (
      !Number.isInteger(a) ||
      !Number.isInteger(b) ||
      a < n ||
      b < 0 ||
      b > a
    ) {
      toast(
        "Сначала задайте корректные общие суммы, достаточные для всех этапов",
      );
      return;
    }
    let pp = Math.floor(a / n),
      ff = Math.floor(b / n);
    draw(
      plan.map((x, i) => ({
        ...x,
        price: String(pp + (i === n - 1 ? a % n : 0)),
        fee: String(ff + (i === n - 1 ? b % n : 0)),
      })),
    );
    $("stagePlan").dispatchEvent(new Event("stage-change"));
    updateMargin();
    saveQuoteDraft();
  };
}
function validateStagePlan() {
  syncFinalStageDeadlines();
  syncStageBudgetMode();
  const mode = $("paymentMode");
  if (!mode) return true;
  const hint = $("firstPayHint");
  if (mode.value !== "stages") {
    hint.textContent =
      mode.value === "fifty_fifty"
        ? "50% до начала работы и 50% до выдачи. Заказчик сначала принимает цену."
        : "Один платёж на полную стоимость заказа.";
    return true;
  }
  const plan = readStagePlan(),
    price = Number($("price").value),
    fee = Number($("fee").value),
    c = $("customerDeadline").value,
    ex = $("executorDeadline").value || c;
  let a = 0,
    b = 0,
    errors = [];
  const validMoney = (v) => Number.isSafeInteger(Number(v)) && Number(v) > 0;
  const allocatedPrice = plan.reduce((sum, stage) => sum + Number(stage.price), 0);
  const allocatedFee = plan.reduce((sum, stage) => sum + Number(stage.fee), 0);
  plan.forEach((x, i) => {
    const p = Number(x.price),
      f = Number(x.fee);
    a += p;
    b += f;
    let prev = plan[i - 1];
    const el = document.querySelectorAll("[data-stage-editor]")[i];
    el.querySelector("[data-stage-summary]").textContent =
      (x.name || "Без названия") + (p > 0 ? " · " + rub(p) : "");
    el.querySelector("[data-stage-margin]").innerHTML = stageMarginCard(p, f);
    const priceError = allocatedPrice > price ? `Общий бюджет превышен на ${rub(allocatedPrice - price)}` : "";
    const feeError = allocatedFee > fee ? `Общая выплата превышена на ${rub(allocatedFee - fee)}` : f > p ? "Выплата превышает цену этапа" : "";
    el.querySelector("[data-stage-budget-price]").textContent = priceError;
    el.querySelector("[data-stage-budget-fee]").textContent = feeError;
    el.querySelector('[data-stage-field="price"]').setAttribute("aria-invalid", String(Boolean(priceError)));
    el.querySelector('[data-stage-field="fee"]').setAttribute("aria-invalid", String(Boolean(feeError)));
    const issues = [];
    if (!x.name.trim()) issues.push(["name", "Укажите название этапа"]);
    if (!x.result.trim()) issues.push(["result", "Укажите, что получит заказчик"]);
    if (!validMoney(x.price)) issues.push(["price", "Цена этапа должна быть целым числом больше нуля"]);
    if (!(x.fee.trim() !== "" && Number.isSafeInteger(f) && f >= 0)) issues.push(["fee", "Укажите выплату исполнителю от 0 ₽"]);
    if (f > p) issues.push(["fee", "Выплата превышает цену этапа"]);
    for (const [field, limit, label] of [["clientDue", c, "заказчика"], ["execDue", ex, "исполнителя"]]) {
      if (!x[field]) issues.push([field, `Укажите срок ${label}`]);
      else if (limit && x[field] > limit) issues.push([field, `Срок ${label} позже общего срока ${fmtDue(limit)}. Измените дату этапа или общий срок в разделе 2.`]);
      else if (prev?.[field] && x[field] <= prev[field]) issues.push([field, `Срок ${label} должен быть позже этапа ${i} — ${fmtDue(prev[field])}`]);
    }
    if (x.execDue && x.clientDue && x.execDue > x.clientDue) issues.push(["execDue", "Исполнитель должен сдать работу не позже срока заказчика"]);
    el.querySelectorAll("[data-stage-validation]").forEach(node => node.remove());
    el.querySelectorAll("[data-stage-field]").forEach(input => {
      const fieldIssues = issues.filter(([field]) => field === input.dataset.stageField);
      const budgetError = input.dataset.stageField === "price" ? priceError : input.dataset.stageField === "fee" ? feeError : "";
      input.setAttribute("aria-invalid", String(Boolean(fieldIssues.length || budgetError)));
      if (!fieldIssues.length) return;
      const note = document.createElement("small");
      note.className = "stage-field-error";
      note.dataset.stageValidation = "";
      note.textContent = fieldIssues.map(([, message]) => message).join(". ");
      input.after(note);
    });
    errors.push(...issues.map(([, message]) => `Этап ${i + 1} — ${message}`));
  });
  if (Number($("stageCount").value) !== plan.length)
    errors.push("Примените количество этапов");
  if (a !== price || b !== fee)
    errors.push(
      "Суммы этапов должны совпадать с общей ценой и вознаграждением",
    );
  $("stageBudget").innerHTML = `<div class="stage-budget-summary">${stageMarginCard(price, fee)}${$("budgetMode")?.value === "stages" ? '<small>Общий бюджет рассчитан по этапам</small>' : stageBudgetRow("Заказчик", price, a) + stageBudgetRow("Исполнитель", fee, b)}</div>`;
  $("stageTotals").innerHTML = `<span>Распределено по этапам</span>${stageMarginCard(a, b)}`;
  $("stageError").textContent = errors.join(" · ");
  hint.textContent =
    "Первый платёж: " +
    (Number(plan[0]?.price) > 0 ? rub(Number(plan[0].price)) : "не задан") +
    ". Макрос {amount} подставляет сумму первого этапа.";
  return errors.length === 0;
}

// V2.17: stage-scoped assignment and immutable specification revisions.
function initAssignments(r) {
  if (!r.paymentStages) return;
  for (const x of r.paymentStages) {
    if (!Object.hasOwn(x, "assignee")) x.assignee = r.executor || null;
    if (!x.specVersion) x.specVersion = 1;
  }
}
function stagePanel(r) {
  initAssignments(r);
  return stagePanelBase(r);
}
function stageAlerts(r) {
  return (r.paymentStages || [])
    .map((x, i) =>
      x.revisionState === "pending" || x.revisionState === "search"
        ? `<small class="stage-alert">Этап ${i + 1}: ${x.revisionState === "pending" ? "ТЗ ожидает согласования" : "Поиск нового исполнителя"}</small>`
        : "",
    )
    .join("");
}
function stageEditable(r, x, i) {
  return (
    r.kind === "order" &&
    r.owner &&
    r.status !== "closed" &&
    r.status !== "refund" &&
    i >= (r.stageIndex || 0) &&
    !x.issued &&
    !x.accepted &&
    !x.paidOut &&
    !(x.results || []).length &&
    (i > (r.stageIndex || 0) ||
      ["wait", "verify", "assign", "found", "agree"].includes(r.status))
  );
}
function stageRevisionControls(r, x, i) {
  if (r.kind !== "order") return "";
  const cur = i === (r.stageIndex || 0),
    allowed = stageEditable(r, x, i),
    state = x.revisionState,
    attr = `data-spec-order="${esc(r.id)}" data-spec-index="${i}"`,
    candidates = candidatePool.filter(
      (n) =>
        !(r.excluded || []).includes(n) &&
        !(x.excludedExecutors || []).includes(n),
    );
  return `<div class="stage-revision"><small>ТЗ · версия ${x.specVersion || 1} · Исполнитель: <b>${esc(x.assignee || "Не назначен")}</b></small>${state === "pending" ? `<small class="revision-alert">Ожидает согласования новой редакции</small><small>Уведомление отправляется исполнителю ${esc(x.assignee)}.</small>` : state === "search" ? `<small class="revision-alert">В поиске · предложение на ${rub(x.fee)}</small><small>Исключены по этапу: ${esc((x.excludedExecutors || []).join(", ") || "—")}</small>` : state === "accepted" ? '<small class="revision-alert">Актуальное ТЗ согласовано</small>' : ""}${allowed ? `<button class="secondary" data-spec-event="edit" ${attr}>✎ Изменить ТЗ этапа</button>` : ""}${x.specHistory?.length ? `<details class="stage-revision-history"><summary>История редакций · ${x.specHistory.length}</summary>${x.specHistory.map((h) => `<p><b>v${h.version} → v${h.version + 1}</b><br><small>${esc(h.time)}</small><br>Было: ${esc(h.before)}<br>Стало: ${esc(h.after)}<br>Причина: ${esc(h.reason)}</p>`).join("")}</details>` : ""}</div>`;
}
function futureSearchCards(a) {
  return a
    .flatMap((r) =>
      (r.paymentStages || []).map((x, i) =>
        x.revisionState === "search" && i > (r.stageIndex || 0)
          ? `<div class="stage-search-card"><small>${esc(r.displayId || r.id)} · Этап ${i + 1} · отдельный поиск</small><b style="display:block">${esc(x.name)}</b><small>Вознаграждение ${rub(x.fee)} · ТЗ v${x.specVersion}</small><button class="secondary" data-spec-event="locate" data-spec-order="${esc(r.id)}" data-spec-index="${i}">Открыть этап</button></div>`
          : "",
      ),
    )
    .join("");
}
function specLog(r, text) {
  (r.events || (r.events = [])).push(text);
}
function switchAssignedExecutor(r, next) {
  if ((r.executor || null) === (next || null)) return;
  const old = r.executor,
    k = chatKey(r, "executor");
  if (old) {
    (r.archivedChats || (r.archivedChats = [])).push({
      name: old,
      messages: [...chatMessages(r, "executor")],
      reason: "Смена исполнителя этапа",
    });
  }
  delete logs[k];
  delete drafts[k];
  delete attachments[k];
  delete scrollByChat[k];
  if (unreadByRole[r.id]) unreadByRole[r.id].executor = 0;
  r.unread = unreadRole(r, "customer");
  if (next) r.executor = next;
  else delete r.executor;
  if (!next && get() === r && chatRole === "executor") chatRole = "customer";
}
function syncStageExecutor(r) {
  initAssignments(r);
  const st = currentStage(r);
  if (st) switchAssignedExecutor(r, st.assignee);
}
function specNotify(r, x, i) {
  const msg = `ТЗ заказа ${r.id}, этап ${i + 1} «${x.name}» обновлено до v${x.specVersion}. Новое ТЗ: ${x.result}. ${x.pendingMaterialPackage ? "Обновлён комплект материалов: " + x.pendingMaterialPackage.files.map((f) => f.name).join(", ") + ". Откройте актуальный комплект. " : ""}Подтвердите согласие или откажитесь от этого этапа.`;
  specLog(r, `Демо: уведомление для ${x.assignee}: ${msg}`);
  if (x.assignee === r.executor) {
    chatMessages(r, "executor").push({
      text: "[Автоуведомление · демо] " + msg,
      me: true,
      time: new Date().toLocaleTimeString("ru-RU", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    });
    delete scrollByChat[chatKey(r, "executor")];
  }
}
let specEdit = null;
$("stageChangeCancel").onclick = () => $("stageChangeDialog").close();
$("stageChangeForm").onsubmit = (e) => {
  e.preventDefault();
  if (!specEdit) return;
  const { r, i } = specEdit,
    x = r.paymentStages[i];
  if (!stageEditable(r, x, i)) return;
  const text = $("stageChangeText").value.trim(),
    reason = $("stageChangeReason").value.trim();
  if (!text || !reason || text === x.result) {
    toast("Укажите изменённое ТЗ и причину");
    return;
  }
  initAssignments(r);
  (x.specHistory || (x.specHistory = [])).push({
    version: x.specVersion,
    before: x.result,
    after: text,
    reason,
    time: new Date().toLocaleString("ru-RU"),
  });
  x.result = text;
  x.specVersion++;
  x.revisionState = x.assignee ? "pending" : "search";
  specLog(r, `Этап ${i + 1}: ТЗ обновлено до v${x.specVersion}. ${reason}`);
  if (x.assignee) specNotify(r, x, i);
  if (i === (r.stageIndex || 0) && x.paid && x.assignee) r.status = "agree";
  if (i === (r.stageIndex || 0) && !x.assignee && x.paid) r.status = "assign";
  $("stageChangeDialog").close();
  specEdit = null;
  render();
  toast(
    x.assignee
      ? "ТЗ сохранено · уведомление исполнителю (демо)"
      : "ТЗ сохранено · предложение обновлено (демо)",
  );
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-spec-event]");
  if (!b) return;
  const r = rows.find((z) => z.id === b.dataset.specOrder),
    i = Number(b.dataset.specIndex),
    x = r?.paymentStages?.[i];
  if (!isMine(r) || !x) return;
  initAssignments(r);
  const type = b.dataset.specEvent,
    cur = i === (r.stageIndex || 0);
  if (type === "locate") {
    selected = r.id;
    tab = "overview";
    mobileDetail = true;
    render();
    const item = document
      .querySelector(`#detail [data-spec-index="${i}"]`)
      ?.closest(".stage-record");
    if (item) {
      item.open = true;
      item.scrollIntoView({ block: "nearest" });
    }
    return;
  }
  if (!stageEditable(r, x, i)) return;
  if (type === "edit") {
    specEdit = { r, i };
    $("stageChangeTitle").textContent = `${r.id} · Этап ${i + 1} · Изменить ТЗ`;
    $("stageChangeHint").textContent =
      `${x.name} · текущая версия v${x.specVersion}`;
    $("stageChangeText").value = x.result;
    $("stageChangeReason").value = "";
    $("stageChangeDialog").showModal();
    return;
  }
  if (type === "accept" && x.revisionState === "pending") {
    x.revisionState = "accepted";
    promoteMaterial223(x);
    specLog(
      r,
      `${x.assignee} согласовал ТЗ v${x.specVersion} этапа ${i + 1} (демо)`,
    );
  } else if (type === "refuse" && x.revisionState === "pending") {
    const old = x.assignee;
    if (
      !confirm(
        `${old} отказывается от этапа ${i + 1}. Другие этапы остаются без изменений. Запустить повторный поиск?`,
      )
    )
      return;
    (x.excludedExecutors || (x.excludedExecutors = [])).push(old);
    x.assignee = null;
    x.revisionState = "search";
    specLog(
      r,
      `${old} отказался от ТЗ v${x.specVersion} этапа ${i + 1}; этап автоматически возвращён в поиск. Остальные этапы сохранены.`,
    );
    if (cur) {
      syncStageExecutor(r);
      if (x.paid) r.status = "assign";
    }
  } else if (type === "take" && x.revisionState === "search") {
    const candidate = b
      .closest(".stage-revision")
      .querySelector("[data-spec-candidate]").value;
    if (
      !candidate ||
      !candidatePool.includes(candidate) ||
      (r.excluded || []).includes(candidate) ||
      (x.excludedExecutors || []).includes(candidate)
    ) {
      toast("Выберите доступного исполнителя");
      return;
    }
    x.assignee = candidate;
    x.revisionState = "accepted";
    promoteMaterial223(x);
    specLog(
      r,
      `${candidate} принял этап ${i + 1}, ТЗ v${x.specVersion}, вознаграждение ${rub(x.fee)} (демо)`,
    );
    if (cur) {
      syncStageExecutor(r);
      if (x.paid) r.status = "agree";
    }
  } else return;
  render();
  toast("Состояние этапа обновлено (демо)");
});

function isContinuation(r) {
  return (
    r.kind === "order" &&
    !!r.paymentStages &&
    (r.stageIndex || 0) > 0 &&
    ["wait", "verify"].includes(r.status)
  );
}
function inApps(r) {
  return r.kind === "app" || isContinuation(r);
}
function pendingPayouts(r) {
  return (r.paymentStages || [])
    .map((x, i) => ({ x, i }))
    .filter(({ x }) => x.accepted && x.paid && x.issued && !x.paidOut);
}
function continuationHTML(r) {
  let st = currentStage(r);
  return (
    (isContinuation(r)
      ? `<span class="continuation-mark">↻ Продолжение заказа · этап ${r.stageIndex + 1}/${r.paymentStages.length}<br>${r.status === "verify" ? "Чек на проверке" : "Форма оплаты отправлена"} · ${rub(st.price)}</span>`
      : "") +
    (pendingPayouts(r).length
      ? `<span class="pending-payout-mark">Выплаты ожидают: ${rub(pendingPayouts(r).reduce((a, { x }) => a + x.fee, 0))}</span>`
      : "")
  );
}
function ordinaryDelivery(r) {
  return !r.paymentStages && r.status === "delivered"
    ? `<div class="stage-invoice"><small>Ожидается ответ заказчика</small></div>`
    : "";
}
function autoInvoice(r) {
  const st = currentStage(r);
  if (!st || st.invoiceText) return;
  const n = r.stageIndex + 1;
  let req = r.requisitesTemplate
    ? r.requisitesTemplate.replace(
        /\{(order|amount|customer)\}/g,
        (_, k) => ({ order: r.id, amount: st.price, customer: r.person })[k],
      )
    : "Реквизиты: используйте согласованный способ оплаты; при необходимости уточните у менеджера.";
  st.invoiceText = `Заказ ${r.id} · Этап ${n}/${r.paymentStages.length}: ${st.name}\nК оплате: ${rub(st.price)}.\n${req}${r.paymentComment ? "\nКомментарий менеджера: " + r.paymentComment : ""}\nПосле оплаты приложите чек.`;
  chatMessages(r, "customer").push({
    text: "[Автоформа оплаты · демо] " + st.invoiceText,
    me: true,
    time: new Date().toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
    }),
  });
  delete scrollByChat[chatKey(r, "customer")];
  specLog(
    r,
    `Этап ${n}: автоматически сформирована и отправлена форма оплаты ${rub(st.price)} (демо).`,
  );
  if (r.executor)
    chatMessages(r, "executor").push({
      text: `[Автоуведомление · демо] Этап ${n} начнётся после подтверждения оплаты и согласования актуального ТЗ.`,
      me: true,
      time: new Date().toLocaleTimeString("ru-RU", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    });
}
function acceptCurrentStage(r) {
  let st = currentStage(r);
  if (
    r.status !== "delivered" ||
    r.customerFeedbackPending ||
    !st?.paid ||
    !st.issued ||
    st.accepted
  )
    return;
  st.accepted = true;
  initAssignments(r);
  specLog(
    r,
    `Заказчик принял этап ${r.stageIndex + 1}. Выплата ${rub(st.fee)} ожидает подтверждения.`,
  );
  if (r.stageIndex + 1 < r.paymentStages.length) {
    r.stageIndex++;
    syncStageExecutor(r);
    r.status = "wait";
    autoInvoice(r);
    page = "apps";
    filter = "continuation";
    boardFilters.apps = listFilters.apps = "continuation";
    stageFocus.apps = "pay";
    search = "";
    $("search").value = "";
    selected = r.id;
    tab = "overview";
    mobileDetail = false;
    render();
    toast("Этап принят. Форма оплаты следующего этапа отправлена (демо)");
  } else {
    r.status = pendingPayouts(r).length ? "payout" : "closed";
    render();
    toast("Последний этап принят. Завершите расчёты.");
  }
}
let payoutTarget = null;
function openPayout(r, i) {
  const st = r?.paymentStages?.[i];
  if (!isMine(r) || !st || !pendingPayouts(r).some((x) => x.i === i)) return;
  payoutTarget = { r, i };
  $("stagePayoutText").textContent =
    `${r.id} · Этап ${i + 1} · ${st.assignee || "Исполнитель не указан"} · ${rub(st.fee)}`;
  $("stagePayoutForm").reset();
  $("stagePayoutPreview").innerHTML = "";
  $("stagePayoutDialog").showModal();
}
$("stagePayoutForm").onsubmit = (e) => {
  e.preventDefault();
  if (!payoutTarget) return;
  const { r, i } = payoutTarget;
  const st = r.paymentStages[i];
  if (!isMine(r) || !pendingPayouts(r).some((x) => x.i === i)) return;
  st.paidOut = true;
  st.payoutReceipt = [...$("stagePayoutReceipt").files]
    .map((f) => f.name)
    .join(", ");
  specLog(
    r,
    `Выплата этапа ${i + 1}: ${rub(st.fee)} · ${st.assignee || "исполнитель"} · ${st.payoutReceipt || "чек"}`,
  );
  if (r.paymentStages.every((x) => x.accepted && x.paidOut))
    r.status = "closed";
  $("stagePayoutDialog").close();
  payoutTarget = null;
  if (r.status === "closed") {
    page = "orders";
    filter = "archive";
    boardFilters.orders = listFilters.orders = "archive";
    stageFocus.orders = "closed";
    mobileDetail = false;
    tab = "overview";
  }
  render();
  toast("Выплата этапа подтверждена (демо)");
};
$("stagePayoutCancel").onclick = () => $("stagePayoutDialog").close();
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.payStage !== undefined) {
    openPayout(
      rows.find((r) => r.id === b.dataset.payOrder),
      Number(b.dataset.payStage),
    );
  } else if (b.dataset.ordinaryDelivery) {
    const r = rows.find((r) => r.id === b.dataset.deliveryOrder);
    if (!r || r.status !== "delivered" || r.paymentStages) return;
    r.status = b.dataset.ordinaryDelivery === "accept" ? "payout" : "revision";
    specLog(
      r,
      b.dataset.ordinaryDelivery === "accept"
        ? "Заказчик принял результат (демо)"
        : "Заказчик запросил доработку (демо)",
    );
    render();
    toast("Ответ заказчика получен (демо)");
  }
});
rows.forEach(initAssignments);
rows.filter(isContinuation).forEach(autoInvoice);

/* V2.20 — file bytes are held locally for the active prototype session. */
const fileRegistry = new Map();
let fileSequence = 0;
const nowFileTime = () =>
  new Date().toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
  });
function safeName228(n) {
  let out = String(n || "file")
    .normalize("NFC")
    .replace(/[\\/\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069<>:"|?*]/g, "_")
    .replace(/^\.+|[. ]+$/g, "")
    .trim();
  if (!out || /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(out))
    out = "file_" + out;
  return out.slice(0, 200) || "file";
}
function validateUploads228(files) {
  const fs = Array.from(files || []);
  let total = 0;
  for (const x of fileRegistry.values()) total += x.size;
  if (
    fs.length > 100 ||
    fileRegistry.size + fs.length > 1500 ||
    fs.some(
      (f) => !(f instanceof Blob) || f.size <= 0 || f.size > 50 * 1024 * 1024,
    ) ||
    total + fs.reduce((a, f) => a + f.size, 0) > 500 * 1024 * 1024
  )
    return false;
  return true;
}
function registerFiles(files) {
  const fs = Array.from(files || []);
  if (!fs.length) return [];
  if (!validateUploads228(fs)) {
    toast(
      "Не удалось добавить файлы: до 100 за раз, 50 МБ на файл и 500 МБ в сеансе. Пустые файлы не принимаются.",
    );
    return [];
  }
  return fs.map((f) => {
    const id = "file-" + ++fileSequence,
      blob = f.slice(0, f.size, "application/octet-stream");
    fileRegistry.set(id, {
      id,
      name: safeName228(f.name),
      size: f.size,
      type: String(f.type || "").toLowerCase(),
      file: f,
      blob,
      url: URL.createObjectURL(blob),
    });
    return id;
  });
}
function demoReceipt(name, amount, part) {
  const body = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="380" viewBox="0 0 640 380"><rect width="640" height="380" fill="#f4f6fa"/><rect x="30" y="30" width="580" height="320" rx="20" fill="white"/><g font-family="Arial" fill="#17243a"><text x="60" y="85" font-size="24" font-weight="bold">ДЕМО — НЕ БАНКОВСКИЙ ЧЕК</text><text x="60" y="130" font-size="18">Образец документа · перевод ${part}</text><text x="60" y="207" font-size="44" font-weight="bold">${rub(amount)}</text><text x="60" y="260" font-size="18">Данные вымышлены</text><text x="60" y="295" font-size="16">Для проверки просмотра вложений</text></g></svg>`;
  return registerFiles([new File([body], name, { type: "image/svg+xml" })])[0];
}
function receiptIds(r) {
  const target = currentStage(r) || r;
  return target.receiptIds || (target.receiptIds = []);
}
function fileSize(n) {
  return n < 1024
    ? n + " Б"
    : n < 1048576
      ? (n / 1024).toFixed(1) + " КБ"
      : (n / 1048576).toFixed(1) + " МБ";
}
function fileVisual(f) {
  const name = String(f?.name || "");
  const dot = name.lastIndexOf(".");
  const ext = (dot > 0 ? name.slice(dot + 1) : "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const type = String(f?.type || "").toLowerCase();
  let kind = "file";
  if (type.startsWith("image/") || ["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "heic", "heif"].includes(ext))
    kind = "image";
  else if (ext === "pdf" || type === "application/pdf") kind = "pdf";
  else if (["doc", "docx", "rtf", "odt"].includes(ext)) kind = "word";
  else if (["xls", "xlsx", "csv", "ods"].includes(ext)) kind = "sheet";
  else if (["ppt", "pptx", "odp"].includes(ext)) kind = "slides";
  else if (["zip", "rar", "7z", "tar", "gz"].includes(ext)) kind = "archive";
  else if (["txt", "md", "json", "xml", "log"].includes(ext)) kind = "text";
  else if (["mp4", "mov", "webm", "avi", "mkv"].includes(ext) || type.startsWith("video/")) kind = "video";
  else if (["mp3", "wav", "ogg", "m4a", "flac"].includes(ext) || type.startsWith("audio/")) kind = "audio";
  const badge = {
    image: ext === "jpeg" ? "JPG" : ext ? ext.slice(0, 4).toUpperCase() : "IMG",
    pdf: "PDF",
    word: "DOC",
    sheet: ext === "csv" ? "CSV" : ext === "ods" ? "ODS" : "XLS",
    slides: "PPT",
    archive: ext === "rar" ? "RAR" : ext === "7z" ? "7Z" : "ZIP",
    text: "TXT",
    video: "VID",
    audio: "AUD",
    file: ext ? ext.slice(0, 4).toUpperCase() : "FILE",
  }[kind];
  const typeLabel = {
    image: "Изображение",
    pdf: "PDF-документ",
    word: "Документ",
    sheet: "Таблица",
    slides: "Презентация",
    archive: "Архив",
    text: "Текст",
    video: "Видео",
    audio: "Аудио",
    file: "Файл",
  }[kind];
  return { kind, badge, typeLabel };
}
function fileWord(n) {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return "файл";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "файла";
  return "файлов";
}
function fileEntryRank(f) {
  const size = Number(f?.size) || 0;
  const name = String(f?.name || "").trim();
  const generic = !name || ["файл", "вложение", "file", "document"].includes(name.casefold());
  const caption = /^(Чек оплаты|Файл|Вложение):/i.test(name);
  return (size > 0 ? 8 : 0) + (generic ? 0 : 4) + (caption ? 0 : 2) + (f?.url ? 1 : 0);
}
function uniqueFileEntries(ids) {
  const seen = new Map();
  const entries = [];
  for (const id of ids || []) {
    const f = fileRegistry.get(id);
    if (!f) continue;
    const key = f.contentKey
      ? `content:${f.contentKey}`
      : f.file_id
        ? `telegram:${f.file_id}`
        : `id:${id}`;
    if (seen.has(key)) {
      const index = seen.get(key);
      if (fileEntryRank(f) > fileEntryRank(entries[index].file))
        entries[index] = { id, file: f };
      continue;
    }
    seen.set(key, entries.length);
    entries.push({ id, file: f });
  }
  return entries;
}
function chatFileRow(id, f, removable) {
  const visual = fileVisual(f);
  const name = esc(f.name || "Файл");
  const size = Number(f.size) > 0 ? fileSize(Number(f.size)) : "Размер не указан";
  const meta = esc(`${visual.typeLabel} · ${size}`);
  const downloadIcon =
    '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 4v10m0 0 4-4m-4 4-4-4M5 19h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  return `<div class="chat-file"><button type="button" class="chat-file__open" data-preview-file="${esc(id)}" aria-label="Открыть ${name}"><span class="chat-file__icon chat-file__icon--${visual.kind}" aria-hidden="true">${esc(visual.badge)}</span><span class="chat-file__body"><b class="chat-file__name">${name}</b><small class="chat-file__meta">${meta}</small></span></button><button type="button" class="chat-file__action" data-download-file="${esc(id)}" aria-label="Скачать ${name}" title="Скачать">${downloadIcon}</button>${removable ? `<button type="button" class="chat-file__action chat-file__remove" data-remove-file="${esc(id)}" aria-label="Убрать ${name}" title="Убрать">×</button>` : ""}</div>`;
}
function fileStack(ids, removable = false, compact = false) {
  const entries = uniqueFileEntries(ids);
  if (!entries.length) return '<p class="muted">Файлов пока нет</p>';
  if (compact) {
    const visible = entries.slice(0, 3);
    const hidden = entries.slice(3);
    return `<div class="chat-files"><div class="chat-files__list">${visible.map(({ id, file }) => chatFileRow(id, file, removable)).join("")}</div>${hidden.length ? `<details class="chat-files__more"><summary>Показать ещё ${hidden.length} ${fileWord(hidden.length)}</summary><div class="chat-files__list">${hidden.map(({ id, file }) => chatFileRow(id, file, removable)).join("")}</div></details>` : ""}</div>`;
  }
  return `<div class="file-stack">${entries
    .map(({ id, file: f }) => {
      const visual = fileVisual(f);
      return `<div class="attachment-card"><div class="attachment-title"><span class="attachment-type attachment-type--${visual.kind}" aria-hidden="true">${esc(visual.badge)}</span><div><b>${esc(f.name)}</b><small>${fileSize(f.size)}${f.type ? " · " + esc(f.type.split("/").pop()) : ""}</small></div></div><div class="attachment-actions"><button type="button" data-preview-file="${id}">Открыть</button><button type="button" data-download-file="${id}">Скачать ↓</button>${removable ? `<button type="button" data-remove-file="${id}">Удалить ×</button>` : ""}</div></div>`;
    })
    .join("")}</div>`;
}
window.ManagerFileStack = fileStack;
function paymentFileLibrary(r) {
  const sets = [];
  const add = (label, ids) => {
    if (ids?.length)
      sets.push(
        `<div class="payment-files-group"><h4>${esc(label)} · ${ids.length}</h4>${fileStack(ids)}</div>`,
      );
  };
  for (const [i, t] of (r.paymentStages || [r]).entries()) {
    const prefix = r.paymentStages ? `Этап ${i + 1} · ` : "";
    add(prefix + "Документы оплаты", t.receiptIds);
    for (const h of t.receiptHistory || [])
      add(prefix + "Отклонённые чеки · " + h.time, h.ids);
    add(prefix + "Чеки выплаты исполнителю", t.payoutFileIds);
  }
  return sets.length ? "<h3>Платёжные документы</h3>" + sets.join("") : "";
}
function previewFile(id) {
  const f = fileRegistry.get(id);
  if (!f) return;
  const body = $("filePreviewBody");
  body.replaceChildren();
  $("filePreviewTitle").textContent = f.name;
  $("filePreviewMeta").textContent = fileSize(f.size);
  $("filePreviewDownload").href = f.url;
  $("filePreviewDownload").download = f.name;
  let el;
  if (
    /^(image\/(png|jpeg|gif|webp|bmp))$/i.test(f.type) ||
    /\.(png|jpe?g|gif|webp|bmp)$/i.test(f.name)
  ) {
    el = document.createElement("img");
    el.alt = f.name;
    el.src = f.url;
    el.onerror = () => {
      body.textContent =
        "Не удалось отобразить изображение. Скачайте оригинал.";
    };
  } else if (f.type === "application/pdf" || /\.pdf$/i.test(f.name)) {
    el = document.createElement("iframe");
    el.title = "Просмотр PDF " + f.name;
    el.src = f.url;
  } else if (f.type.startsWith("text/") || /\.(txt|csv|log)$/i.test(f.name)) {
    el = document.createElement("pre");
    el.textContent = "Загрузка…";
    f.blob
      .slice(0, 200000)
      .text()
      .then((t) => {
        el.textContent =
          t + (f.size > 200000 ? "\n… показаны первые 200 КБ" : "");
      });
  } else {
    el = document.createElement("p");
    el.textContent =
      "Встроенный просмотр этого формата не поддерживается. Скачайте оригинал, чтобы открыть его в подходящей программе.";
  }
  body.append(el);
  $("filePreview").showModal();
}
$("filePreviewClose").onclick = () => $("filePreview").close();
$("filePreview").addEventListener("close", () =>
  $("filePreviewBody").replaceChildren(),
);
// Add the initial two sample documents to the existing incoming payment chat.

let payoutSelection = [];
function showPayoutFiles(input, host) {
  payoutSelection = registerFiles(input.files);
  host.innerHTML = fileStack(payoutSelection);
}
$("stagePayoutReceipt").addEventListener("change", () =>
  showPayoutFiles($("stagePayoutReceipt"), $("stagePayoutPreview")),
);
// capture before existing form handler, which moves the order / stage.
$("stagePayoutForm").addEventListener(
  "submit",
  (e) => {
    if (!payoutTarget || !e.target.checkValidity()) return;
    const { r, i } = payoutTarget,
      st = r.paymentStages[i];
    if (!isMine(r) || !pendingPayouts(r).some((x) => x.i === i)) return;
    st.payoutFileIds = [...payoutSelection];
    const msg = {
      text: `Перевод за этап ${i + 1}: ${rub(st.fee)} (демо).`,
      me: true,
      fileIds: [...payoutSelection],
      time: nowFileTime(),
    };
    if (st.assignee === r.executor) chatMessages(r, "executor").push(msg);
    else {
      let archive = (r.archivedChats || []).find((x) => x.name === st.assignee);
      if (!archive) {
        archive = { name: st.assignee || "Исполнитель этапа", messages: [] };
        (r.archivedChats || (r.archivedChats = [])).push(archive);
      }
      archive.messages.push(msg);
    }
  },
  true,
);
$("form").addEventListener("change", (e) => {
  if (e.target.id === "receipt")
    showPayoutFiles(e.target, $("ordinaryPayoutPreview"));
});
$("form").addEventListener(
  "submit",
  (e) => {
    const r = get();
    if (!r || !e.target.checkValidity()) return;
    if (action === "payout" && !r.paymentStages) {
      r.payoutFileIds = [...payoutSelection];
      if (r.executor)
        chatMessages(r, "executor").push({
          text: "Чеки выплаты " + rub(r.payout) + " (демо).",
          me: true,
          fileIds: [...payoutSelection],
          time: nowFileTime(),
        });
    }
    if (
      action === "verify" &&
      refreshVerify() &&
      $("decision").value === "reject"
    ) {
      const t = currentStage(r) || r;
      (t.receiptHistory || (t.receiptHistory = [])).push({
        ids: [...receiptIds(r)],
        time: nowFileTime(),
      });
      delete t.receiptIds;
    }
  },
  true,
);
// Availability: ready != online; busy and paused do not receive offers in this demo.
// Availability: only the executor's explicit search toggle matters.
function renderCapacity() {
  const host = $("capacityWidget");
  if (!host) return;
  const n = capacityPeople.filter((p) => p.state === "ready").length;
  if (!host.querySelector("[data-ready]"))
    host.innerHTML = `<div class="capacity-pair" aria-label="Доступность исполнителей (локальные данные)"><span><i class="capacity-dot"></i><b data-ready></b> готовы</span><span><i class="capacity-dot off"></i><b data-notready></b> не готовы</span></div>`;
  host.querySelector("[data-ready]").textContent = n;
  host.querySelector("[data-notready]").textContent = capacityPeople.length - n;
  for (const el of document.querySelectorAll(".search-pool[data-pool]")) {
    const r = rows.find((x) => x.id === el.dataset.pool);
    if (r) el.textContent = eligible(r).length + " доступно для предложения";
  }
  if ($("capacityDialog").open) renderCapacityDialog();
}
function renderCapacityDialog() {
  const h = $("capacityBody");
  if (!h.querySelector("[data-live-run]"))
    h.innerHTML = `<p class="hint">Имитация внешних событий. В реальной системе менеджер не меняет доступность исполнителей.</p><div class="live-buttons"><button type="button" class="secondary" data-live-run></button><button type="button" class="secondary" data-live-step>Одно событие</button></div><p class="hint">Каждые 5 секунд: изменение доступности, новое сообщение или новая заявка. Карточки не перестраиваются сами.</p><p id="liveLast" role="status"></p>`;
  h.querySelector("[data-live-run]").textContent = liveTimer
    ? "Остановить симуляцию"
    : "Запустить симуляцию";
  $("liveLast").textContent = lastLiveEvent;
}
$("capacityClose").onclick = () => $("capacityDialog").close();
$("capacityBody").onchange = null;
// Large board: page each lane independently; preserve filters, counts and totals.
let laneOffsets = {},
  listOffset = 0,
  compactBoard = false,
  boardSort = "priority",
  stressMode = false;
const boardPageSize = () => (compactBoard ? 12 : 6);
function compareRows(a, b) {
  if (boardSort === "unread")
    return (
      (b.unread || 0) - (a.unread || 0) ||
      order.indexOf(a.status) - order.indexOf(b.status)
    );
  if (boardSort === "deadline")
    return (
      (Date.parse(a.customerDeadline || demoDue(a)) || Infinity) -
        (Date.parse(b.customerDeadline || demoDue(b)) || Infinity) ||
      order.indexOf(a.status) - order.indexOf(b.status)
    );
  if (boardSort === "amount") return (b.amount || 0) - (a.amount || 0);
  return (
    Number(!!(hot(b) || b.unread)) - Number(!!(hot(a) || a.unread)) ||
    order.indexOf(a.status) - order.indexOf(b.status) ||
    (b.unread || 0) - (a.unread || 0)
  );
}
function boardControls(n) {
  return `<div class="board-controls"><select id="boardSort" aria-label="Сортировка карточек"><option value="priority" ${boardSort === "priority" ? "selected" : ""}>Сначала требуют внимания</option><option value="deadline" ${boardSort === "deadline" ? "selected" : ""}>По сроку</option><option value="unread" ${boardSort === "unread" ? "selected" : ""}>По непрочитанным</option><option value="amount" ${boardSort === "amount" ? "selected" : ""}>По сумме</option></select><button type="button" class="secondary" data-density>${compactBoard ? "Обычные карточки" : "Компактные карточки"}</button><small>${n} записей · ${boardPageSize()} на колонку</small></div>`;
}
function lanePager(id, n, offset, lim) {
  return n > lim
    ? `<div class="lane-page"><button type="button" class="secondary" data-lane-page="${id}" data-offset="${Math.max(0, offset - lim)}" ${offset === 0 ? "disabled" : ""} aria-label="Предыдущие карточки">‹</button><small>${offset + 1}–${Math.min(offset + lim, n)} из ${n}</small><button type="button" class="secondary" data-lane-page="${id}" data-offset="${offset + lim}" ${offset + lim >= n ? "disabled" : ""} aria-label="Следующие карточки">›</button></div>`
    : "";
}
function listPager(n) {
  if (listOffset >= n) listOffset = 0;
  return `<div class="list-pager"><button class="secondary" data-list-offset="${Math.max(0, listOffset - 30)}" ${listOffset === 0 ? "disabled" : ""}>‹</button><small>${listOffset + 1}–${Math.min(listOffset + 30, n)} из ${n}</small><button class="secondary" data-list-offset="${listOffset + 30}" ${listOffset + 30 >= n ? "disabled" : ""}>›</button></div>`;
}
function toggleStress() {
  stressMode = !stressMode;
  if (stressMode) {
    const kinds = [
      "new",
      "quote",
      "wait",
      "verify",
      "assign",
      "found",
      "agree",
      "work",
      "revision",
      "review",
      "ready",
      "delivered",
      "payout",
      "closed",
    ];
    const titles = [
      "Анализ материалов",
      "Проверка документации",
      "Консультация по API",
      "Ревью расчётов",
      "Настройка окружения",
      "Разбор технического задания",
    ];
    for (let i = 0; i < 240; i++) {
      const status = kinds[i % kinds.length],
        app = ["new", "quote", "wait", "verify"].includes(status);
      const amount = ["new", "quote"].includes(status)
        ? 0
        : 2000 + (i % 17) * 500;
      const row = {
        id: (app ? "З-" : "О-") + (1000 + i),
        kind: app ? "app" : "order",
        title: titles[i % titles.length] + " · " + (i + 1),
        person: "Клиент " + (i + 1),
        status,
        amount,
        payout: Math.floor(amount * 0.65),
        owner: status !== "new",
        due: `${9 + (i % 20)} дек., 18:00`,
        customerDeadline: `2026-12-${String(9 + (i % 20)).padStart(2, "0")}T18:00`,
        unread: i % 7 === 0 ? 2 : 0,
        desc: "Тестовая запись для проверки большой доски.",
        files: [],
        stress: true,
      };
      if (!app && status !== "assign")
        row.executor = capacityPeople[i % 4].name;
      rows.push(row);
      unreadByRole[row.id] = { customer: row.unread, executor: 0 };
    }
  } else {
    rows = rows.filter((r) => !r.stress);
  }
  laneOffsets = {};
  listOffset = 0;
  render();
}
document.addEventListener("change", (e) => {
  if (e.target.id === "boardSort") {
    boardSort = e.target.value;
    laneOffsets = {};
    listOffset = 0;
    render();
  }
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.previewFile) {
    previewFile(b.dataset.previewFile);
  } else if (b.dataset.removeFile) {
    const r = get(),
      k = chatKey(r, chatRole);
    attachments[k] = (attachments[k] || []).filter(
      (id) => id !== b.dataset.removeFile,
    );
    renderChat(r);
  } else if (b.hasAttribute("data-capacity")) {
    renderCapacityDialog();
    $("capacityDialog").showModal();
  } else if (b.hasAttribute("data-density")) {
    compactBoard = !compactBoard;
    laneOffsets = {};
    render();
  } else if (b.hasAttribute("data-stress")) {
    toggleStress();
  } else if (b.dataset.lanePage) {
    stageFocus[page] = b.dataset.lanePage;
    laneOffsets[page + "|" + b.dataset.lanePage] = Number(b.dataset.offset);
    render();
  } else if (b.dataset.listOffset !== undefined) {
    listOffset = Number(b.dataset.listOffset);
    render();
  }
});
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (b && (b.dataset.filter || b.dataset.nav || b.dataset.view)) {
      listOffset = 0;
      laneOffsets = {};
    }
  },
  true,
);
$("search").addEventListener(
  "input",
  () => {
    listOffset = 0;
    laneOffsets = {};
  },
  true,
);

// Live changes never rebuild the board or chat while the manager is interacting.
let liveTimer = null,
  lastLiveEvent = "Симуляция остановлена",
  liveSeq = 0,
  liveNew = 2000;
const pendingBoard = new Set();
function refreshMetrics() {
  for (const f of ["unread", "deadline", "verify", "review"]) {
    const el = document.querySelector('[data-metric="' + f + '"] strong');
    if (el)
      el.textContent = rows.filter(
        (r) =>
          (!r.owner || isMine(r)) &&
          (f === "unread"
            ? r.unread
            : f === "deadline"
              ? deadlineState(r)
              : r.status === f),
      ).length;
  }
  const tasks = document.querySelector('[data-nav="tasks"] .n');
  if (tasks)
    tasks.textContent = rows.filter(
      (r) => (!r.owner || isMine(r)) && (hot(r) || r.unread),
    ).length;
}
function patchUnread(r) {
  for (const b of document.querySelectorAll("[data-quick-row]")) {
    if (b.dataset.quickRow !== r.id) continue;
    const n = unreadRole(r, b.dataset.quickRole);
    b.classList.toggle("unread", !!n);
    const badge = b.querySelector(".chat-count");
    if (badge && n) {
      badge.textContent = n;
      badge.setAttribute("aria-label", n + " непрочитанных");
    } else if (badge) badge.remove();
    else if (n) b.insertAdjacentHTML("beforeend", countBadge(n));
  }
  if (get()?.id === r.id && tab === "chat" && mobileDetail) {
    for (const b of document.querySelectorAll("[data-chat-role]")) {
      const role = b.dataset.chatRole,
        n = unreadRole(r, role),
        key = chatKey(r, role),
        last = roleName(r, role) ? chatMessages(r, role).at(-1) : null;
      const preview = b.querySelector(".role-preview");
      if (preview && last && !drafts[key])
        preview.textContent =
          (last.me ? "Вы: " : "") + (last.text || last.file || "Вложение");
      b.classList.toggle("has-unread", !!n);
      const host = b.querySelector(".role-status"),
        badge = host?.querySelector(".chat-count");
      if (badge && n) {
        badge.textContent = n;
        badge.setAttribute("aria-label", n + " непрочитанных");
      } else if (badge) badge.remove();
      else if (n) host?.insertAdjacentHTML("afterbegin", countBadge(n));
    }
  }
  refreshMetrics();
}
function markBoardUpdate(id) {
  const r = rows.find((x) => x.id === id);
  if (!scopeRow(r)) {
    if (r && document.querySelector('[data-row="' + CSS.escape(id) + '"]')) {
      document
        .querySelectorAll('[data-row="' + CSS.escape(id) + '"]')
        .forEach((el) => el.closest(".record,.board-card,.q-row")?.remove());
      refreshLaneCounts();
      refreshMetrics();
    }
    return;
  }
  pendingBoard.add(id);
  refreshLiveBoard();
}
function refreshLiveBoard() {
  const bar = $("liveBoard");
  bar.hidden = !pendingBoard.size;
  $("liveBoardText").textContent = pendingBoard.size
    ? "Изменения в карточках: " + pendingBoard.size + " · порядок сохранён"
    : "";
}
function refreshLaneCounts() {
  if (!isBoard()) return;
  const a = visible();
  for (const lane of boardStages()) {
    const items = a.filter((r) => lane.statuses.includes(r.status)),
      el = $("lane-" + lane.id),
      n = items.length;
    const strip = document.querySelector('[data-stage="' + lane.id + '"] b');
    if (strip) strip.textContent = n;
    if (el) {
      el.querySelector(".lane-count").textContent = n;
    }
  }
}
function applyLiveBoard() {
  if (
    document.querySelector("dialog[open]") ||
    (tab === "chat" && mobileDetail)
  )
    return;
  const board = $("boardScroll"),
    left = board?.scrollLeft || 0,
    top = board?.scrollTop || 0,
    listTop = $("list").scrollTop;
  pendingBoard.clear();
  render();
  const next = $("boardScroll");
  if (next) {
    next.scrollLeft = left;
    next.scrollTop = top;
  }
  $("list").scrollTop = listTop;
  refreshLiveBoard();
}
$("applyLive").onclick = applyLiveBoard;
function liveStep() {
  const kind = liveSeq++ % 3;
  if (kind === 0) {
    const person =
      capacityPeople[Math.floor(liveSeq / 3) % capacityPeople.length];
    person.state = person.state === "ready" ? "paused" : "ready";
    candidatePool = capacityPeople
      .filter((p) => p.state === "ready")
      .map((p) => p.name);
    renderCapacity();
    lastLiveEvent = "Доступность исполнителей обновлена";
  } else if (kind === 1) {
    const current = get(),
      r =
        tab === "chat" &&
        mobileDetail &&
        current?.owner &&
        current.status !== "closed"
          ? current
          : rows.find((x) => isMine(x) && x.executor && x.status === "work") ||
            rows.find((x) => isMine(x) && x.status !== "closed");
    if (r) {
      const role = r.executor
        ? tab === "chat" && mobileDetail && chatRole === "executor"
          ? "customer"
          : "executor"
        : "customer";
      demoReceive(r, role);
      lastLiveEvent = "Входящее сообщение · " + r.id;
    }
  } else {
    const r = {
      id: "З-" + liveNew++,
      kind: "app",
      title: "Новая консультация · демо",
      person: "Новый клиент",
      status: "new",
      amount: 0,
      due: "Не согласован",
      unread: 0,
      owner: false,
      desc: "Демонстрационная новая заявка из фонового потока.",
      files: [],
    };
    rows.push(r);
    unreadByRole[r.id] = { customer: 0, executor: 0 };
    markBoardUpdate(r.id);
    refreshLaneCounts();
    refreshMetrics();
    lastLiveEvent = "Новая заявка · " + r.id;
  }
  if ($("capacityDialog").open) renderCapacityDialog();
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.hasAttribute("data-live-settings")) {
    renderCapacityDialog();
    $("capacityDialog").showModal();
  } else if (b.hasAttribute("data-live-step")) liveStep();
  else if (b.hasAttribute("data-live-run")) {
    if (liveTimer) {
      clearInterval(liveTimer);
      liveTimer = null;
      lastLiveEvent = "Симуляция остановлена";
    } else {
      liveTimer = setInterval(liveStep, 5000);
      lastLiveEvent = "Фоновые события каждые 5 секунд";
    }
    renderCapacityDialog();
  }
});
// Deadline labels update without rebuilding cards, and newly urgent tasks wait for a board refresh.
function refreshDeadlines() {
  refreshMetrics();
  for (const el of document.querySelectorAll("[data-row]")) {
    const r = rows.find((x) => x.id === el.dataset.row);
    if (!r) continue;
    const old = el.querySelector(".deadline-alert"),
      html = deadlineHTML(r);
    if (old && html) {
      const tmp = document.createElement("div");
      tmp.innerHTML = html;
      const next = tmp.firstElementChild;
      if (old.textContent !== next.textContent)
        old.textContent = next.textContent;
      old.className = next.className;
    } else if (old && !html) old.remove();
    else if (html) el.insertAdjacentHTML("beforeend", html);
  }
}

// Collaboration demo: one shared in-memory model, three simulated manager identities.
const managers = Object.create(null);
let managerId = "",
  teamTransfer = null,
  actionSnapshot = null;
const managerName = (id) => managers[id] || "—";
function teamInit(r) {
  if (!r) return;
  if (!r.requestKey) r.requestKey = "request:" + r.id;
  if (!("managerId" in r))
    r.managerId = r.owner
      ? r.stress
        ? ["m1", "m2", "m3"][Number(r.id.split("-")[1]) % 3]
        : "m1"
      : null;
  if (r.owner && !r.managerId) r.owner = false;
  if (!r.owner) r.managerId = null;
  if (!r.teamAudit) r.teamAudit = [];
  return r;
}

function isMine(r) {
  return !!r && !!teamInit(r).owner && r.managerId === managerId;
}
function canAct(r) {
  return !!r && ((!r.owner && r.status === "new") || isMine(r));
}
function ownerText(r) {
  teamInit(r);
  return !r.owner
    ? "Свободная заявка"
    : isMine(r)
      ? "Моя · " + managerName(r.managerId)
      : "Ведёт " + managerName(r.managerId);
}
function ownerChip(r) {
  return `<span class="team-owner ${isMine(r) ? "mine" : ""}">${esc(ownerText(r))}</span>`;
}
function teamAudit(r, text, actor = managerId) {
  teamInit(r);
  r.teamAudit.push({
    text,
    actor,
    time:
      new Date().toLocaleString("ru-RU", { timeZone: "Europe/Moscow" }) +
      " МСК",
  });
  specLog(r, managerName(actor) + " · " + text);
}
function teamPanel(r) {
  return `<div class="team-panel"><div class="team-status-row"><b>Ответственный</b><span>${esc(ownerText(r))}</span></div><small>${r.owner ? "Заявка закреплена за одним менеджером." : "Любой менеджер может взять свободную заявку."}</small>${isMine(r) && r.status !== "closed" ? '<button type="button" class="secondary" data-team-transfer>Передать коллеге</button>' : ""}${
    isMine(r) && r.teamAudit.length
      ? `<details><summary>Журнал менеджеров · ${r.teamAudit.length}</summary><div class="team-audit">${r.teamAudit
          .slice()
          .reverse()
          .map(
            (x) =>
              `<div>${esc(x.text)}<small>${esc(managerName(x.actor))} · ${esc(x.time)}</small></div>`,
          )
          .join("")}</div></details>`
      : ""
  }</div>`;
}
const baseDetail = renderDetail;
renderDetail = function () {
  const r = get();
  if (r && !scopeRow(r)) {
    selected = null;
    $("detail").innerHTML =
      '<div class="empty">Запись больше недоступна.</div>';
    return;
  }
  if (r && r.owner && !isMine(r)) {
    $("main").classList.remove("chat-mode");
    if (tab === "chat") tab = "overview";
    $("detail").innerHTML =
      `<button class="back" id="back">← К списку</button><small>${esc(r.displayId || r.id)} · ${esc(info[r.status][0])}</small><h2>${esc(r.title)}</h2>${teamPanel(r)}<div class="team-locked"><b>Заказ ведёт другой менеджер</b><p class="hint">Доступны только общие сведения. Переписка, файлы, платежи и изменение статуса — у ответственного менеджера.</p></div>`;
    return;
  }
  baseDetail();
  if (r && tab !== "chat")
    $("detail")
      .querySelector(".facts")
      ?.insertAdjacentHTML("beforebegin", teamPanel(r));
};
const baseTools = toolsHTML;
toolsHTML = function (r) {
  return baseTools(r).replace(
    /(<div[^>]*id="chatTools"[^>]*>)/,
    "$1" + teamPanel(r),
  );
};
const baseChat = renderChat;
renderChat = function (r) {
  if (!isMine(r)) {
    renderDetail();
    return;
  }
  baseChat(r);
  const host = $("chatTools");
  if (host && !host.querySelector(".team-panel"))
    host.insertAdjacentHTML("afterbegin", teamPanel(r));
};
const baseShow = showModal;
showModal = function (edit = false) {
  const r = get();
  if (!canAct(r)) {
    toast("Действие доступно только ответственному менеджеру");
    return;
  }
  actionSnapshot = {
    r,
    manager: managerId,
    status: r.status,
    owner: r.managerId,
    stage: r.stageIndex || 0,
  };
  baseShow(edit);
  if (r.status === "new" && $("modal").open)
    $("fields").insertAdjacentHTML("beforeend", "");
};
function validSnapshot(s) {
  return (
    s &&
    s.manager === managerId &&
    s.r === get() &&
    canAct(s.r) &&
    s.r.managerId === s.owner &&
    s.r.status === s.status &&
    (s.r.stageIndex || 0) === s.stage
  );
}
// Check again at confirmation, not only when the modal was opened.
$("form").addEventListener(
  "submit",
  (e) => {
    if (!validSnapshot(actionSnapshot)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Данные изменились. Откройте актуальную карточку.");
      $("modal").close();
      render();
    }
  },
  true,
);
const baseSubmit = $("form").onsubmit;
$("form").onsubmit = function (e) {
  const r = get(),
    before = r?.status,
    actor = managerId,
    oldOwner = r?.managerId;
  let ret = baseSubmit.call(this, e);
  if (r && !$("modal").open) {
    teamInit(r);
    if (before !== r.status || oldOwner !== r.managerId) {
      teamAudit(
        r,
        before === "new"
          ? "Заявка закреплена за менеджером"
          : `${info[before][0]} → ${info[r.status][0]}`,
        actor,
      );
      renderDetail();
    } else if (action === "quote") {
      teamAudit(r, "Изменены условия заказа", actor);
      renderDetail();
    }
  }
  return ret;
};
let draftVault = {};
function swapStore(store, key, oldId, newId) {
  const old = draftVault[oldId] || (draftVault[oldId] = {});
  old[key] = { ...store };
  Object.keys(store).forEach((k) => delete store[k]);
  Object.assign(store, draftVault[newId]?.[key] || {});
}
$("managerSelect").onchange = (e) => {
  let next = e.target.value;
  if (!managers[next] || next === managerId) return;
  swapStore(drafts, "messages", managerId, next);
  swapStore(attachments, "attachments", managerId, next);
  swapStore(noteDrafts, "notes", managerId, next);
  managerId = next;
  selected = null;
  tab = "overview";
  mobileDetail = false;
  filter = page === "orders" ? "active" : "all";
  (isBoard() ? boardFilters : listFilters)[page] = filter;
  render();
  toast("Демо: вы работаете как " + managerName(managerId));
};
function openTransfer(r) {
  if (!isMine(r) || r.status === "closed") return;
  teamTransfer = {
    r,
    manager: managerId,
    owner: r.managerId,
    status: r.status,
  };
  $("teamOrder").textContent = r.id + " · " + r.title;
  $("teamTo").innerHTML = Object.entries(managers)
    .filter(([id]) => id !== managerId)
    .map(([id, name]) => `<option value="${id}">${esc(name)}</option>`)
    .join("");
  $("teamReason").value = "";
  $("teamDialog").showModal();
}
$("teamCancel").onclick = () => $("teamDialog").close();
$("teamForm").onsubmit = (e) => {
  e.preventDefault();
  const s = teamTransfer,
    r = s?.r,
    to = $("teamTo").value,
    reason = $("teamReason").value.trim();
  if (
    !s ||
    s.manager !== managerId ||
    !isMine(r) ||
    r.status !== s.status ||
    !managers[to] ||
    to === managerId ||
    !reason
  ) {
    toast("Условия изменились или причина не заполнена");
    return;
  }
  const from = managerId;
  r.managerId = to;
  teamAudit(
    r,
    `Передано: ${managerName(from)} → ${managerName(to)}. Причина: ${reason}`,
    from,
  );
  $("teamDialog").close();
  tab = "overview";
  render();
  toast("Передано: " + managerName(to));
};
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id === "teamRace") {
      const r = actionSnapshot?.r;
      if (r && !r.owner && r.status === "new") {
        const rival = Object.keys(managers).find((x) => x !== managerId);
        r.owner = true;
        r.managerId = rival;
        r.status = "quote";
        teamAudit(r, "Заявка закреплена за менеджером", rival);
        $("confirm").disabled = true;
        $("fields").innerHTML =
          `<div class="team-conflict"><b>Заявку уже взял другой менеджер</b><p>${esc(managerName(rival))} начал работу. Повторное закрепление недоступно.</p></div>`;
        markBoardUpdate(r.id);
        toast("Конфликт закрепления предотвращён");
      }
      e.stopImmediatePropagation();
      return;
    }
    if (b.hasAttribute("data-team-transfer")) {
      openTransfer(get());
      e.stopImmediatePropagation();
      return;
    }
    const id =
      b.dataset.nextRow ||
      b.dataset.quickRow ||
      b.dataset.editTerms ||
      b.dataset.stageOrder ||
      b.dataset.specOrder ||
      b.dataset.payOrder ||
      b.dataset.deliveryOrder;
    const r = id ? rows.find((x) => x.id === id) : null;
    if (r && !canAct(r)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Заказ закреплён за другим менеджером");
      return;
    }
  },
  true,
);
// Stage actions and payouts keep their own checks. Capture ownership at submit as well.
for (const id of [
  "stageChangeForm",
  "stagePayoutForm",
  "noteForm",
  "chatForm",
]) {
  document.addEventListener(
    "submit",
    (e) => {
      if (e.target.id !== id) return;
      const r =
        id === "stageChangeForm"
          ? specEdit?.r
          : id === "stagePayoutForm"
            ? payoutTarget?.r
            : get();
      if (!isMine(r)) {
        e.preventDefault();
        e.stopImmediatePropagation();
        toast("Ответственный изменился. Действие отменено.");
      }
    },
    true,
  );
}
// Add a compact ownership overview without changing the existing dashboard or the live event loop.
const baseRender = render;
render = function () {
  rows.forEach(teamInit);
  baseRender();
};

// V2.21 — access scope is per request, never per customer name.
function scopeRow(r) {
  return (
    !!r && (isMine(r) || (!r.owner && r.kind === "app" && r.status === "new"))
  );
}
function captureMaterials(r) {
  const input = $("orderFiles");
  if (!input?.files.length) return;
  const seen = r.materialSeen || (r.materialSeen = []);
  const fresh = Array.from(input.files).filter(
    (f) => !seen.includes(f.name + "|" + f.size + "|" + f.lastModified),
  );
  if (fresh.length) {
    r.materialIds = [...(r.materialIds || []), ...registerFiles(fresh)];
    seen.push(
      ...fresh.map((f) => f.name + "|" + f.size + "|" + f.lastModified),
    );
  }
}
function unreadTargets() {
  return rows
    .filter((r) => isMine(r) && r.status !== "closed")
    .flatMap((r) =>
      ["customer", "executor"]
        .filter((k) => roleName(r, k) && unreadRole(r, k) > 0)
        .map((k) => ({ r, role: k })),
    );
}
function openTarget(r, role) {
  if (!isMine(r) || !roleName(r, role)) return;
  page = inApps(r) ? "apps" : "orders";
  filter = page === "apps" ? "all" : "active";
  boardFilters[page] = listFilters[page] = filter;
  search = "";
  $("search").value = "";
  selected = r.id;
  tab = "chat";
  chatRole = role;
  mobileDetail = true;
  render();
}
function nextUnread() {
  const target =
    unreadTargets().find((x) => x.r !== get() || x.role !== chatRole) ||
    unreadTargets()[0];
  if (!target) {
    toast("Нет непрочитанных переписок");
    return;
  }
  openTarget(target.r, target.role);
}
function refreshNextUnread() {
  const n = unreadTargets().length;
  for (const b of document.querySelectorAll("[data-next-unread]")) {
    b.disabled = !n;
    b.textContent = n ? "Следующий непрочитанный · " + n : "Нет непрочитанных";
  }
}
const patchUnread221 = patchUnread;
patchUnread = function (r) {
  if (!scopeRow(r)) return;
  patchUnread221(r);
  refreshNextUnread();
};
const refreshRead221 = refreshRead;
refreshRead = function (r, role) {
  refreshRead221(r, role);
  refreshMetrics();
  refreshNextUnread();
};
function markUnreadAndBack() {
  const r = get();
  if (!isMine(r) || !roleName(r, chatRole)) return;
  const u =
    unreadByRole[r.id] || (unreadByRole[r.id] = { customer: 0, executor: 0 });
  u[chatRole] = Math.max(1, u[chatRole] || 0);
  r.unread = unreadRole(r, "customer") + unreadRole(r, "executor");
  tab = "overview";
  mobileDetail = false;
  render();
  toast("Переписка отмечена непрочитанной");
}
// All attachments are scoped to this request, not the user. Pending personal drafts are excluded.
function showGallery(r) {
  if (!isMine(r)) return;
  const groups = [];
  const used = new Set();
  const legacy = new Set();
  function add(label, ids) {
    const clean = (ids || []).filter(
      (id) => fileRegistry.has(id) && !used.has(id),
    );
    clean.forEach((id) => used.add(id));
    if (clean.length)
      groups.push(
        `<section class="gallery-section"><h3>${esc(label)} · ${clean.length}</h3>${fileStack(clean)}</section>`,
      );
  }
  function fromMessages(label, msgs) {
    add(
      label,
      msgs.flatMap((m) => m.fileIds || []),
    );
    msgs.forEach((m) => {
      if (m.file) legacy.add(m.file);
    });
  }
  add("Материалы ТЗ", r.materialIds);
  for (const [i, t] of (r.paymentStages || [r]).entries()) {
    const prefix = r.paymentStages ? "Этап " + (i + 1) + " · " : "";
    add(prefix + "Чеки заказчика", t.receiptIds);
    for (const h of t.receiptHistory || [])
      add(prefix + "Отклонённые чеки", h.ids);
    add(prefix + "Чеки выплат", t.payoutFileIds);
  }
  fromMessages("Переписка с заказчиком", chatMessages(r, "customer"));
  if (r.executor)
    fromMessages(
      "Переписка с исполнителем · " + r.executor,
      chatMessages(r, "executor"),
    );
  for (const a of r.archivedChats || [])
    fromMessages("Архив исполнителя · " + a.name, a.messages || []);
  for (const f of r.files || []) legacy.add(f);
  const actualNames = new Set([...used].map((id) => fileRegistry.get(id).name));
  const remaining = [...legacy].filter((n) => !actualNames.has(n));
  $("chatInfoTitle").textContent = "Все файлы · " + r.id;
  $("chatInfoBody").innerHTML =
    `<p class="muted">Вложения только этой заявки/заказа · ${used.size} доступно для просмотра и скачивания</p>${groups.join("")}${remaining.length ? `<section class="gallery-section"><h3>Материалы без загруженного оригинала</h3>${remaining.map((n) => `<div class="gallery-legacy">${esc(n)}<br><small>В демо сохранено только имя</small></div>`).join("")}</section>` : ""}${!groups.length && !remaining.length ? '<p class="empty">Вложений пока нет</p>' : ""}`;
  $("chatInfo").showModal();
}
function showChatSearch(r) {
  if (!isMine(r)) return;
  $("chatInfoTitle").textContent = "Поиск по переписке · " + r.id;
  $("chatInfoBody").innerHTML =
    '<label for="chatSearch221">Текст или название файла</label><input id="chatSearch221" type="search" placeholder="Введите запрос…"><div class="chat-search-results" id="chatSearchResults" aria-live="polite"></div>';
  $("chatInfo").showModal();
  const inp = $("chatSearch221");
  function results() {
    const q = inp.value.trim().toLocaleLowerCase("ru");
    const hits = q
      ? ["customer", "executor"]
          .filter((k) => roleName(r, k))
          .flatMap((k) =>
            chatMessages(r, k)
              .map((m, i) => ({ m, i, k }))
              .filter(({ m }) =>
                [
                  m.text,
                  m.file,
                  ...(m.fileIds || []).map((id) => fileRegistry.get(id)?.name),
                ]
                  .join(" ")
                  .toLocaleLowerCase("ru")
                  .includes(q),
              ),
          )
      : [];
    $("chatSearchResults").innerHTML = q
      ? hits.length
        ? `<small>Найдено: ${hits.length}</small>` +
          hits
            .map(
              ({ m, i, k }) =>
                `<button data-search-role="${k}" data-search-index="${i}"><small>${roleTitle(k)} · ${esc(m.time || "")}</small>${esc(m.text || m.file || (m.fileIds || []).map((id) => fileRegistry.get(id)?.name).join(", ") || "Вложение")}</button>`,
            )
            .join("")
        : '<p class="muted">Ничего не найдено</p>'
      : '<p class="muted">Поиск по обеим активным перепискам.</p>';
  }
  inp.oninput = results;
  results();
  inp.focus();
}
// System event journal is internal, not part of outgoing Telegram messages.
function addInternalEvents(r) {
  const thread = $("thread");
  if (!thread) return;
  const events = r.events || [];
  if (!events.length) return;
  const node = document.createElement("div");
  node.className = "internal-event";
  node.innerHTML =
    "<b>Внутреннее событие · только менеджеру</b>" +
    esc(events.at(-1)) +
    (events.length > 1
      ? "<details><summary>Предыдущие события · " +
        (events.length - 1) +
        "</summary>" +
        events
          .slice(0, -1)
          .map(
            (t) =>
              '<div style="padding:5px 0;border-top:1px solid var(--line)">' +
              esc(t) +
              "</div>",
          )
          .join("") +
        "</details>"
      : "");
  thread.append(node);
}
const chat221 = renderChat;
renderChat = function (r) {
  chat221(r);
  if (!isMine(r) || tab !== "chat") return;
  const top = document.querySelector(".chat-top");
  if (!top) return;
  top.insertAdjacentHTML(
    "beforeend",
    `<div class="chat-utilities"><button type="button" class="secondary next-unread" data-next-unread>Следующий непрочитанный</button><button type="button" class="secondary" data-mark-unread>Отметить непрочитанным</button><button type="button" class="secondary" data-chat-gallery>Файлы заявки</button><button type="button" class="secondary" data-chat-search>Поиск в чате</button></div>`,
  );
  const thread = $("thread"),
    atEnd = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 70;
  addInternalEvents(r);
  if (atEnd) thread.scrollTop = thread.scrollHeight;
  refreshNextUnread();
};
// Action queue. Cards in Kanban are unchanged.
function queueItems() {
  const a = visible();
  let out = [];
  for (const r of a) {
    if (!scopeRow(r)) continue;
    const add = (
      group,
      label,
      kind = "card",
      role = "",
      idx = null,
      amount = null,
    ) => out.push({ r, group, label, kind, role, idx, amount });
    if (page === "finance") {
      if (r.status === "verify")
        add(
          "Проверить поступления",
          "Проверить чек",
          "next",
          "",
          null,
          currentStage(r)?.price ?? r.amount,
        );
      if (r.status === "payout" && !r.paymentStages)
        add(
          "Выплаты исполнителям",
          "Подтвердить выплату",
          "next",
          "",
          null,
          r.payout,
        );
      for (const p of pendingPayouts(r))
        add(
          "Выплаты исполнителям",
          "Выплатить за этап " + (p.i + 1),
          "stage",
          "",
          p.i,
          p.x.fee,
        );
      if (r.status === "refund")
        add("Возвраты", "Подтвердить возврат", "next", "", null, r.amount);
      continue;
    }
    const filterAllows = (...fs) => filter === "all" || fs.includes(filter);
    if (filterAllows("unread") && isMine(r))
      for (const role of ["customer", "executor"])
        if (roleName(r, role) && unreadRole(r, role))
          add(
            "Непрочитанные сообщения",
            roleTitle(role) + " · " + unreadRole(r, role) + " новых",
            "chat",
            role,
          );
    if (filterAllows("deadline") && deadlineState(r))
      add("Контроль сроков", deadlineState(r).text);
    if (
      filterAllows("verify", "review", "payout") &&
      [
        "verify",
        "review",
        "refund",
        "new",
        "quote",
        "ready",
        "payout",
      ].includes(r.status) &&
      !(r.status === "payout" && r.paymentStages) &&
      (filter === "all" || filter === r.status)
    )
      add("Нужны действия", info[r.status][1] || info[r.status][0], "next");
    if (filterAllows("payout"))
      for (const p of pendingPayouts(r))
        add(
          "Нужны действия",
          "Выплатить за этап " + (p.i + 1),
          "stage",
          "",
          p.i,
          p.x.fee,
        );
    if (
      filter === "all" &&
      r.paymentStages?.some((x) =>
        ["pending", "search"].includes(x.revisionState),
      )
    )
      add("Согласование и поиск", "Проверить изменения ТЗ / поиск");
    if (filter === "all" && r.status === "agree")
      add("Согласование и поиск", "Открыть согласование");
  }
  return out;
}
function drawQueue() {
  if (
    !["tasks", "finance"].includes(page) ||
    isBoard() ||
    (tab === "chat" && mobileDetail)
  )
    return;
  const list = $("list"),
    items = queueItems(),
    groups =
      page === "finance"
        ? ["Проверить поступления", "Выплаты исполнителям", "Возвраты"]
        : [
            "Замечания заказчика",
            "Материалы на проверке",
            "Нужны действия",
            "Непрочитанные сообщения",
            "Контроль сроков",
            "Согласование и поиск",
          ];
  let offset = Math.min(
    listOffset,
    Math.max(0, Math.floor((items.length - 1) / 30) * 30),
  );
  const sliced = items.slice(offset, offset + 30);
  list.innerHTML = `<div class="queue-head"><div><h2>${page === "finance" ? "Операции к обработке" : "Мои действия"}</h2><small>${items.length} действий · только ваше рабочее пространство</small></div><button class="secondary next-unread" data-next-unread>Следующий непрочитанный</button></div>${groups
    .map((g) => {
      const a = sliced.filter((x) => x.group === g);
      return a.length
        ? `<section class="queue-group"><h3>${esc(g)} <small>${items.filter((x) => x.group === g).length}</small></h3>${a.map(({ r, label, kind, role, idx, amount }) => `<div class="q-row"><button class="q-main" data-row="${esc(r.id)}"><small>${esc(r.displayId || r.id)} · ${esc(r.person)}</small><b>${esc(r.title)}</b><small>${esc(r.due)}${isContinuation(r) ? " · Продолжение заказа" : ""}</small></button><div class="q-meta"><b>${esc(label)}</b><small>${amount !== null ? rub(amount) : esc(info[r.status][0])}</small></div><div class="q-actions">${kind === "materials" ? `<button class="secondary q-primary" data-review-material226="${esc(r.id)}">Проверить файлы →</button>` : kind === "feedback" ? `<button class="secondary q-primary" data-feedback226="${esc(r.id)}">Разобрать →</button>` : kind === "chat" ? `<button class="secondary q-primary" data-quick-row="${esc(r.id)}" data-quick-role="${role}">Ответить ${countBadge(unreadRole(r, role))}</button>` : kind === "next" ? `<button class="secondary q-primary" data-next-row="${esc(r.id)}">${r.status === "verify" ? "Проверить" : r.status === "payout" ? "Выплатить" : r.status === "refund" ? "Возврат" : r.status === "new" ? "Взять" : r.status === "quote" ? "Оформить" : r.status === "review" ? "Проверить" : r.status === "ready" ? "Выдать" : "Открыть"} →</button>` : kind === "stage" ? `<button class="secondary q-primary" data-q-payout="${idx}" data-q-order="${esc(r.id)}">Выплата →</button>` : `<button class="secondary" data-row="${esc(r.id)}">Открыть →</button>`}</div></div>`).join("")}</section>`
        : "";
    })
    .join(
      "",
    )}${!items.length ? '<div class="queue-empty">Нет операций, требующих вашего внимания.</div>' : ""}${items.length > 30 ? listPager(items.length) : ""}`;
  refreshNextUnread();
}
const render221 = render;
render = function () {
  if (filter === "others") filter = page === "orders" ? "active" : "all";
  render221();
  $("main").classList.toggle(
    "focus-queue",
    ["tasks", "finance"].includes(page) && !isBoard(),
  );
  drawQueue();
  if (isBoard() && tab !== "chat")
    $("viewbar").insertAdjacentHTML(
      "beforeend",
      '<button class="secondary next-unread" data-next-unread>Следующий непрочитанный</button>',
    );
  refreshNextUnread();
};
// Stable background updates: no list rebuild on inbound events. Indicate changed queue explicitly.
const patchQueueUnread = patchUnread;
patchUnread = function (r) {
  patchQueueUnread(r);
  if (
    scopeRow(r) &&
    ["tasks", "finance"].includes(page) &&
    !isBoard() &&
    tab !== "chat"
  ) {
    markBoardUpdate(r.id);
  }
};
// Only visible ownership is eligible for background conversation simulation.
const liveStep221 = liveStep; // existing live source is external; UI filters its notifications.
// Route queue shortcuts and chat utility actions before existing delegated handlers.
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const r = get();
    if (b.hasAttribute("data-next-unread")) nextUnread();
    else if (b.hasAttribute("data-mark-unread")) markUnreadAndBack();
    else if (b.hasAttribute("data-chat-gallery")) showGallery(r);
    else if (b.hasAttribute("data-chat-search")) showChatSearch(r);
    else if (b.dataset.searchRole !== undefined) {
      const idx = Number(b.dataset.searchIndex);
      $("chatInfo").close();
      openChat(b.dataset.searchRole);
      const el = $("thread")?.querySelectorAll(".msg")[idx];
      if (el) {
        el.scrollIntoView({ block: "center" });
        el.classList.add("chat-hit");
      }
    } else if (b.dataset.qPayout !== undefined) {
      const row = rows.find((x) => x.id === b.dataset.qOrder);
      if (!isMine(row)) return;
      selected = row.id;
      mobileDetail = true;
      tab = "overview";
      render();
      const actionButton = document.querySelector(
        `[data-pay-order="${CSS.escape(row.id)}"][data-pay-stage="${b.dataset.qPayout}"]`,
      );
      if (actionButton) actionButton.click();
    } else return;
    e.preventDefault();
    e.stopImmediatePropagation();
  },
  true,
);
// Keep financial operations correctly scoped even with an independent stage payout.
const visible221 = visible;
visible = function () {
  return visible221().filter(
    (r) =>
      scopeRow(r) &&
      (page !== "finance" ||
        (filter === "all"
          ? ["verify", "refund", "payout"].includes(r.status) ||
            pendingPayouts(r).length
          : filter === "payout"
            ? r.status === "payout" || pendingPayouts(r).length
            : r.status === filter)),
  );
};

// V2.23: request-scoped materials workspace. All state is local to this demo.
const materialDialog = document.createElement("dialog");
materialDialog.id = "materials222";
materialDialog.className = "materials-dialog";
document.body.append(materialDialog);
let matRow = null,
  matView = "manager",
  matFilter = "all",
  matQuery = "",
  matStage = "all",
  matBusy = false;
const matKey = (r) =>
  r.materialKey ||
  (r.materialKey =
    r.id +
    "-" +
    (globalThis.crypto?.randomUUID?.() || Math.random().toString(36).slice(2)));
function matState(r) {
  matKey(r);
  return (
    r.materialSpace ||
    (r.materialSpace = {
      items: [],
      token:
        globalThis.crypto?.randomUUID?.() ||
        Math.random().toString(36).slice(2),
      packages: [],
    })
  );
}
function matAdd(r, ids, source, comment = "") {
  let space = matState(r);
  for (let id of ids) {
    if (!fileRegistry.has(id) || space.items.some((x) => x.id === id)) continue;
    space.items.push({
      id,
      source,
      comment,
      internal: "",
      executorNote: "",
      status: "new",
      selected: false,
      stage: "all",
      time: new Date().toLocaleString("ru-RU"),
      supersedes: null,
    });
    if (!(r.materialIds || []).includes(id))
      (r.materialIds || (r.materialIds = [])).push(id);
  }
  return space;
}
function syncMat(r) {
  let space = matState(r);
  const financial = new Set();
  for (const t of r.paymentStages || [r]) {
    for (const id of [
      ...(t.receiptIds || []),
      ...(t.payoutFileIds || []),
      ...(t.receiptHistory || []).flatMap((h) => h.ids || []),
    ])
      financial.add(id);
  }
  matAdd(
    r,
    (r.materialIds || []).filter((id) => !financial.has(id)),
    "Менеджер",
  );
  for (const m of chatMessages(r, "customer").filter((m) => !m.result224))
    matAdd(
      r,
      (m.fileIds || []).filter((id) => !financial.has(id)),
      m.me ? "Менеджер" : "Telegram · заказчик",
      m.me ? "" : m.text || "",
    );
  return space;
}
function seedMat() {
  const r = rows.find((x) => x.id === "З-110");
  if (!r) return;
  const data = [
    [
      "Требования.txt",
      "Демонстрационные материалы\nПроектирование базы данных: описать сущности и связи.",
    ],
    [
      "Исходные данные.csv",
      "entity,description\nUser,Пользователь\nOrder,Заказ",
    ],
    [
      "Уточнения.txt",
      "Демонстрационный комментарий: проверить ограничения целостности.",
    ],
  ];
  matAdd(
    r,
    registerFiles(
      data.map(([n, t]) => new File([t], n, { type: "text/plain" })),
    ),
    "Ссылка · заказчик",
    "Первоначальные материалы (демо)",
  );
}
function matLink(r) {
  return (
    location.href.split("#")[0] +
    "#materials=" +
    encodeURIComponent(matState(r).token)
  );
}
function matSelected(r) {
  return syncMat(r).items.filter((x) => x.selected && x.status === "accepted");
}
function matSummary(r) {
  const s = syncMat(r);
  return `${s.items.filter((x) => x.status !== "deleted").length} файлов · ${s.items.filter((x) => x.status === "new").length} на проверке`;
}
function matButton(r) {
  return `<button type="button" class="secondary mat-entry" data-mat-open>▤ Материалы заявки <small>${esc(matSummary(r))}</small></button>`;
}
function matRender() {
  const r = matRow;
  if (!r || !isMine(r)) {
    materialDialog.close();
    return;
  }
  const s = syncMat(r),
    customer = matView === "customer";
  const list = s.items.filter((x) => {
    const f = fileRegistry.get(x.id);
    return (
      f &&
      (!customer || x.source.includes("заказчик")) &&
      (customer
        ? x.status !== "deleted"
        : matFilter === "all"
          ? x.status !== "deleted"
          : x.status === matFilter) &&
      (customer || matStage === "all" || x.stage === matStage) &&
      (!matQuery || f.name.toLowerCase().includes(matQuery.toLowerCase()))
    );
  });
  const stateLabel = {
    new: "На проверке",
    accepted: "Одобрен",
    excluded: "Не одобрен",
    deleted: "В корзине",
  };
  const canEdit = r.status !== "closed";
  materialDialog.innerHTML = `<div class="mat-head"><div><small>${customer ? "ДЕМОНСТРАЦИЯ СТРАНИЦЫ ЗАКАЗЧИКА" : "ФАЙЛОВОЕ ПРОСТРАНСТВО"}</small><h2>Материалы ${esc(r.displayId || r.id)}</h2><p>${esc(r.title)}</p></div><button class="secondary" data-mat-close aria-label="Закрыть">✕</button></div><div class="mat-scroll">${customer ? `<div class="mat-notice">Здесь заказчик загружает материалы по своей заявке. В демо это тот же браузер, без реального доступа по сети.</div>` : `<div class="mat-link"><div><b>Ссылка для заказчика</b><small>Ссылка станет доступна после подключения сервера</small></div><div class="mat-actions"></div></div><div class="mat-stats"><span><b>${s.items.filter((x) => x.status !== "deleted").length}</b> файлов</span><span><b>${s.items.filter((x) => x.status === "new").length}</b> на проверке</span><span><b>${matSelected(r).length}</b> в комплекте</span></div>`}${canEdit ? `<details class="mat-upload" ${customer ? "open" : ""}><summary>${customer ? "Загрузить новые материалы" : "＋ Добавить файлы"}</summary><label for="matUpload">${customer ? "Добавить материалы" : "Добавить файлы менеджера"}</label><input id="matUpload" type="file" multiple><label for="matUploadNote">Комментарий к загрузке</label><textarea id="matUploadNote" rows="2" placeholder="Что содержат эти файлы?"></textarea><button class="primary" data-mat-upload>Загрузить выбранные файлы</button><small id="matUploadStatus" aria-live="polite"></small></details>` : ""}${
    customer
      ? ""
      : `<div class="mat-toolbar"><input id="matSearch" type="search" value="${esc(matQuery)}" placeholder="Поиск по названию"><select id="matFilter" aria-label="Статус проверки"><option value="all">Все материалы</option>${Object.entries(
          stateLabel,
        )
          .map(
            ([v, n]) =>
              `<option value="${v}" ${matFilter === v ? "selected" : ""}>${n}</option>`,
          )
          .join(
            "",
          )}</select><button class="secondary" data-mat-all ${canEdit ? "" : "disabled"}>Выбрать проверенные</button><button class="secondary" data-mat-download-all>Скачать выбранные</button></div>`
  }<div class="mat-list">${
    list
      .map((x) => {
        const f = fileRegistry.get(x.id);
        const old = s.items.find((t) => t.id === x.supersedes);
        return `<article class="mat-file"><div class="mat-file-top">${customer ? "" : `<input type="checkbox" aria-label="Выбрать ${esc(f.name)}" data-mat-select="${esc(x.id)}" ${x.selected ? "checked" : ""} ${!["new", "accepted"].includes(x.status) || !canEdit ? "disabled" : ""}>`}<div class="mat-name"><b>${esc(f.name)}</b><small>${fileSize(f.size)} · ${esc(x.source)} · ${esc(x.time)}</small>${old ? `<small>Новая редакция вместо ${esc(fileRegistry.get(old.id)?.name || "файла")}</small>` : ""}${x.status === "new" ? `<small>Выберите файл, чтобы одобрить его и добавить в комплект.</small>` : ""}${x.comment ? `<p>${esc(x.comment)}</p>` : ""}${x.status === "excluded" && x.rejectReason ? `<p class="mat-reject">Не одобрен: ${esc(x.rejectReason)}</p>` : ""}</div>${customer ? (x.status === "excluded" ? '<span class="mat-state excluded">Не одобрен</span>' : "") : `<span class="mat-state ${x.status}">${stateLabel[x.status]}</span>`}</div><div class="mat-actions"><button type="button" class="secondary" data-preview-file="${esc(x.id)}">◉ Посмотреть</button><a class="secondary" href="${esc(f.url)}" download="${esc(f.name)}">↓ Скачать</a>${customer || !canEdit ? "" : x.status === "deleted" ? `<button class="secondary" data-mat-restore="${esc(x.id)}">Восстановить</button>` : `<button class="secondary" data-mat-status="accepted" data-mid="${esc(x.id)}" ${x.status === "accepted" ? "disabled" : ""}>Одобрить и выбрать</button><button class="secondary mat-danger" data-mat-reject="${esc(x.id)}" ${x.status === "excluded" ? "disabled" : ""}>Не одобрить</button><button class="secondary mat-danger" data-mat-trash="${esc(x.id)}">Удалить</button>`}</div>${
          customer || x.status === "deleted"
            ? ""
            : `<details class="mat-extra"><summary>Комментарии и назначение</summary><label>Внутренний комментарий (только менеджер)</label><textarea rows="2" data-mat-field="internal" data-mid="${esc(x.id)}" ${canEdit ? "" : "disabled"}>${esc(x.internal)}</textarea><label>Комментарий для исполнителя (в комплекте ТЗ)</label><textarea rows="2" data-mat-field="executorNote" data-mid="${esc(x.id)}" ${canEdit ? "" : "disabled"}>${esc(x.executorNote)}</textarea><label>Относится к этапу</label><select data-mat-field="stage" data-mid="${esc(x.id)}" ${canEdit ? "" : "disabled"}><option value="all">Весь заказ</option>${(quoteRow === r && $("paymentMode")?.value === "stages" ? readStagePlan() : r.paymentStages || []).map((st, i) => `<option value="${i}" ${String(i) === x.stage ? "selected" : ""}>${i + 1}. ${esc(st.name)}</option>`).join("")}</select><label>Заменяет предыдущий файл (не удаляет оригинал)</label><select data-mat-field="supersedes" data-mid="${esc(x.id)}" ${canEdit ? "" : "disabled"}><option value="">Не заменяет</option>${s.items
                .filter((y) => y.id !== x.id)
                .map(
                  (y) =>
                    `<option value="${y.id}" ${x.supersedes === y.id ? "selected" : ""}>${esc(fileRegistry.get(y.id)?.name || y.id)}</option>`,
                )
                .join("")}</select></details>`
        }</article>`;
      })
      .join("") || '<p class="empty">Материалов по этому фильтру нет</p>'
  }</div>${customer ? "" : `<details class="mat-extra"><summary>Утверждённые комплекты · ${s.packages.length}</summary>${s.packages.map((p, i) => `<div class="mat-package"><b>Комплект ${i + 1} · ${esc(p.time)}</b>${p.files.map((f) => `<div>${esc(fileRegistry.get(f.id)?.name || f.name)}${f.note ? " — " + esc(f.note) : ""}</div>`).join("") || "<small>Без файлов</small>"}</div>`).join("") || '<p class="muted">Комплект фиксируется при формировании заказа. Новые загрузки его не изменяют.</p>'}</details><div class="mat-ufs-tools ux29-row"><button type="button" class="secondary" data-ufs-semantic>Поиск UFS</button><button type="button" class="secondary" data-ufs-completeness>Комплектность</button><button type="button" class="secondary" data-ufs-manifest>Манифест выдачи</button></div><button class="secondary" data-mat-gallery>Все вложения заявки, чеки и результаты</button><button class="primary" data-mat-package>Комплект для исполнителя →</button>`}</div><div class="mat-footer">${customer ? "" : `<small>${matSelected(r).length} проверенных файлов выбрано для комплекта. ${["quote", "wait"].includes(r.status) ? "Выбор используется при оформлении или изменении условий до оплаты." : "Изменения выбора не меняют действующее ТЗ."}</small><button class="primary" data-mat-close>Готово</button>`}</div>`;
}
function openMaterials(r, view = "manager") {
  if (!isMine(r)) return;
  matRow = r;
  matView = view;
  matQuery = "";
  matFilter = "all";
  matStage = "all";
  matRender();
  if (!materialDialog.open) materialDialog.showModal();
}
function refreshMatEntry() {
  if (quoteRow && $("matQuoteSelected"))
    $("matQuoteSelected").innerHTML = quoteSelectedMaterials(quoteRow);
  if (quoteRow && $("matQuoteSummary"))
    $("matQuoteSummary").textContent =
      matSummary(quoteRow) + " · выбрано " + matSelected(quoteRow).length;
  document.querySelectorAll(".mat-entry small").forEach((e) => {
    if (get() === matRow) e.textContent = matSummary(matRow);
  });
}
materialDialog.addEventListener("close", refreshMatEntry);
materialDialog.addEventListener("input", (e) => {
  const t = e.target,
    x = matRow && matState(matRow).items.find((x) => x.id === t.dataset.mid);
  if (x && t.dataset.matField && t.tagName === "TEXTAREA")
    x[t.dataset.matField] = t.value;
  if (t.id === "matSearch") {
    matQuery = t.value;
    const pos = t.selectionStart;
    matRender();
    $("matSearch").focus();
    $("matSearch").setSelectionRange(pos, pos);
  }
});
materialDialog.addEventListener("change", (e) => {
  const t = e.target,
    s = matState(matRow);
  if (t.id === "matFilter") {
    matFilter = t.value;
    matRender();
  } else if (t.dataset.matSelect) {
    const x = s.items.find((x) => x.id === t.dataset.matSelect);
    if (x && ["new", "accepted"].includes(x.status)) {
      if (t.checked) x.status = "accepted";
      x.selected = t.checked;
    }
    matRender();
  } else if (t.dataset.matField) {
    let x = s.items.find((x) => x.id === t.dataset.mid);
    if (x) {
      const key = t.dataset.matField;
      if (key === "supersedes") {
        let next = t.value || null,
          cursor = next;
        const seen = new Set([x.id]);
        while (cursor) {
          if (seen.has(cursor)) {
            toast("Нельзя создать цикл версий");
            t.value = x.supersedes || "";
            return;
          }
          seen.add(cursor);
          cursor = s.items.find((y) => y.id === cursor)?.supersedes;
        }
        x.supersedes = next;
      } else x[key] = t.value || null;
    }
  }
});
materialDialog.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || !matRow || !isMine(matRow)) return;
  const r = matRow,
    s = matState(r);
  if (b.hasAttribute("data-mat-close")) {
    materialDialog.close();
    return;
  }
  if (
    b.hasAttribute("data-mat-customer") ||
    b.hasAttribute("data-mat-manager")
  ) {
    matView = matView === "customer" ? "manager" : "customer";
    matQuery = "";
    matRender();
    return;
  }
  if (b.hasAttribute("data-mat-copy")) {
    try {
      await navigator.clipboard.writeText(matLink(r));
      toast("Демо-ссылка скопирована");
    } catch {
      prompt("Локальная демо-ссылка", matLink(r));
    }
    return;
  }
  if (b.hasAttribute("data-mat-send")) {
    sendCustomerDemo(
      r,
      "Загрузите материалы по ссылке (локальное демо): " + matLink(r),
    );
    (r.events || (r.events = [])).push(
      "Демо: ссылка на материалы отправлена заказчику",
    );
    toast("Ссылка добавлена в демо-чат");
    return;
  }
  if (b.hasAttribute("data-mat-rotate")) {
    if (!confirm("Отозвать прежнюю ссылку и создать новую?")) return;
    s.token =
      globalThis.crypto?.randomUUID?.() || Math.random().toString(36).slice(2);
    (r.events || (r.events = [])).push("Демо: ссылка на материалы обновлена");
    toast("Новая демо-ссылка создана");
    return;
  }
  if (b.hasAttribute("data-mat-upload")) {
    if (matBusy) return;
    let fs = [...$("matUpload").files],
      note = $("matUploadNote").value.trim();
    if (!fs.length) {
      $("matUploadStatus").textContent = "Выберите файлы";
      return;
    }
    if (fs.some((f) => f.size > 50 * 1024 * 1024)) {
      $("matUploadStatus").textContent = "В демо максимум 50 МБ на файл";
      return;
    }
    matBusy = true;
    try {
      const ids = registerFiles(fs);
      matAdd(
        r,
        ids,
        matView === "customer" ? "Ссылка · заказчик" : "Менеджер",
        note,
      );
      if (matView === "customer") {
        chatMessages(r, "customer").push({
          text: "Новые материалы по ссылке" + (note ? " — " + note : ""),
          me: false,
          fileIds: ids,
          time: nowFileTime(),
        });
        const u =
          unreadByRole[r.id] ||
          (unreadByRole[r.id] = { customer: 0, executor: 0 });
        u.customer = (u.customer || 0) + 1;
        r.unread = unreadRole(r, "customer") + unreadRole(r, "executor");
        patchUnread(r);
      }
      (r.events || (r.events = [])).push("Добавлено материалов: " + ids.length);
      matRender();
      toast("Материалы добавлены в демо");
    } finally {
      matBusy = false;
    }
    return;
  }
  if (b.dataset.matStatus) {
    const x = s.items.find((x) => x.id === b.dataset.mid);
    if (x) {
      x.status = b.dataset.matStatus;
      if (x.status !== "accepted") x.selected = false;
      else {
        x.rejectReason = "";
        x.selected = true;
      }
      matRender();
    }
    return;
  }
  if (b.hasAttribute("data-mat-all")) {
    s.items.forEach((x) => (x.selected = x.status === "accepted"));
    matRender();
    return;
  }
  if (b.hasAttribute("data-mat-download-all")) {
    const ids = matSelected(r);
    if (!ids.length) {
      toast("Выберите проверенные файлы");
      return;
    }
    for (const x of ids) {
      const f = fileRegistry.get(x.id),
        a = document.createElement("a");
      a.href = f.url;
      a.download = f.name;
      a.click();
    }
    return;
  }
  if (b.hasAttribute("data-mat-gallery")) {
    materialDialog.close();
    showGallery(r);
  }
});
const capture222 = captureMaterials;
captureMaterials = function (r) {
  capture222(r);
  syncMat(r);
};
function quoteSelectedMaterials(r) {
  const selected = matSelected(r);
  return `<b>Выбрано · ${selected.length}</b>${selected.length
    ? selected.map(item => `<div class="file quote-selected-file"><button type="button" class="quote-file-name" data-preview-file="${esc(item.id)}">${esc(fileRegistry.get(item.id)?.name || item.name || "Файл")}</button><button type="button" class="secondary quote-file-remove" data-quote-remove="${esc(item.id)}" aria-label="Убрать из комплекта" title="Убрать из комплекта">🗑</button></div>`).join("")
    : '<p class="field-note">Файлы для исполнителя пока не выбраны.</p>'}`;
}
const quoteFields222 = quoteFields;
quoteFields = function (r) {
  const html = quoteFields222(r);
  return html.replace(
    /<label for="orderFiles">Материалы заказчика<\/label>[\s\S]*?<input id="orderFiles" type="file" multiple>/,
    `<label>Материалы для исполнителя</label>
    <div class="quote-material-actions">
      <button type="button" class="secondary" data-mat-quote>Выбрать из хранилища заявки</button>
    </div>
    <input id="orderFiles" type="file" multiple hidden>
    <div id="matQuoteSelected">${quoteSelectedMaterials(r)}</div>
    <div id="draftFiles" hidden></div>`,
  );
};
const detail222 = renderDetail;
renderDetail = function () {
  detail222();
  const r = get();
  if (isMine(r) && tab !== "chat" && $("detail").querySelector(".facts"))
    $("detail")
      .querySelector(".facts")
      .insertAdjacentHTML("afterend", matButton(r));
};
const chat222 = renderChat;
renderChat = function (r) {
  chat222(r);
  if (isMine(r) && tab === "chat") {
    const b = document.querySelector("[data-chat-gallery]");
    if (b) {
      b.removeAttribute("data-chat-gallery");
      b.setAttribute("data-mat-open", "");
      b.textContent = "Материалы заявки";
    }
    const tools = $("chatTools");
    if (tools) {
      const b = tools.querySelector('[data-chat-info="overview"]');
      if (b) {
        b.removeAttribute("data-chat-info");
        b.setAttribute("data-mat-open", "");
        b.textContent = "▤ Материалы заявки";
      }
    }
  }
};
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("[data-mat-open],[data-mat-quote]");
    if (!b) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const r = b.hasAttribute("data-mat-quote") ? quoteRow : get();
    if (!isMine(r)) return;
    if (b.hasAttribute("data-mat-quote")) captureMaterials(r);
    openMaterials(r);
  },
  true,
);
// Freeze only explicitly accepted file IDs and comments, never the entire intake folder.
const submit222 = $("form").onsubmit;
$("form").onsubmit = function (e) {
  const r = get();
  if (
    action === "quote" &&
    isMine(r) &&
    validateQuote() &&
    (!quoteEdit || r.status === "wait")
  ) {
    captureMaterials(r);
    const s = matState(r);
    s.packages.push({
      time: new Date().toLocaleString("ru-RU"),
      files: matSnapshot223(r),
    });
    r.approvedMaterialPackage = s.packages.at(-1);
    (r.events || (r.events = [])).push(
      "Зафиксирован комплект материалов: " +
        r.approvedMaterialPackage.files.length +
        " файл(ов)",
    );
  }
  return submit222.call(this, e);
};

function demoMaterialHash() {
  if (!location.hash.startsWith("#materials=")) return;
  const token = decodeURIComponent(location.hash.slice(11));
  const r = rows.find((r) => r.materialSpace?.token === token && isMine(r));
  if (r) openMaterials(r, "customer");
  else toast("Ссылка недоступна в этом сеансе демо");
}

// V2.23: review, reversible removal, and an isolated executor material snapshot.
const pkgDialog = document.createElement("dialog");
pkgDialog.className = "materials-dialog";
pkgDialog.id = "package223";
document.body.append(pkgDialog);
const reviewDialog = document.createElement("dialog");
reviewDialog.className = "materials-dialog";
reviewDialog.style.maxWidth = "490px";
document.body.append(reviewDialog);
function matSnapshot223(r, i = null) {
  return matSelected(r)
    .filter((x) => i === null || x.stage === "all" || x.stage === String(i))
    .map((x) => ({
      id: x.id,
      name: fileRegistry.get(x.id).name,
      note: x.executorNote || "",
      stage: x.stage,
    }));
}
function stagePackage223(r, i) {
  const st = r.paymentStages?.[i];
  return (
    st?.materialPackage || {
      version: 1,
      files: (r.approvedMaterialPackage?.files || []).filter(
        (f) => !st || f.stage === "all" || f.stage === String(i),
      ),
    }
  );
}
function promoteMaterial223(x) {
  if (x.pendingMaterialPackage) {
    x.materialPackage = x.pendingMaterialPackage;
    delete x.pendingMaterialPackage;
  }
}
function fileInPackage223(r, id) {
  return (
    (matState(r).packages || []).some((p) =>
      p.files.some((f) => f.id === id),
    ) ||
    (r.paymentStages || []).some((x) =>
      [
        x.materialPackage,
        x.pendingMaterialPackage,
        ...(x.materialHistory || []),
      ].some((p) => p?.files?.some((f) => f.id === id)),
    )
  );
}
function renderReview223(r, x, mode) {
  const f = fileRegistry.get(x.id),
    used = fileInPackage223(r, x.id);
  reviewDialog.innerHTML = `<div class="mat-head"><div><small>${esc(f.name)}</small><h2>${mode === "reject" ? "Не одобрить файл" : "Удалить из материалов"}</h2></div><button class="secondary" data-review-close>✕</button></div><div class="mat-scroll"><p>${mode === "reject" ? "Файл не войдёт в новый комплект. Заказчик увидит причину и сможет загрузить исправленный документ." : "Файл переместится в корзину, его можно восстановить. Переписка и история сохранятся."}</p>${used ? '<div class="mat-notice">Файл уже входит в зафиксированный комплект. Этот комплект не изменится; для замены требуется новая редакция ТЗ.</div>' : ""}${mode === "reject" ? '<label for="reason223">Причина для заказчика *</label><textarea id="reason223" rows="3" placeholder="Например, документ не открывается или устарел"></textarea>' : ""}</div><div class="mat-footer"><button class="secondary" data-review-close>Отмена</button><button class="primary" id="reviewConfirm223" ${mode === "reject" ? "disabled" : ""}>${mode === "reject" ? "Отклонить и уведомить" : "В корзину"}</button></div>`;
  reviewDialog.showModal();
  reviewDialog
    .querySelectorAll("[data-review-close]")
    .forEach((b) => (b.onclick = () => reviewDialog.close()));
  const input = reviewDialog.querySelector("#reason223");
  if (input)
    input.oninput = () =>
      (reviewDialog.querySelector("#reviewConfirm223").disabled =
        !input.value.trim());
  reviewDialog.querySelector("#reviewConfirm223").onclick = () => {
    if (!isMine(r) || r.status === "closed") return;
    const reason = input?.value.trim();
    if (mode === "reject" && !reason) return;
    if (mode === "reject") {
      x.status = "excluded";
      x.rejectReason = reason;
      if (x.source.includes("заказчик"))
        sendCustomerDemo(
          r,
          `Материал «${f.name}» не одобрен: ${reason}. При необходимости загрузите исправленный файл по ссылке на материалы.`,
        );
    } else {
      x.previousStatus = x.status;
      x.status = "deleted";
    }
    x.selected = false;
    specLog(
      r,
      `${mode === "reject" ? "Файл не одобрен" : "Файл перемещён в корзину"}: ${f.name}${reason ? " — " + reason : ""}`,
    );
    reviewDialog.close();
    matRender();
  };
}
let pkgRow = null,
  pkgIndex = 0,
  pkgMode = "manager";
function openPackage223(r) {
  if (!isMine(r)) return;
  pkgRow = r;
  pkgIndex = r.stageIndex || 0;
  pkgMode = "manager";
  drawPackage223();
  if (!pkgDialog.open) pkgDialog.showModal();
}
function drawPackage223() {
  const r = pkgRow;
  if (!isMine(r)) {
    pkgDialog.close();
    return;
  }
  const st = r.paymentStages?.[pkgIndex];
  const draft = matSnapshot223(r, st ? pkgIndex : null);
  const approved = stagePackage223(r, pkgIndex);
  const pending = st?.pendingMaterialPackage;
  const view = pkgMode === "executor",
    shown = view ? (pending || approved).files : draft;
  const editable =
    st &&
    stageEditable(r, st, pkgIndex) &&
    !["pending", "search"].includes(st.revisionState);
  const party = st ? st.assignee : r.executor;
  pkgDialog.innerHTML = `<div class="mat-head"><div><small>${view ? "ДЕМО · ВИД ИСПОЛНИТЕЛЯ" : "ПЕРЕДАЧА МАТЕРИАЛОВ"}</small><h2>${view ? "Материалы для работы" : "Комплект для исполнителя"} · ${esc(r.displayId || r.id)}</h2><p>${esc(r.title)}</p></div><button class="secondary" data-pkg-close>✕</button></div><div class="mat-scroll">${r.paymentStages ? `<label>Этап<select id="pkgStage223">${r.paymentStages.map((x, i) => `<option value="${i}" ${i === pkgIndex ? "selected" : ""}>${i + 1}. ${esc(x.name)}</option>`).join("")}</select></label>` : ""}<div class="mat-actions"></div><div class="mat-notice"><b>${view ? (pending ? (st.revisionState === "search" ? "Актуальное предложение · поиск исполнителя" : "Новая редакция · ожидает решения") : `Утверждённый комплект · v${approved.version || 1}`) : "Выбранные одобренные материалы"}</b><p>${view ? "Исполнитель: " + esc(party || "ещё не назначен") : "В комплект входят только выбранные документы данного этапа и документы всего заказа."}</p>${view ? `<p>ТЗ: ${esc(st?.result || r.desc)}</p><p>Вознаграждение: <b>${rub(st?.fee || r.payout || 0)}</b></p><p>Срок: ${esc(st ? fmtDue(st.execDue) : r.due)}</p>` : ""}</div>${shown.map((f) => `<div class="mat-file">${fileStack([f.id]).replace(">Открыть</button>", ">Посмотреть</button>")}${f.note ? `<p>Комментарий к работе: ${esc(f.note)}</p>` : ""}</div>`).join("") || '<p class="muted">В данном комплекте нет документов.</p>'}${view && pending && st.revisionState === "pending" && stageEditable(r, st, pkgIndex) ? `<div class="mat-actions"></div>` : ""}${!view ? `<div class="mat-notice">В действующем комплекте: ${approved.files.length} файлов. ${pending ? "Новая редакция уже ожидает согласования." : ""}</div>${editable ? '<label for="pkgReason223">Причина изменения *</label><textarea id="pkgReason223" rows="2" placeholder="Что изменилось и почему"></textarea><button class="primary" data-pkg-publish>Передать новую редакцию этапа</button>' : `<p class="muted">${r.kind === "app" ? "Комплект зафиксируется при оформлении заказа." : st ? "Изменение доступно для будущих этапов и этапов до начала работы, без незавершённого согласования." : "Для обычного заказа комплект фиксируется при оформлении; изменение действующего ТЗ требует отдельного сценария."}</p>`}` : ""}</div><div class="mat-footer"><small>${view ? "Цена заказчика, маржа и внутренние заметки скрыты." : "Файлы из общего хранилища не отправляются автоматически."}</small><button class="secondary" data-pkg-close>Закрыть</button></div>`;
}
pkgDialog.addEventListener("change", (e) => {
  if (e.target.id === "pkgStage223") {
    pkgIndex = Number(e.target.value);
    drawPackage223();
  }
});
pkgDialog.addEventListener("click", (e) => {
  const b = e.target.closest("button"),
    r = pkgRow;
  if (!b || !isMine(r)) return;
  if (b.hasAttribute("data-pkg-close")) pkgDialog.close();
  if (b.hasAttribute("data-pkg-view")) {
    pkgMode = pkgMode === "manager" ? "executor" : "manager";
    drawPackage223();
  }
  if (b.hasAttribute("data-pkg-publish")) {
    const i = pkgIndex,
      x = r.paymentStages?.[i],
      reason = $("pkgReason223")?.value.trim();
    if (
      !x ||
      !stageEditable(r, x, i) ||
      ["pending", "search"].includes(x.revisionState) ||
      !reason
    ) {
      toast("Укажите причину и проверьте состояние этапа");
      return;
    }
    const old = stagePackage223(r, i),
      files = matSnapshot223(r, i);
    if (JSON.stringify(old.files) === JSON.stringify(files)) {
      toast("Комплект не изменился");
      return;
    }
    initAssignments(r);
    (x.materialHistory || (x.materialHistory = [])).push(old);
    (x.specHistory || (x.specHistory = [])).push({
      version: x.specVersion,
      before: x.result,
      after: x.result,
      reason: "Изменение комплекта: " + reason,
      time: new Date().toLocaleString("ru-RU"),
    });
    x.specVersion++;
    const next = {
      version: x.specVersion,
      files,
      time: new Date().toLocaleString("ru-RU"),
      reason,
    };
    matState(r).packages.push(next);
    if (x.assignee) {
      x.pendingMaterialPackage = next;
      x.revisionState = "pending";
      specNotify(r, x, i);
      specLog(
        r,
        `Этап ${i + 1}: новая редакция материалов v${x.specVersion} ожидает согласования (демо)`,
      );
    } else {
      x.materialPackage = next;
      x.revisionState = "search";
      specLog(r, `Этап ${i + 1}: комплект предложения обновлён (демо)`);
    }
    if (i === (r.stageIndex || 0) && x.paid)
      r.status = x.assignee ? "agree" : "assign";
    drawPackage223();
    toast("Редакция сохранена. Уведомление или поиск имитируются в демо.");
  }
});
materialDialog.addEventListener("click", (e) => {
  const b = e.target.closest("button"),
    r = matRow;
  if (!b || !isMine(r) || matView !== "manager") return;
  const id = b.dataset.matReject || b.dataset.matTrash || b.dataset.matRestore,
    x = matState(r).items.find((x) => x.id === id);
  if (b.hasAttribute("data-mat-package")) {
    openPackage223(r);
    return;
  }
  if (!x || r.status === "closed") return;
  if (b.dataset.matReject) renderReview223(r, x, "reject");
  else if (b.dataset.matTrash) renderReview223(r, x, "trash");
  else if (b.dataset.matRestore && x.status === "deleted") {
    x.status = x.previousStatus || "new";
    x.selected = false;
    specLog(r, "Восстановлен файл: " + fileRegistry.get(x.id).name);
    matRender();
  }
});
document.addEventListener("click", (e) => {
  if (pkgDialog.open && e.target.closest("#package223 [data-spec-event]"))
    drawPackage223();
});
pkgDialog.addEventListener("close", () => {
  if (materialDialog.open) matRender();
  else render();
});
// Add a real sample document for the ongoing staged order (isolated from intake examples).
function seedStageMaterials223() {
  const r = rows.find((x) => x.id === "О-098");
  if (!r) return;
  const ids = registerFiles([
    new File(
      ["Демо: исходные требования консультационного проекта."],
      "ТЗ проекта.txt",
      { type: "text/plain" },
    ),
    new File(
      ["Демо: уточнения для итоговой проверки."],
      "Уточнения этапа 3.txt",
      { type: "text/plain" },
    ),
  ]);
  matAdd(r, ids, "Ссылка · заказчик");
  const items = matState(r).items;
  items[0].status = "accepted";
  items[0].selected = true;
  items[1].stage = "2";
  r.approvedMaterialPackage = {
    version: 1,
    time: new Date().toLocaleString("ru-RU"),
    files: matSnapshot223(r),
  };
  matState(r).packages.push(r.approvedMaterialPackage);
}

// V2.24 — stage-scoped submissions, reviewed versions and explicit delivery manifest.
const resultDialog = document.createElement("dialog");
resultDialog.className = "materials-dialog";
resultDialog.id = "results224";
document.body.append(resultDialog);
let resRow = null,
  resIndex = 0,
  resMode = "manager";
const resultTarget = (r, i) => (r.paymentStages ? r.paymentStages[i] : r);
const resultVersions = (r, i) => {
  const t = resultTarget(r, i);
  return t.resultVersions224 || (t.resultVersions224 = []);
};
const resultLatest = (r, i) => resultVersions(r, i).at(-1);
const resultStage = (r) => r.stageIndex || 0;
const resultLabel = (r, i) =>
  r.paymentStages
    ? "Этап " + (i + 1) + " · " + r.paymentStages[i].name
    : "Весь заказ";
const resultAuthor = (r, i) =>
  r.paymentStages?.[i]?.assignee || r.executor || "Исполнитель";
function resultMessage(r, role, text, ids = [], me = true) {
  chatMessages(r, role).push({
    text,
    fileIds: [...ids],
    me,
    time: nowFileTime(),
    manager: me ? managerName(managerId) : undefined,
    result224: true,
  });
  if (!me) {
    const u =
      unreadByRole[r.id] || (unreadByRole[r.id] = { customer: 0, executor: 0 });
    u[role] = (u[role] || 0) + 1;
    r.unread = unreadRole(r, "customer") + unreadRole(r, "executor");
  }
  delete scrollByChat[chatKey(r, role)];
}
function resultLog(r, text) {
  teamAudit(r, text);
}
function resultMake(r, i, ids, note) {
  const v = {
    number: resultVersions(r, i).length + 1,
    author: resultAuthor(r, i),
    time: new Date().toLocaleString("ru-RU"),
    note,
    files: ids.map((id) => ({ id, state: "new", note: "", chosen: false })),
    state: "review",
    feedback: "",
    customerFeedback: "",
    issued: false,
  };
  resultVersions(r, i).push(v);
  return v;
}
function resultSeed(r, i, ready = false, issued = false) {
  const ids = registerFiles([
    new File(
      [
        "Демонстрационный результат: " +
          r.title +
          "\nВыводы и рекомендации для проверки.",
      ],
      "Отчёт.txt",
      { type: "text/plain" },
    ),
    new File(["metric,value\ncoverage,100\n"], "Таблица.csv", {
      type: "text/csv",
    }),
  ]);
  const v = resultMake(r, i, ids, "Демонстрационная сдача");
  if (ready || issued) {
    v.state = "approved";
    v.files.forEach((f) => {
      f.state = "approved";
      f.chosen = true;
    });
  }
  if (issued) {
    v.issued = true;
    v.delivery = {
      ids: [...ids],
      note: "Демонстрационная выдача",
      time: v.time,
    };
  }
  return v;
}

// ZIP (STORE, UTF-8 filenames, CRC32; local bytes only, no CDN dependency).
const crcTable224 = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n >>> 0;
});
function crc224(a) {
  let c = 0xffffffff;
  for (const x of a) c = crcTable224[(c ^ x) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
async function zip224(ids, name) {
  const fs = [...new Set(ids)]
    .map((id) => fileRegistry.get(id))
    .filter(Boolean);
  if (!fs.length) {
    toast("Выберите файлы для скачивания");
    return;
  }
  if (fs.reduce((s, f) => s + f.size, 0) > 200 * 1024 * 1024) {
    toast("ZIP ограничен 200 МБ; скачайте файлы отдельно");
    return;
  }
  const enc = new TextEncoder(),
    locals = [],
    centrals = [],
    used = new Set();
  let offset = 0,
    centralSize = 0;
  for (const f of fs) {
    let n = safeName228(f.name),
      base = n,
      k = 2;
    while (used.has(n)) {
      const dot = base.lastIndexOf(".");
      n =
        dot > 0
          ? base.slice(0, dot) + " (" + k++ + ")" + base.slice(dot)
          : base + " (" + k++ + ")";
    }
    used.add(n);
    const nb = enc.encode(n),
      crc = await crcFile228(f.blob),
      local = new Uint8Array(30 + nb.length),
      l = new DataView(local.buffer);
    l.setUint32(0, 0x04034b50, true);
    l.setUint16(4, 20, true);
    l.setUint16(6, 0x800, true);
    l.setUint16(12, 33, true);
    l.setUint32(14, crc, true);
    l.setUint32(18, f.size, true);
    l.setUint32(22, f.size, true);
    l.setUint16(26, nb.length, true);
    local.set(nb, 30);
    locals.push(local, f.blob);
    const cd = new Uint8Array(46 + nb.length),
      d = new DataView(cd.buffer);
    d.setUint32(0, 0x02014b50, true);
    d.setUint16(4, 20, true);
    d.setUint16(6, 20, true);
    d.setUint16(8, 0x800, true);
    d.setUint16(14, 33, true);
    d.setUint32(16, crc, true);
    d.setUint32(20, f.size, true);
    d.setUint32(24, f.size, true);
    d.setUint16(28, nb.length, true);
    d.setUint32(42, offset, true);
    cd.set(nb, 46);
    centrals.push(cd);
    centralSize += cd.length;
    offset += local.length + f.size;
  }
  const end = new Uint8Array(22),
    e = new DataView(end.buffer);
  e.setUint32(0, 0x06054b50, true);
  e.setUint16(8, fs.length, true);
  e.setUint16(10, fs.length, true);
  e.setUint32(12, centralSize, true);
  e.setUint32(16, offset, true);
  const url = URL.createObjectURL(
      new Blob([...locals, ...centrals, end], { type: "application/zip" }),
    ),
    a = document.createElement("a");
  a.href = url;
  a.download = safeName228(name) + ".zip";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  toast("ZIP подготовлен · " + fs.length + " файлов");
}
function openResults224(r, mode = "manager") {
  if (!isMine(r) || r.kind !== "order") return;
  resRow = r;
  resIndex = resultStage(r);
  resMode = mode;
  drawResults224();
  if (!resultDialog.open) resultDialog.showModal();
}
function resFiles224(v, editable, pickable = false) {
  return v.files
    .map(
      (x, i) =>
        `<article class="mat-file"><div class="mat-file-top"><div class="mat-name"><b>${esc(fileRegistry.get(x.id)?.name || "Файл")}</b><small>${fileSize(fileRegistry.get(x.id)?.size || 0)}</small></div><span class="mat-state ${x.state === "approved" ? "accepted" : x.state === "fix" ? "excluded" : "new"}">${{ new: "На проверке", approved: "Одобрен", fix: "На доработку", omit: "Не выдавать" }[x.state]}</span></div><div class="mat-actions"><button class="secondary" data-preview-file="${esc(x.id)}">Посмотреть</button><a class="secondary" href="${esc(fileRegistry.get(x.id).url)}" download="${esc(fileRegistry.get(x.id).name)}">Скачать</a></div>${
          editable
            ? `<label>Решение по файлу<select data-res-state="${i}">${[
                ["new", "На проверке"],
                ["approved", "Одобрен"],
                ["fix", "На доработку"],
                ["omit", "Не выдавать"],
              ]
                .map(
                  ([k, n]) =>
                    `<option value="${k}" ${x.state === k ? "selected" : ""}>${n}</option>`,
                )
                .join(
                  "",
                )}</select></label><label>Комментарий исполнителю<textarea rows="2" data-res-note="${i}" placeholder="Что исправить или учесть">${esc(x.note)}</textarea></label>`
            : x.note
              ? `<p>Комментарий: ${esc(x.note)}</p>`
              : ""
        }${v.state === "approved" && !v.issued && x.state === "approved" ? `<label class="res-check"><input type="checkbox" data-res-pick="${i}" ${x.chosen ? "checked" : ""} ${pickable ? "" : "disabled"}> Включить в выдачу</label>` : ""}</article>`,
    )
    .join("");
}
function deliveryExtras225(r, i, v) {
  const resultIds = new Set(v.files.map((x) => x.id));
  const allowed = syncMat(r).items.filter(
    (x) =>
      x.status === "accepted" &&
      (!r.paymentStages || x.stage === "all" || x.stage === String(i)) &&
      fileRegistry.has(x.id) &&
      !resultIds.has(x.id),
  );
  const valid = new Set(allowed.map((x) => x.id));
  return {
    allowed,
    extras: (v.extras225 || []).filter(
      (x) =>
        fileRegistry.has(x.id) &&
        !resultIds.has(x.id) &&
        (x.source === "manager" || valid.has(x.id)),
    ),
  };
}
function deliveryIds225(r, i, v) {
  return [
    ...new Set([
      ...v.files
        .filter((x) => x.chosen && x.state === "approved")
        .map((x) => x.id),
      ...deliveryExtras225(r, i, v).extras.map((x) => x.id),
    ]),
  ];
}
function deliveryExtraHTML225(r, i, v) {
  const { allowed, extras } = deliveryExtras225(r, i, v);
  return `<details class="mat-extra" ${extras.length ? "open" : ""}><summary>Дополнительные файлы от менеджера · ${extras.length}</summary><p>Добавьте только документы, которые должен получить заказчик. Внутренние заметки и комментарии исполнителю не передаются.</p><label>Загрузить с устройства<input id="deliveryUpload225" type="file" multiple></label><details class="mat-extra"><summary>Выбрать из хранилища заявки · ${allowed.length}</summary>${allowed.length ? allowed.map((x) => `<div class="mat-file"><label class="res-check"><input type="checkbox" data-delivery-existing="${esc(x.id)}" ${extras.some((a) => a.id === x.id) ? "checked" : ""}> ${esc(fileRegistry.get(x.id).name)}</label>${fileStack([x.id])}</div>`).join("") : '<p class="muted">Нет одобренных материалов для этого этапа.</p>'}</details>${extras.length ? extras.map((x) => `<div class="mat-file"><small>${x.source === "manager" ? "Добавлено менеджером" : "Из материалов заявки"}</small>${fileStack([x.id])}<button type="button" class="secondary mat-danger" data-delivery-remove="${esc(x.id)}">Убрать из выдачи</button></div>`).join("") : '<p class="muted">Дополнительных файлов нет.</p>'}</details><div class="mat-notice"><b>К выдаче: ${deliveryIds225(r, i, v).length} файлов</b><p>Результаты исполнителя: <span id="deliveryBaseCount225">${v.files.filter((x) => x.chosen && x.state === "approved").length}</span> · Дополнения: ${extras.length}</p></div>`;
}
function drawResults224() {
  const r = resRow;
  if (!isMine(r)) {
    resultDialog.close();
    return;
  }
  const i = resIndex,
    t = resultTarget(r, i),
    vs = resultVersions(r, i),
    v = vs.at(-1),
    current = i === resultStage(r),
    edit = current && r.status === "review" && v?.state === "review",
    issue =
      current && r.status === "ready" && v?.state === "approved" && !v.issued,
    submit =
      current &&
      ["work", "revision"].includes(r.status) &&
      r.executor &&
      (!r.paymentStages ||
        (t.paid &&
          t.revisionState !== "pending" &&
          t.revisionState !== "search")),
    view = resMode === "executor";
  const prev = vs.at(-1);
  resultDialog.innerHTML = `<div class="mat-head"><div><small>${view ? "ДЕМО · СДАЧА ИСПОЛНИТЕЛЕМ" : "РЕЗУЛЬТАТЫ РАБОТЫ"}</small><h2>Результаты · ${esc(r.displayId || r.id)}</h2><p>${esc(r.title)}</p></div><button class="secondary" data-res-close>✕</button></div><div class="mat-scroll">${r.paymentStages ? `<label>Этап<select id="resStage224">${r.paymentStages.map((s, j) => `<option value="${j}" ${j === i ? "selected" : ""}>${j + 1}. ${esc(s.name)}</option>`).join("")}</select></label>` : ""}<div class="mat-notice"><b>${esc(resultLabel(r, i))}</b><p>Исполнитель: ${esc(resultAuthor(r, i))} · ${vs.length} версий</p><p>${esc(t.result || r.desc)}</p></div>${submit ? `` : ""}${
    view && submit
      ? `<section class="mat-file"><h3>Сдать версию ${vs.length + 1}</h3>${prev?.feedback ? `<div class="mat-notice"><b>Замечания менеджера</b><p style="white-space:pre-wrap">${esc(prev.feedback)}</p></div>` : ""}${prev?.customerFeedback ? `<p>Замечания заказчика: ${esc(prev.customerFeedback)}</p>` : ""}<label>Файлы результата<input id="resUpload224" type="file" multiple></label>${
          prev?.files.some((x) => x.state === "approved")
            ? `<details class="mat-extra"><summary>Перенести неизменённые одобренные файлы</summary>${prev.files
                .filter((x) => x.state === "approved")
                .map(
                  (x) =>
                    `<label class="res-check"><input type="checkbox" data-res-reuse="${esc(x.id)}"> ${esc(fileRegistry.get(x.id).name)}</label>`,
                )
                .join("")}</details>`
            : ""
        }<label>Комментарий к новой версии<textarea id="resUploadNote224" rows="3" placeholder="Что сделано или исправлено"></textarea></label><button class="primary" data-res-submit>Отправить на проверку</button></section>`
      : ""
  }${!view && v ? `<div class="mat-link"><div><b>Версия ${v.number} · ${esc({ review: "На проверке", approved: "Одобрена", revision: "На доработке" }[v.state])}${v.issued ? " · выдана" : ""}</b><small>${esc(v.author)} · ${esc(v.time)}</small></div><button class="secondary" data-res-zip="version">↓ ZIP версии</button></div>${v.note ? `<p>Комментарий исполнителя: ${esc(v.note)}</p>` : ""}${resFiles224(v, edit, issue)}${edit ? `<label>Общие замечания к работе<textarea id="resFeedback224" rows="3" placeholder="Что нужно доработать">${esc(v.feedback)}</textarea></label><div class="mat-actions"><button class="primary" data-res-approve>Одобрить версию</button><button class="secondary mat-danger" data-res-revise>Вернуть на доработку</button></div><small>Для одобрения все файлы должны быть рассмотрены, хотя бы один одобрен; замечания к файлам и общий комментарий передаются исполнителю.</small>` : ""}${issue ? `<section class="mat-file"><h3>Комплект для заказчика</h3><p>Отметьте одобренные файлы, которые должны быть выданы.</p>${deliveryExtraHTML225(r, i, v)}<label>Комментарий заказчику<textarea id="resDelivery224" rows="3" placeholder="Например, пояснение к результату">${esc(v.deliveryDraft || "")}</textarea></label><div class="mat-actions"><button class="secondary" data-res-zip="selected">↓ ZIP выбранных</button><button class="primary" data-res-deliver>Отправить результат заказчику</button></div><small>Выдача только оплаченного этапа. Замечания менеджера не отправляются заказчику.</small></section>` : ""}${v.delivery ? `<div class="mat-notice"><b>${v.delivery.completed ? "Комплект выдан" : "Доставка не завершена"} · ${esc(v.delivery.time)}</b><p>${esc(v.delivery.note)}</p>${fileStack(v.delivery.ids)}<button class="secondary" data-res-zip="delivery">↓ ZIP выданных файлов</button></div>` : ""}${v.feedback && v.state === "revision" ? `<div class="mat-notice"><b>Отправленные замечания</b><p style="white-space:pre-wrap">${esc(v.feedback)}</p></div>` : ""}` : !v && !view ? '<p class="muted">Результаты ещё не поступили.</p>' : ""}${
    !view && vs.length > 1
      ? `<details class="mat-extra"><summary>Предыдущие версии · ${vs.length - 1}</summary>${vs
          .slice(0, -1)
          .reverse()
          .map(
            (x) =>
              `<details class="mat-extra"><summary>v${x.number} · ${esc(x.author)} · ${esc(x.time)}</summary>${resFiles224(x, false)}${x.feedback ? `<p style="white-space:pre-wrap">${esc(x.feedback)}</p>` : ""}<button class="secondary" data-res-oldzip="${x.number}">↓ ZIP версии ${x.number}</button>${x.delivery ? `<p>Ранее выдано: ${x.delivery.ids.map((id) => esc(fileRegistry.get(id)?.name)).join(", ")}</p>` : ""}</details>`,
          )
          .join("")}</details>`
      : ""
  }</div><div class="mat-footer"><small>Все версии сохранены в рамках заявки</small><button class="secondary" data-res-close>Закрыть</button></div>`;
}
resultDialog.addEventListener("input", (e) => {
  if (!isMine(resRow)) return;
  const v = resultLatest(resRow, resIndex);
  if (!v) return;
  const x = e.target;
  if (x.dataset.resNote !== undefined)
    v.files[+x.dataset.resNote].note = x.value;
  if (x.id === "resFeedback224") v.feedback = x.value;
  if (x.id === "resDelivery224") v.deliveryDraft = x.value;
});
resultDialog.addEventListener("change", (e) => {
  if (!isMine(resRow)) return;
  const x = e.target,
    v = resultLatest(resRow, resIndex);
  if (x.id === "resStage224") {
    resIndex = +x.value;
    resMode = "manager";
    drawResults224();
    return;
  }
  if (!v) return;
  if (x.dataset.resState !== undefined && v.state === "review") {
    const f = v.files[+x.dataset.resState];
    f.state = x.value;
    f.chosen = x.value === "approved";
    const badge = x.closest(".mat-file")?.querySelector(".mat-state");
    if (badge) {
      badge.textContent = {
        new: "На проверке",
        approved: "Одобрен",
        fix: "На доработку",
        omit: "Не выдавать",
      }[f.state];
      badge.className =
        "mat-state " +
        (f.state === "approved"
          ? "accepted"
          : f.state === "fix"
            ? "excluded"
            : "new");
    }
  }
  if (x.dataset.resPick !== undefined) {
    v.files[+x.dataset.resPick].chosen = x.checked;
    const c = $("deliveryBaseCount225");
    if (c) {
      c.textContent = v.files.filter(
        (x) => x.chosen && x.state === "approved",
      ).length;
      c.closest(".mat-notice").querySelector("b").textContent =
        "К выдаче: " + deliveryIds225(resRow, resIndex, v).length + " файлов";
    }
  }
  if (
    resIndex === resultStage(resRow) &&
    resRow.status === "ready" &&
    v.state === "approved" &&
    !v.issued
  ) {
    if (x.id === "deliveryUpload225") {
      const fs = [...x.files];
      if (fs.some((f) => f.size > 50 * 1024 * 1024)) {
        toast("Максимальный размер файла 50 МБ");
        x.value = "";
        return;
      }
      const ids = registerFiles(fs);
      v.extras225 = [
        ...(v.extras225 || []),
        ...ids.map((id) => ({ id, source: "manager" })),
      ];
      drawResults224();
    }
    if (x.dataset.deliveryExisting !== undefined) {
      const id = x.dataset.deliveryExisting;
      if (
        !deliveryExtras225(resRow, resIndex, v).allowed.some((a) => a.id === id)
      )
        return;
      v.extras225 = (v.extras225 || []).filter((a) => a.id !== id);
      if (x.checked) v.extras225.push({ id, source: "storage" });
      drawResults224();
    }
  }
});
resultDialog.addEventListener("click", async (e) => {
  const b = e.target.closest("button"),
    r = resRow;
  if (!b || !isMine(r)) return;
  const i = resIndex,
    t = resultTarget(r, i),
    v = resultLatest(r, i),
    cur = i === resultStage(r);
  if (b.hasAttribute("data-res-close")) {
    resultDialog.close();
    return;
  }
  if (b.hasAttribute("data-res-view")) {
    resMode = resMode === "manager" ? "executor" : "manager";
    drawResults224();
    return;
  }
  if (
    b.dataset.deliveryRemove !== undefined &&
    cur &&
    r.status === "ready" &&
    v?.state === "approved" &&
    !v.issued
  ) {
    v.extras225 = (v.extras225 || []).filter(
      (x) => x.id !== b.dataset.deliveryRemove,
    );
    drawResults224();
    return;
  }
  if (b.dataset.resZip) {
    let ids =
      b.dataset.resZip === "delivery"
        ? v.delivery.ids
        : b.dataset.resZip === "selected"
          ? deliveryIds225(r, i, v)
          : v.files.map((x) => x.id);
    await zip224(ids, r.id + "-этап-" + (i + 1) + "-v" + v.number);
    return;
  }
  if (b.dataset.resOldzip) {
    await zip224(
      resultVersions(r, i)
        .find((x) => x.number === +b.dataset.resOldzip)
        .files.map((x) => x.id),
      r.id + "-v" + b.dataset.resOldzip,
    );
    return;
  }
  if (!cur) return;
  if (
    b.hasAttribute("data-res-submit") &&
    ["work", "revision"].includes(r.status) &&
    r.executor &&
    (!r.paymentStages ||
      (t.paid && !["pending", "search"].includes(t.revisionState)))
  ) {
    const fs = [...$("resUpload224").files],
      reuse = [...resultDialog.querySelectorAll("[data-res-reuse]:checked")]
        .map((x) => x.dataset.resReuse)
        .filter((id) =>
          v?.files.some((x) => x.id === id && x.state === "approved"),
        );
    if (!fs.length && !reuse.length) {
      toast("Добавьте файлы результата");
      return;
    }
    if (fs.some((f) => f.size > 50 * 1024 * 1024)) {
      toast("Максимальный размер файла 50 МБ");
      return;
    }
    const ids = [...reuse, ...registerFiles(fs)],
      nv = resultMake(r, i, ids, $("resUploadNote224").value.trim());
    r.status = "review";
    if (r.paymentStages)
      (t.results || (t.results = [])).push(
        ...ids.map((id) => fileRegistry.get(id).name),
      );
    resultMessage(
      r,
      "executor",
      `Сдана версия ${nv.number} · ${resultLabel(r, i)}${nv.note ? "\n" + nv.note : ""}`,
      ids,
      false,
    );
    resultLog(r, "Получена версия " + nv.number + " · " + resultLabel(r, i));
    resMode = "manager";
    drawResults224();
    return;
  }
  if (!v) return;
  if (
    b.hasAttribute("data-res-approve") &&
    r.status === "review" &&
    v.state === "review"
  ) {
    if (
      !v.files.some((x) => x.state === "approved") ||
      v.files.some((x) => ["new", "fix"].includes(x.state))
    ) {
      toast(
        "Проверьте все файлы. Нужен хотя бы один одобренный файл без незакрытых замечаний.",
      );
      return;
    }
    v.state = "approved";
    r.status = "ready";
    resultLog(r, "Одобрена версия " + v.number + " · " + resultLabel(r, i));
    resultMessage(
      r,
      "executor",
      "Версия " + v.number + " одобрена менеджером.",
    );
    drawResults224();
    return;
  }
  if (
    b.hasAttribute("data-res-revise") &&
    r.status === "review" &&
    v.state === "review"
  ) {
    if (v.files.some((x) => x.state === "fix" && !x.note.trim())) {
      toast("Укажите замечания к каждому файлу на доработку");
      return;
    }
    const notes = [
      v.feedback,
      ...v.files
        .filter((x) => x.note.trim())
        .map((x) => fileRegistry.get(x.id).name + ": " + x.note),
    ]
      .filter((x) => x.trim())
      .join("\n");
    if (!notes) {
      toast("Укажите причину доработки");
      return;
    }
    v.feedback = notes;
    v.state = "revision";
    r.status = "revision";
    r.revisionNote = notes;
    resultMessage(
      r,
      "executor",
      "Доработка версии " + v.number + " · " + resultLabel(r, i) + "\n" + notes,
    );
    resultLog(r, "Версия " + v.number + " возвращена на доработку");
    drawResults224();
    return;
  }
  if (
    b.hasAttribute("data-res-deliver") &&
    r.status === "ready" &&
    v.state === "approved" &&
    !v.issued &&
    (!r.paymentStages || t.paid)
  ) {
    const base = v.files
      .filter((x) => x.state === "approved" && x.chosen)
      .map((x) => x.id);
    if (!base.length) {
      toast("Выберите хотя бы один одобренный файл результата");
      return;
    }
    const ids = deliveryIds225(r, i, v);
    if (
      !confirm(
        "Передать заказчику " + ids.length + " файлов версии " + v.number + "?",
      )
    )
      return;
    v.issued = true;
    v.delivery = {
      ids: [...ids],
      resultIds: [...base],
      extraFiles: deliveryExtras225(r, i, v).extras.map((x) => ({ ...x })),
      note: v.deliveryDraft || "",
      time: new Date().toLocaleString("ru-RU"),
    };
    if (r.paymentStages) t.issued = true;
    r.status = "delivered";
    resultMessage(
      r,
      "customer",
      "Готовый результат · " + resultLabel(r, i) + "\n" + v.delivery.note,
      ids,
      true,
    );
    resultLog(
      r,
      "Выдан комплект версии " + v.number + " · " + ids.length + " файлов",
    );
    drawResults224();
    toast("Результат выдан (демо)");
  }
});
resultDialog.addEventListener("close", () => {
  chatActionPending = false;
  render();
});
const show224 = showModal;
showModal = function (edit = false) {
  const r = get();
  if (isMine(r) && ["review", "ready"].includes(r.status)) {
    openResults224(r);
    return;
  }
  return show224(edit);
};
// Existing chat/card entry points now route to the same results workspace.
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const r = get();
    if (
      b.hasAttribute("data-res-open") ||
      ["simulateResult", "chatDemoResult"].includes(b.id)
    ) {
      if (!isMine(r)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      openResults224(
        r,
        ["simulateResult", "chatDemoResult"].includes(b.id)
          ? "executor"
          : "manager",
      );
      return;
    }
    if (
      b.dataset.stageEvent === "revision" ||
      b.dataset.ordinaryDelivery === "revision"
    ) {
      const rr = rows.find(
        (x) => x.id === (b.dataset.stageOrder || b.dataset.deliveryOrder),
      );
      if (!isMine(rr) || rr.status !== "delivered") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const note = prompt("Замечания заказчика к выданной версии (демо)");
      if (!note?.trim()) return;
      rr.customerFeedbackPending = {
        text: note.trim(),
        stage: resultStage(rr),
        version: resultLatest(rr, resultStage(rr))?.number || null,
        time: new Date().toLocaleString("ru-RU"),
      };
      resultMessage(
        rr,
        "customer",
        "Замечания к результату: " + note.trim(),
        [],
        false,
      );
      resultLog(
        rr,
        "Получены замечания заказчика. Ожидается решение менеджера.",
      );
      render();
      return;
    }
    if (b.hasAttribute("data-mat-download-all") && isMine(matRow)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      zip224(
        matSelected(matRow).map((x) => x.id),
        matRow.id + "-материалы",
      );
      return;
    }
    if (b.hasAttribute("data-pkg-zip") && isMine(pkgRow)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      const st = pkgRow.paymentStages?.[pkgIndex],
        p =
          pkgMode === "executor"
            ? (st?.pendingMaterialPackage || stagePackage223(pkgRow, pkgIndex))
                .files
            : matSnapshot223(pkgRow, st ? pkgIndex : null);
      zip224(
        p.map((x) => x.id),
        pkgRow.id + "-комплект",
      );
    }
  },
  true,
);
function resEntry224(r) {
  return `<button class="secondary mat-entry" data-res-open>▤ Результаты работы <small>${(r.paymentStages || [r]).reduce((n, t) => n + (t.resultVersions224?.length || 0), 0)} версий</small></button>`;
}
const rd224 = renderDetail;
renderDetail = function () {
  rd224();
  const r = get();
  if (isMine(r) && r.kind === "order" && tab !== "chat")
    $("detail")
      .querySelector(".facts")
      ?.insertAdjacentHTML("afterend", resEntry224(r));
};
const rc224 = renderChat;
renderChat = function (r) {
  rc224(r);
  if (isMine(r) && r.kind === "order")
    $("chatTools")
      ?.querySelector(".chat-tool-inner")
      ?.insertAdjacentHTML("afterbegin", resEntry224(r));
};
const mr224 = matRender;
matRender = function () {
  mr224();
  if (matView === "manager" && isMine(matRow)) {
    const b = materialDialog.querySelector("[data-mat-download-all]");
    if (b) b.textContent = "↓ Скачать выбранные ZIP";
  }
};
const dp224 = drawPackage223;
drawPackage223 = function () {
  dp224();
  if (isMine(pkgRow))
    pkgDialog
      .querySelector(".mat-scroll")
      ?.insertAdjacentHTML(
        "beforeend",
        '<button class="secondary" data-pkg-zip>↓ Скачать комплект ZIP</button>',
      );
};

// V2.26: quieter presentation; business states remain independent of work cues.
function materialPending226(r) {
  return (r?.materialSpace?.items || []).filter((f) => f.status === "new")
    .length;
}
function actor226(r) {
  if (r.customerFeedbackPending) return ["manager", "Разобрать замечания"];
  if (
    ["new", "quote", "verify", "review", "ready", "payout", "refund"].includes(
      r.status,
    )
  )
    return ["manager", "Действие менеджера"];
  if (r.status === "wait") return ["wait", "Ожидаем оплату"];
  if (r.status === "assign") return ["system", "Автопоиск"];
  if (r.status === "delivered") return ["wait", "Ожидаем заказчика"];
  if (r.status === "closed") return ["done", "Завершён"];
  return [
    "wait",
    r.status === "found" || r.status === "agree"
      ? "Ожидаем согласование"
      : "Ожидаем исполнителя",
  ];
}
function attention226(r) {
  let a = [];
  const d = deadlineState(r),
    m = materialPending226(r);
  if (r.customerFeedbackPending) a.push(["action", "Замечания заказчика"]);
  if (d) a.push([d.late ? "danger" : "warning", d.text]);
  if (m && isMine(r) && r.status !== "closed")
    a.push(["action", `Материалы на проверке: ${m}`]);
  const p = pendingPayouts(r).length;
  if (p && r.status !== "payout") a.push(["action", `Выплаты: ${p}`]);
  const revisions = (r.paymentStages || []).filter((x) =>
    ["pending", "search"].includes(x.revisionState),
  ).length;
  if (revisions) a.push(["warning", `ТЗ / поиск: ${revisions} этап.`]);
  return a;
}
function cueHTML226(r) {
  return attention226(r)
    .map(([k, t]) => `<div class="cue226 ${k}">${esc(t)}</div>`)
    .join("");
}
const controls226 = boardControls;
boardControls = function (n) {
  let el = controls226(n);
  return el.replace(
    /(<button[^>]*data-stress[^>]*>.*?<\/button>)/,
    '<details class="demo226"><summary>Тестирование</summary>$1</details>',
  );
};
boardCard = function (r) {
  const act = actor226(r),
    st = currentStage(r),
    action = info[r.status][1],
    managerAction =
      act[0] === "manager" && action && !r.customerFeedbackPending;
  const price = isContinuation(r) ? st?.price : r.amount;
  return `<article class="board-card quiet226 ${selected === r.id && mobileDetail ? "selected" : ""}" ${canAct(r) && managerAction && !["assign", "found", "agree"].includes(r.status) ? 'draggable="true"' : ""} data-drag-row="${esc(r.id)}"><button class="item" data-row="${esc(r.id)}"><div class="line"><small>${esc(r.displayId || r.id)} · ${esc(r.person)}${draftMark(r)}</small><span class="item-arrow">›</span></div><h3>${esc(r.title)}</h3><div class="line"><small>${esc(r.due)}</small>${price ? `<b style="font-size:12px">${rub(price)}</b>` : ""}</div><div class="state226"><span class="state-dot226 ${act[0]}"></span>${esc(info[r.status][0])}</div>${!r.owner ? '<small class="muted">Свободная заявка</small>' : ""}${r.paymentStages?.length ? `<div class="stage-mini226"><small>${isContinuation(r) ? "Продолжение · " : ""}Этап ${(r.stageIndex || 0) + 1}/${r.paymentStages.length} · принято ${r.paymentStages.filter((x) => x.accepted).length}</small><div class="stage-bars">${r.paymentStages.map((x, i) => `<i class="${x.accepted ? "complete" : i === (r.stageIndex || 0) ? "current" : ""}"></i>`).join("")}</div></div>` : ""}<div data-cue226>${cueHTML226(r)}</div>${r.status === "assign" ? `<small class="search-pool" data-pool="${esc(r.id)}">${r.eligibleCount || 0} предложений ожидают ответа</small>` : ""}</button>${
    isMine(r) && r.status !== "closed"
      ? `<div class="record-actions">${["customer", "executor"]
          .filter((role) => roleName(r, role))
          .map(
            (role) =>
              `<button class="quick-chat ${unreadRole(r, role) ? "unread" : ""}" data-quick-row="${esc(r.id)}" data-quick-role="${role}" aria-label="Чат: ${roleTitle(role)} ${esc(roleName(r, role))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">${icons.chats}</svg><span>${roleTitle(role)}</span>${countBadge(unreadRole(r, role))}</button>`,
          )
          .join("")}</div>`
      : ""
  }${r.customerFeedbackPending ? `<button class="board-next" data-feedback226="${esc(r.id)}">Разобрать замечания →</button>` : managerAction && canAct(r) ? `<button class="board-next" data-next-row="${esc(r.id)}">${esc(action)} →</button>` : ""}</article>`;
};
// Add only genuine manager tasks; passive agreement/search stays on the board.
const oldQueue226 = queueItems;
queueItems = function () {
  const old = oldQueue226();
  if (page !== "tasks") return old;
  const q = old.filter(
    (x) =>
      !(
        x.group === "Согласование и поиск" &&
        x.r.status === "agree" &&
        !x.r.paymentStages?.some((st) =>
          ["pending", "search"].includes(st.revisionState),
        )
      ),
  );
  for (const r of visible().filter((x) => isMine(x) && x.status !== "closed")) {
    if (["all", "materials"].includes(filter) && materialPending226(r))
      q.push({
        r,
        group: "Материалы на проверке",
        label: materialPending226(r) + " новых файлов",
        kind: "materials",
        role: "",
        idx: null,
        amount: null,
      });
    if (["all", "feedback"].includes(filter) && r.customerFeedbackPending)
      q.push({
        r,
        group: "Замечания заказчика",
        label: "Нужно решение менеджера",
        kind: "feedback",
        role: "",
        idx: null,
        amount: null,
      });
  }
  return q;
};
const feedbackDialog226 = document.createElement("dialog");
feedbackDialog226.className = "feedback226";
document.body.append(feedbackDialog226);
function openFeedback226(r) {
  if (!isMine(r) || !r.customerFeedbackPending || r.status !== "delivered")
    return;
  const f = r.customerFeedbackPending;
  feedbackDialog226.innerHTML = `<h2>Разобрать замечания</h2><p class="muted">${esc(r.displayId || r.id)} · ${r.paymentStages ? "Этап " + (f.stage + 1) : "Весь заказ"} · версия ${f.version ?? "—"}</p><div class="hint">${esc(f.text)}</div><p style="margin-top:12px">Сначала определите, относится ли запрос к согласованному ТЗ. Исполнитель не получит текст автоматически.</p><label for="feedback226-note">Комментарий исполнителю</label><textarea id="feedback226-note" rows="4" placeholder="Конкретные исправления в пределах ТЗ"></textarea><small>Проверьте, что здесь нет контактов клиента и внутренних данных.</small><div class="actions wrap226"><button class="secondary" data-close-feedback226>Закрыть</button><button class="secondary" data-clarify226>Требуется уточнение</button><button class="primary" data-send-feedback226 disabled>На доработку</button></div>`;
  const note = feedbackDialog226.querySelector("textarea"),
    send = feedbackDialog226.querySelector("[data-send-feedback226]");
  note.oninput = () => (send.disabled = !note.value.trim());
  feedbackDialog226.querySelector("[data-close-feedback226]").onclick = () =>
    feedbackDialog226.close();
  feedbackDialog226.querySelector("[data-clarify226]").onclick = () => {
    if (!isMine(r) || r.customerFeedbackPending !== f) return;
    f.needsClarification = true;
    resultLog(
      r,
      "Замечания ожидают уточнения условий; выданная версия сохранена",
    );
    feedbackDialog226.close();
    openTarget(r, "customer");
    toast("Уточните требования в чате. Решение пока не принято.");
  };
  send.onclick = () => {
    if (
      !isMine(r) ||
      r.status !== "delivered" ||
      r.customerFeedbackPending !== f ||
      resultStage(r) !== f.stage ||
      !note.value.trim()
    )
      return;
    const text = note.value.trim(),
      v = resultLatest(r, f.stage);
    if (v) v.customerFeedback = text;
    if (r.paymentStages) currentStage(r).issued = false;
    r.status = "revision";
    r.revisionNote = text;
    delete r.customerFeedbackPending;
    resultMessage(r, "executor", "Замечания к выданной работе: " + text);
    resultLog(r, "Менеджер передал замечания в рамках ТЗ на доработку");
    feedbackDialog226.close();
    render();
    toast("Доработка отправлена исполнителю (демо)");
  };
  feedbackDialog226.showModal();
}
function decorate226(r, chat) {
  if (!isMine(r)) return;
  const host = chat
    ? $("chatTools")?.querySelector(".chat-tool-inner")
    : $("detail");
  if (!host) return;
  const team =
    host.querySelector(".team-panel") ||
    (chat ? $("chatTools")?.querySelector(".team-panel") : null);
  if (team && !team.closest(".team226")) {
    const d = document.createElement("details");
    d.className = "team226";
    d.innerHTML = "<summary>Ответственный и передача</summary>";
    team.before(d);
    d.append(team);
  }
  if (r.customerFeedbackPending && !host.querySelector("[data-feedback226]")) {
    const h = document.createElement("div");
    h.className = "feedback-banner226";
    h.innerHTML = `<b>${r.customerFeedbackPending.needsClarification ? "Замечания: уточнение условий" : "Замечания заказчика"}</b><button class="secondary" data-feedback226="${esc(r.id)}">Разобрать замечания</button>`;
    host.prepend(h);
  }
  if (r.customerFeedbackPending) {
    for (const b of document.querySelectorAll(
      '[data-stage-event="accept"],[data-ordinary-delivery="accept"]',
    ))
      b.disabled = true;
  }
  if (!chat) {
    const next = host.querySelector(".next");
    if (next) {
      const old = next.querySelector("small");
      if (old) old.textContent = actor226(r)[1].toUpperCase();
      if (actor226(r)[0] !== "manager") next.classList.add("waiting226");
    }
    const sections = host.querySelector(".stage-summary");
    if (
      sections &&
      !sections.parentElement.classList.contains("stage-details226")
    ) {
      const d = document.createElement("details");
      d.className = "stage-details226";
      d.innerHTML = `<summary>Этапы и платежи · ${esc(stageLabel(r))}</summary>`;
      sections.before(d);
      d.append(sections);
    }
  }
}
const rd226 = renderDetail;
renderDetail = function () {
  rd226();
  if (tab !== "chat") decorate226(get(), false);
};
const rc226 = renderChat;
renderChat = function (r) {
  rc226(r);
  if (tab === "chat" && isMine(r)) {
    decorate226(r, true);
    const demo = document.querySelector(".demo-incoming");
    if (demo && !demo.closest(".demo226")) {
      const d = document.createElement("details");
      d.className = "demo226";
      d.innerHTML = "<summary>Демо: входящее сообщение</summary>";
      demo.before(d);
      d.append(demo);
    }
  }
};
const rdDeadline226 = refreshDeadlines;
refreshDeadlines = function () {
  rdDeadline226();
  for (const el of document.querySelectorAll(".quiet226 [data-row]")) {
    const r = rows.find((x) => x.id === el.dataset.row);
    if (!r) continue;
    el.querySelector(".deadline-alert")?.remove();
    const host = el.querySelector("[data-cue226]");
    const html = cueHTML226(r);
    if (host && host.innerHTML !== html) host.innerHTML = html;
  }
};
const rm226 = refreshMetrics;
refreshMetrics = function () {
  rm226();
  const n = document.querySelector('[data-nav="tasks"] .n');
  if (n)
    n.textContent = rows.filter(
      (r) => scopeRow(r) && r.status !== "closed" && (hot(r) || r.unread),
    ).length;
};
// Local material review updates badges immediately; queue ordering stays stable while reading chat.
materialDialog.addEventListener("close", () => {
  refreshMetrics();
  if (tab !== "chat" && !document.querySelector("dialog[open]")) render();
  else if (get()) patchUnread(get());
});
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.reviewMaterial226) {
      const r = rows.find((x) => x.id === b.dataset.reviewMaterial226);
      if (!isMine(r)) return;
      selected = r.id;
      openMaterials(r);
      matFilter = "new";
      matRender();
      return;
    }
    if (b.dataset.feedback226) {
      openFeedback226(rows.find((x) => x.id === b.dataset.feedback226));
      return;
    }
  },
  true,
);

// V2.27: asynchronous feedback, accessible dismissal and optional simulated latency.
const spinner227 = () => '<span class="spin227" aria-hidden="true"></span>';
const wait227 = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function closeDialog227(d) {
  const preferred = d.querySelector(
    "#cancel,#teamCancel,#stageChangeCancel,#stagePayoutCancel,#chatInfoClose,#filePreviewClose,#capacityClose,[data-mat-close],[data-pkg-close],[data-review-close],[data-res-close],[data-close-feedback226]",
  );
  if (preferred) {
    preferred.click();
    return;
  }
  if (d.dispatchEvent(new Event("cancel", { cancelable: true }))) d.close();
}
function decorateDialog227(d) {
  if (!d.open) return;
  const buttons = [...d.querySelectorAll("button")];
  let native = buttons.find(
    (b) =>
      b.classList.contains("x227") ||
      /^[✕×✖]$/.test(b.textContent.trim()) ||
      b.id === "filePreviewClose",
  );
  if (native) {
    if (!native.classList.contains("x227")) {
      native.classList.add("close-native227");
      native.setAttribute("aria-label", "Закрыть окно");
      native.title = "Закрыть окно";
      if (native.id === "filePreviewClose" && native.textContent !== "×")
        native.textContent = "×";
    }
    return;
  }
  const x = document.createElement("button");
  x.type = "button";
  x.className = "secondary x227";
  x.textContent = "×";
  x.setAttribute("aria-label", "Закрыть окно");
  x.title = "Закрыть окно";
  x.onclick = () => closeDialog227(d);
  d.classList.add("has-x227");
  d.prepend(x);
}
const showNative227 = HTMLDialogElement.prototype.showModal;
HTMLDialogElement.prototype.showModal = function () {
  const ret = showNative227.call(this);
  decorateDialog227(this);
  return ret;
};
// Some dialogs rebuild their markup while open. Reinsert the same single close affordance.
new MutationObserver((records) => {
  const ds = new Set();
  for (const m of records) {
    const d = m.target;
    if (d instanceof HTMLDialogElement && d.open) ds.add(d);
  }
  for (const d of ds) decorateDialog227(d);
}).observe(document.body, { childList: true, subtree: true });
// Keep back navigation; desktop cards gain a close control only when open.
const renderDetail227 = renderDetail;
renderDetail = function () {
  renderDetail227();
  if (tab === "chat" || !mobileDetail) return;
  const back = $("detail")?.querySelector("#back");
  if (!back || $("detail").querySelector(".detail-exit227")) return;
  const x = document.createElement("button");
  x.className = "secondary detail-exit227";
  x.type = "button";
  x.textContent = "×";
  x.setAttribute("aria-label", "Закрыть карточку");
  x.title = "Закрыть карточку";
  x.onclick = () => back.click();
  back.before(x);
};
// Escape mirrors the existing navigation and never discards text typed in a field.
document.addEventListener("keydown", (e) => {
  if (
    e.key !== "Escape" ||
    e.defaultPrevented ||
    document.querySelector("dialog[open]") ||
    e.target.matches?.("input,textarea,[contenteditable=true],select")
  )
    return;
  const b = tab === "chat" ? $("chatBack") : mobileDetail ? $("back") : null;
  if (b) {
    e.preventDefault();
    b.click();
  }
});
let latency227 = false,
  navBusy227 = false,
  replaying227 = false;
const navLoad227 = document.createElement("div");
navLoad227.className = "nav-load227";
navLoad227.hidden = true;
navLoad227.setAttribute("role", "status");
navLoad227.innerHTML = spinner227() + "<span>Загрузка раздела…</span>";
document.body.append(navLoad227);
const cap227 = renderCapacityDialog;
renderCapacityDialog = function () {
  cap227();
  const host = $("capacityBody");
  if (!host.querySelector("#latency227")) {
    const label = document.createElement("label");
    label.className = "demo-latency227";
    label.innerHTML =
      '<input type="checkbox" id="latency227"> Имитировать задержку загрузки (0,7 с)';
    label.querySelector("input").checked = latency227;
    label.querySelector("input").onchange = (e) =>
      (latency227 = e.target.checked);
    host.append(label);
  }
};
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button[data-nav],button[data-view]");
    if (!b || !latency227 || replaying227) return;
    if (navBusy227) {
      e.stopImmediatePropagation();
      e.preventDefault();
      return;
    }
    if (b.classList.contains("active")) return;
    e.stopImmediatePropagation();
    e.preventDefault();
    navBusy227 = true;
    navLoad227.hidden = false;
    $("main").setAttribute("aria-busy", "true");
    const selector = b.dataset.nav
      ? `[data-nav="${b.dataset.nav}"]`
      : `[data-view="${b.dataset.view}"]`;
    setTimeout(() => {
      try {
        replaying227 = true;
        document.querySelector(selector)?.click();
      } finally {
        replaying227 = false;
        navBusy227 = false;
        navLoad227.hidden = true;
        $("main").removeAttribute("aria-busy");
      }
    }, 700);
  },
  true,
);
// File preview shows actual pending state and a failure path, not a fictional percentage.
let previewSeq227 = 0;
previewFile = function (id) {
  const f = fileRegistry.get(id);
  if (!f) return;
  const d = $("filePreview"),
    body = $("filePreviewBody"),
    seq = ++previewSeq227;
  body.replaceChildren();
  $("filePreviewTitle").textContent = f.name;
  $("filePreviewMeta").textContent = fileSize(f.size);
  $("filePreviewDownload").href = f.url;
  $("filePreviewDownload").download = f.name;
  body.setAttribute("aria-busy", "true");
  body.innerHTML =
    '<div class="load227 preview-wait227" role="status">' +
    spinner227() +
    "<span>Открываем файл…</span></div>";
  if (!d.open) d.showModal();
  let done = false,
    previewUrl = null;
  const alive = () => seq === previewSeq227 && d.open && !done;
  const finish = (el) => {
    clearTimeout(timer);
    if (!alive()) return;
    done = true;
    body.replaceChildren(el);
    body.removeAttribute("aria-busy");
  };
  const msg = (t) => {
    const p = document.createElement("p");
    p.textContent = t;
    finish(p);
  };
  const timer = setTimeout(
    () =>
      msg(
        "Просмотр не загрузился. Скачайте оригинал или откройте файл повторно.",
      ),
    15000,
  );
  const cleanup = () => {
    clearTimeout(timer);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
  };
  d.addEventListener("close", cleanup, { once: true });
  (async () => {
    try {
      const a = new Uint8Array(await f.blob.slice(0, 16).arrayBuffer());
      if (!alive()) return;
      const ascii = String.fromCharCode(...a);
      let mime = "";
      if (a[0] === 137 && ascii.slice(1, 4) === "PNG") mime = "image/png";
      else if (a[0] === 255 && a[1] === 216 && a[2] === 255)
        mime = "image/jpeg";
      else if (/^GIF8[79]a/.test(ascii)) mime = "image/gif";
      else if (ascii.startsWith("RIFF") && ascii.slice(8, 12) === "WEBP")
        mime = "image/webp";
      else if (ascii.startsWith("BM")) mime = "image/bmp";
      else if (ascii.startsWith("%PDF-")) mime = "application/pdf";
      if (mime.startsWith("image/")) {
        const el = document.createElement("img");
        el.alt = f.name;
        previewUrl = URL.createObjectURL(f.blob.slice(0, f.size, mime));
        el.onload = () => finish(el);
        el.onerror = () =>
          msg("Не удалось отобразить изображение. Скачайте оригинал.");
        el.src = previewUrl;
      } else if (mime === "application/pdf") {
        const el = document.createElement("iframe");
        el.title = "Просмотр PDF " + f.name;
        el.setAttribute("sandbox", "");
        el.setAttribute("referrerpolicy", "no-referrer");
        previewUrl = URL.createObjectURL(f.blob.slice(0, f.size, mime));
        el.src = previewUrl;
        finish(el);
        const note = document.createElement("p");
        note.className = "file-load228";
        note.textContent =
          "Если встроенный просмотрщик недоступен, скачайте оригинал PDF.";
        body.append(note);
      } else if (
        /^text\/(plain|csv|tab-separated-values)$/.test(f.type) ||
        /\.(txt|csv|log)$/i.test(f.name)
      ) {
        const t = await f.blob.slice(0, 200000).text();
        const el = document.createElement("pre");
        el.textContent =
          t + (f.size > 200000 ? "\n… показаны первые 200 КБ" : "");
        finish(el);
      } else
        msg(
          "Безопасный встроенный просмотр этого формата не поддерживается. Скачайте оригинал.",
        );
    } catch {
      msg("Не удалось прочитать файл. Скачайте оригинал.");
    }
  })();
};
$("filePreview").addEventListener("close", () => {
  previewSeq227++;
  $("filePreviewBody").removeAttribute("aria-busy");
});
// ZIP runs asynchronously and ignores duplicate clicks while in progress.
const originalZip227 = zip224;
let zipping227 = false;
zip224 = async function (ids, name) {
  if (zipping227) {
    toast("Архив уже формируется");
    return;
  }
  const fs = [...new Set(ids)]
    .map((id) => fileRegistry.get(id))
    .filter(Boolean);
  if (!fs.length || fs.reduce((s, f) => s + f.size, 0) > 200 * 1024 * 1024)
    return originalZip227(ids, name);
  zipping227 = true;
  const b = document.activeElement?.closest?.("button");
  const text = b?.innerHTML;
  const wasDisabled = b?.disabled;
  const d = [...document.querySelectorAll("dialog[open]")].at(-1);
  const status = document.createElement("div");
  status.className = "load227 zip-progress227";
  status.setAttribute("role", "status");
  status.innerHTML =
    spinner227() + "<span>Собираем ZIP · " + fs.length + " файлов…</span>";
  if (d) d.append(status);
  else {
    status.className = "nav-load227";
    document.body.append(status);
  }
  if (b) {
    b.disabled = true;
    b.classList.add("busy227");
    b.innerHTML = spinner227() + "<span>Подготовка ZIP…</span>";
    b.setAttribute("aria-busy", "true");
  }
  try {
    await wait227(latency227 ? 700 : 32);
    await originalZip227(ids, name);
  } catch (err) {
    toast("Не удалось собрать архив. Попробуйте ещё раз.");
  } finally {
    zipping227 = false;
    status.remove();
    if (b) {
      b.disabled = wasDisabled;
      b.innerHTML = text;
      b.classList.remove("busy227");
      b.removeAttribute("aria-busy");
    }
  }
};

// V2.28: UI safeguards, bounded uploads, incremental ZIP checksum.
async function crcFile228(blob) {
  let c = 0xffffffff;
  for (let p = 0; p < blob.size; p += 1024 * 1024) {
    const a = new Uint8Array(
      await blob.slice(p, p + 1024 * 1024).arrayBuffer(),
    );
    for (let i = 0; i < a.length; i++)
      c = crcTable224[(c ^ a[i]) & 255] ^ (c >>> 8);
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  return (c ^ 0xffffffff) >>> 0;
}
const forbidden228 =
  '#managerSelect,#simulateIncoming,#simulateStart,#simulateResult,#chatDemoStart,#chatDemoResult,#teamRace,[data-stress],[data-live-settings],[data-live-step],[data-live-run],[data-stage-event="receipt"],[data-stage-event="accept"],[data-stage-event="revision"],[data-spec-event="take"],[data-spec-event="accept"],[data-spec-event="refuse"],[data-ordinary-delivery],[data-res-view],[data-pkg-view],[data-mat-customer],[data-mat-manager],[data-mat-copy],[data-mat-send],[data-mat-rotate]';
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button,a");
    if (!b) return;
    if (b.matches(forbidden228)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    const id =
      b.dataset.stageOrder ||
      b.dataset.specOrder ||
      b.dataset.payOrder ||
      b.dataset.deliveryOrder ||
      b.dataset.reviewMaterial226 ||
      b.dataset.feedback226;
    const r = id ? rows.find((x) => x.id === id) : null;
    if (id && !isMine(r)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Запись недоступна");
    }
  },
  true,
);
document.addEventListener(
  "change",
  (e) => {
    const t = e.target;
    if (t.id === "managerSelect") {
      e.stopImmediatePropagation();
      return;
    }
    if (t.type === "file" && t.files?.length && !validateUploads228(t.files)) {
      t.value = "";
      e.stopImmediatePropagation();
      toast(
        "Файлы не добавлены. Проверьте размер, количество и общий лимит сеанса.",
      );
    }
  },
  true,
);
// Disallow manager-side impersonation of acceptance; external actor transitions require server events.
const show228 = showModal;
showModal = function (edit = false) {
  const r = get();
  if (r && ["assign", "found"].includes(r.status) && !edit) {
    toast("Ожидается событие от исполнителя");
    return;
  }
  return show228(edit);
};
$("stagePayoutForm").addEventListener(
  "submit",
  (e) => {
    if (
      !payoutTarget ||
      !isMine(payoutTarget.r) ||
      !pendingPayouts(payoutTarget.r).some((x) => x.i === payoutTarget.i)
    ) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Платёж больше недоступен.");
    }
  },
  true,
);
// Release temporary object URLs when leaving the local session.
window.addEventListener("pagehide", (e) => {
  if (!e.persisted)
    for (const f of fileRegistry.values()) URL.revokeObjectURL(f.url);
});

