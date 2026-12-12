const managerShiftsEnabled = document.querySelector('meta[name="manager-shifts-enabled"]')?.content === "1";
let workspaceState = {
  preferences: {},
  adminAvailable: false,
  canReply: false,
};
let workspaceLoading = false;
let workspaceInitialized = false;
let preferenceQueue = Promise.resolve();
let v230Notices = [];
let p31Pins = new Set(),
  p31Recent = [],
  p31Quick = { apps: new Set(), orders: new Set() },
  p31Saved = [],
  p31Reminders = [];
let p31SearchExpanded = false,
  p31AdminDraft = "",
  p31AdminOrder = "",
  p31AdminFiles = [],
  p31AdminUnread = 0,
  p31FileSeq = 0;
let p31Messages = [],
  workspaceMessageKey = "",
  workspaceSending = false,
  workspaceReplyTo = "";
const workspacePath = "/api/manager/workspace";
function workspaceRequest(path = "", options = {}) {
  return serverApi.request(workspacePath + path, options);
}
function workspaceError(error) {
  toast(error.message || "Не удалось выполнить действие");
}
function p31Write(key, value) {
  preferenceQueue = preferenceQueue
    .then(() =>
      workspaceRequest("/preferences", { method: "PUT", body: { key, value } }),
    )
    .catch(workspaceError);
}
/* Manager V2.30.2 workspace, adapted from the supplied design. */

const v230I = {
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
  user: '<circle cx="12" cy="8" r="3.5"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  history: '<path d="M3 12a9 9 0 1 1 2.6 6.4M3 5v7h7m2-5v5l3 2"/>',
  chat: '<path d="M4 4h16v13H9l-5 4zM8 9h8M8 13h5"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v5h5M9 12h6M9 16h6"/>',
  settings:
    '<path d="M4 7h16M4 12h16M4 17h16"/><circle cx="8" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="17" r="2"/>',
  shield: '<path d="m12 3 8 3v6c0 5-4 8-8 10-4-2-8-5-8-10V6zM9 12l2 2 4-4"/>',
  transfer: '<path d="M3 7h17m-4-4 4 4-4 4M21 17H4m4-4-4 4 4 4"/>',
  inbox: '<path d="M4 5h16l2 10v5H2v-5zM2 15h6l2 3h4l2-3h6"/>',
  alert: '<path d="M12 3 2 20h20zM12 9v4m0 3v1"/>',
  check: '<path d="m5 12 5 5L19 7"/>',
  wallet:
    '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3 10h18M7 15h4"/>',
};
const v230Svg = (k) =>
  `<svg class="v230-icon" viewBox="0 0 24 24" aria-hidden="true">${v230I[k] || v230I.file}</svg>`;
const v230Btn = (act, title, icon = "", value = "") =>
  `<button type="button" class="secondary" data-v230="${act}" data-value="${esc(value)}">${icon ? v230Svg(icon) : ""}${esc(title)}</button>`;
const v230Menu = (act, title, sub, icon, value = "") =>
  `<button type="button" class="v230-menu" data-v230="${act}" data-value="${esc(value)}">${v230Svg(icon)}<span><strong>${esc(title)}</strong>${sub ? `<small>${esc(sub)}</small>` : ""}</span>${v230Svg("next")}</button>`;
const v230Empty = (title, body = "") =>
  `<div class="v230-empty">${v230Svg("inbox")}<b>${esc(title)}</b>${body ? `<p>${esc(body)}</p>` : ""}</div>`;
const v230Row = (id) => rows.find((r) => r.id === id);
const v230Mine = () => rows.filter((r) => isMine(r) && r.status !== "closed");
const v230New = () =>
  v230Mine().filter((r) =>
    v230Notices.some((n) => n.row === r.id && !n.read && n.type === "work"),
  );
let v230Offline = false,
  v230Filter = "all",
  v230Mode = "",
  v230Seq = 0;
let v230Issues = [];
let v230Reconcile = new Set();
const v230Dialog = document.createElement("dialog");
v230Dialog.id = "v230Dialog";
v230Dialog.className = "v230-dialog";
v230Dialog.setAttribute("aria-labelledby", "v230Title");
document.body.append(v230Dialog);
let v230Open = (mode, title, subtitle, body, foot = "") => {
  v230Mode = mode;
  v230Dialog.dataset.ux29Dirty = "0";
  v230Dialog.innerHTML = `<header class="v230-dhead"><div><h2 id="v230Title">${esc(title)}</h2>${subtitle ? `<small>${esc(subtitle)}</small>` : ""}</div><button class="secondary" type="button" data-v230="close" aria-label="Закрыть">${v230Svg("close")}</button></header><div class="v230-dbody">${body}</div><footer class="v230-dfoot">${foot}</footer>`;
  if (!v230Dialog.open) v230Dialog.showModal();
};
function v230Close() {
  p31AdminCapture();
  if (v230Dialog.open) v230Dialog.close();
}
function v230Header() {
  const host = document.querySelector(".team-switch");
  if (!host) return;
  host.classList.add("v230-head");
  let controls = host.querySelector(".v230-controls");
  if (!controls) {
    if (host.querySelector(".manager-static228"))
      host.querySelector(".manager-static228").hidden = true;
    host.insertAdjacentHTML(
      "beforeend",
      `<button type="button" data-v230="search" aria-label="Поиск по CRM" title="Поиск по CRM">${v230Svg("search")}</button><button type="button" data-v230="notices" aria-label="Уведомления" title="Уведомления">${v230Svg("bell")}<span class="v230-count" id="v230Bell" hidden></span></button><button type="button" data-v230="profile" aria-label="Рабочий профиль" title="Рабочий профиль">${v230Svg("user")}<span class="v230-name">${esc(managerName(managerId))}</span></button><span class="v230-controls" hidden></span>`,
    );
  }
  const n = v230Notices.filter((x) => !x.read).length;
  const badge = $("v230Bell");
  badge.hidden = !n;
  badge.textContent = n;
}
function v230NoticesDraw() {
  v230Open(
    "notices",
    "Уведомления",
    "События по вашему рабочему пространству",
    `<div class="v230-filter">${[
      ["all", "Все"],
      ["work", "Работа"],
      ["finance", "Финансы"],
      ["handoff", "Передачи"],
      ["admin", "Администрация"],
    ]
      .map(
        ([k, t]) =>
          `<button type="button" data-v230="noticefilter" data-value="${k}" class="${v230Filter === k ? "active" : ""}">${t}</button>`,
      )
      .join("")}</div>${
      v230Notices.some((n) => v230Filter === "all" || n.type === v230Filter)
        ? `<div class="v230-section">${v230Notices
            .filter((n) => v230Filter === "all" || n.type === v230Filter)
            .map((n) =>
              v230Menu(
                "notice",
                n.title + (n.read ? "" : " · новое"),
                n.text + " · " + n.time,
                n.type === "finance"
                  ? "wallet"
                  : n.type === "admin"
                    ? "chat"
                    : n.type === "handoff"
                      ? "transfer"
                      : "inbox",
                n.id,
              ),
            )
            .join("")}</div>`
        : v230Empty("Нет уведомлений", "Новые события появятся здесь.")
    }`,
    v230Btn("readall", "Отметить все прочитанными", "check"),
  );
}
function v230Go(r, role = "", direct = false) {
  if (!r || !scopeRow(r)) {
    v230Close();
    toast("Запись недоступна: ответственный изменился");
    return;
  }
  if (v230Dialog.open) v230Close();
  page = inApps(r) ? "apps" : "orders";
  filter =
    page === "apps"
      ? isMine(r)
        ? "mine"
        : "new"
      : r.status === "closed"
        ? "archive"
        : "active";
  boardFilters[page] = listFilters[page] = filter;
  search = "";
  $("search").value = "";
  selected = r.id;
  tab = "overview";
  mobileDetail = true;
  delete r.opsNew;
  void workspaceMarkRead(
    v230Notices
      .filter((n) => n.row === r.id && n.type === "work")
      .map((n) => n.id),
  );
  render();
  void ensureManagerRowHydrated(r.id).then(() => {
    render();
    if (role) openChat(role);
    if (direct) showModal();
  });
}
function v230Assignments() {
  v230Open(
    "assignments",
    "Новые назначения",
    "Заявки и заказы уже закреплены за вами",
    v230New().length
      ? `<div class="v230-section">${v230New()
          .map((r) =>
            v230Menu(
              "goto",
              `${r.displayId || r.id} · ${r.title}`,
              `${r.opsNew} · ${info[r.status][0]}`,
              "inbox",
              r.id,
            ),
          )
          .join("")}</div>`
      : v230Empty(
          "Нет новых назначений",
          "Все назначения просмотрены. Они остаются в ваших заявках и заказах.",
        ),
  );
}
function v230Drafts() {
  const rs = Object.keys(quoteDrafts).map(v230Row).filter(isMine);
  const cs = Object.keys(drafts).filter(
    (k) => drafts[k]?.trim() && isMine(v230Row(k.split("|")[0])),
  );
  v230Open(
    "drafts",
    "Мои черновики",
    "Доступны только по закреплённым за вами заявкам",
    rs.length || cs.length
      ? `<div class="v230-section">${rs.map((r) => v230Menu("quoteDraft", r.id + " · " + r.title, "Формирование заказа", "file", r.id)).join("")}${cs
          .map((k) => {
            const [id, role] = k.split("|");
            return v230Menu(
              "chatDraft",
              id + " · " + roleTitle(role),
              "Черновик сообщения",
              "chat",
              k,
            );
          })
          .join("")}</div>`
      : v230Empty(
          "Нет черновиков",
          "Сохраните форму заказа или начните писать сообщение.",
        ),
  );
}
function v230IssuesDraw() {
  v230Open(
    "issues",
    "Связь с администратором",
    "Для вопросов, которые нельзя решить самостоятельно",
    `<p class="hint">Например, спор по заказу, ошибка системы или необходимость перераспределить работу. Это не согласование оплаты: обычные операции выполняются без администратора.</p>${v230Issues.length ? `<div class="v230-section">${v230Issues.map((i) => v230Menu("issue", i.title, `${i.id} · ${i.state}${i.row ? " · " + i.row : ""}`, "chat", i.id)).join("")}</div>` : v230Empty("Нет открытых вопросов", "Создайте обращение, только если нужна помощь.")}`,
    `<button class="primary" type="button" data-v230="issueNew">Сообщить о проблеме</button>`,
  );
}
function v230IssueNew(id = "") {
  const r = v230Row(id);
  if (id && !isMine(r)) return;
  v230Open(
    "issueNew",
    "Сообщить о проблеме",
    r ? `${r.id} · ${r.title}` : "Вопрос администрации",
    `<form class="v230-form" id="v230IssueForm"><label>Тип вопроса<select id="v230IssueType"><option>Спор с заказчиком</option><option>Проблема с исполнителем</option><option>Перераспределение нагрузки</option><option>Финансовое расхождение</option><option>Техническая ошибка</option><option>Другое</option></select></label><label>Описание<textarea id="v230IssueText" rows="4" required maxlength="2000" placeholder="Что произошло и какая помощь нужна?"></textarea></label><p class="hint">Заказчик и исполнитель не увидят это сообщение. Работа по заказу не блокируется.</p></form>`,
    `<button type="button" class="secondary" data-v230="issues">Отмена</button><button class="primary" form="v230IssueForm" type="submit">Отправить</button>`,
  );
  $("v230IssueForm").onsubmit = async (e) => {
    e.preventDefault();
    if (v230Offline) return toast("Нет соединения");
    const text = $("v230IssueText").value.trim();
    if (!text) return;
    try {
      const issue = await workspaceRequest("/issues", {
        method: "POST",
        body: {
          row: id || "",
          issue_type: $("v230IssueType").value,
          text,
        },
      });
      const idx = v230Issues.findIndex((x) => x.id === issue.id);
      if (idx >= 0) v230Issues[idx] = issue;
      else v230Issues.push(issue);
      v230Issue(issue.id);
      toast("Обращение отправлено");
    } catch (error) {
      workspaceError(error);
    }
  };
}
function v230Issue(id) {
  const i = v230Issues.find((x) => x.id === id);
  if (!i) return;
  v230Open(
    "issue",
    "" + i.title,
    `${i.id} · ${i.state}${i.row ? " · " + i.row : ""}`,
    `${(i.messages || [])
      .map(
        (m) =>
          `<div class="v230-note"><small>${esc(m.who)}${m.time ? " · " + esc(m.time) : ""}</small><p>${esc(m.text)}</p></div>`,
      )
      .join("")}<form id="v230Reply" class="v230-form"><label>Сообщение<textarea id="v230ReplyText" required rows="3" maxlength="2000" placeholder="Уточните информацию"></textarea></label></form>`,
    `<button class="secondary" type="button" data-v230="issues">К списку</button><button class="primary" type="submit" form="v230Reply">Отправить</button>`,
  );
  $("v230Reply").onsubmit = async (e) => {
    e.preventDefault();
    if (v230Offline) return toast("Нет соединения");
    const text = $("v230ReplyText").value.trim();
    if (!text) return;
    try {
      const updated = await workspaceRequest(
        "/issues/" + encodeURIComponent(id) + "/messages",
        { method: "POST", body: { text } },
      );
      const idx = v230Issues.findIndex((x) => x.id === id);
      if (idx >= 0) v230Issues[idx] = updated;
      v230Issue(id);
      toast("Ответ отправлен");
    } catch (error) {
      workspaceError(error);
    }
  };
}
function v230ReconcileOpen(id) {
  const r = v230Row(id);
  if (!isMine(r)) return;
  v230Open(
    "reconcile",
    "Сверка финансовой операции",
    `${r.id} · ${r.title}`,
    `<p>Результат предыдущего перевода неизвестен. Не выполняйте новый перевод до проверки банковской истории.</p><form id="v230ReconForm" class="v230-form"><label>Результат сверки<select id="v230ReconResult" required><option value="">Выберите результат</option><option value="done">Перевод найден в банковской истории</option><option value="notdone">Перевод не был выполнен</option></select></label><label>Комментарий<textarea id="v230ReconText" rows="2" required maxlength="500" placeholder="Номер операции или причина"></textarea></label><p class="hint">При найденном переводе подтвердите его в существующей форме выплаты с чеком; новый перевод не нужен.</p></form>`,
    `<button class="secondary" data-v230="close" type="button">Отмена</button><button class="primary" form="v230ReconForm" type="submit">Сохранить результат</button>`,
  );
  $("v230ReconForm").onsubmit = (e) => {
    e.preventDefault();
    if (v230Offline) return toast("Нет соединения");
    const result = $("v230ReconResult").value;
    const text = $("v230ReconText").value.trim();
    if (!result || !text) return;
    v230Reconcile.delete(id);
    p31Write("reconcile", [...v230Reconcile]);
    v230Close();
    render();
    toast(
      result === "done"
        ? "Сверка сохранена — подтвердите выплату с чеком"
        : "Сверка сохранена — можно повторить перевод",
    );
  };
}
window.v230AddReconcile = function (id) {
  if (!id || v230Reconcile.has(id)) return;
  v230Reconcile.add(id);
  p31Write("reconcile", [...v230Reconcile]);
  render();
  toast("Требуется сверка перевода");
};
function v230Recipients() {
  return Object.entries(managers)
    .filter(([id]) => id !== managerId)
    .map(
      ([id, name]) =>
        `<option value="${esc(id)}">${esc(name)} · ${rows.filter((r) => r.managerId === id && r.status !== "closed").length} активных</option>`,
    )
    .join("");
}
function v230ClearPrivate(r) {
  delete quoteDrafts[r.id];
  for (const k of Object.keys(drafts))
    if (k.startsWith(r.id + "|")) {
      delete drafts[k];
      delete attachments[k];
    }
  if (typeof noteDrafts !== "undefined") delete noteDrafts[r.id];
}
function v230Settings() {
  v230Open(
    "settings",
    "Настройки",
    "Личные настройки интерфейса",
    `<div class="v230-section">${v230Menu("theme", "Оформление", "Переключить светлую / тёмную тему", "settings")}${v230Menu("notices", "Уведомления", "Посмотреть полученные события", "bell")}</div>`,
  );
}
const v230BoardCard = boardCard;
boardCard = function (r) {
  let html = v230BoardCard(r);
  if (r.opsNew && isMine(r))
    html = html.replace(
      "</h3>",
      '</h3><span class="v230-tag">' + esc(r.opsNew) + "</span>",
    );
  return html;
};
const v230OriginalDetail = renderDetail;
renderDetail = function () {
  v230OriginalDetail();
  const r = get();
  if (!r || !isMine(r) || tab === "chat" || r.status === "closed") return;
  const host = $("detail").querySelector(".team-panel,.team226");
  if (host && !host.querySelector('[data-v230="issueNew"]')) {
    host.insertAdjacentHTML(
      "beforeend",
      `<div class="v230-actionrow">${v230Btn("issueNew", "Сообщить о проблеме", "", r.id)}${r.kind === "app" && ["quote", "wait"].includes(r.status) && !r.paymentStages?.some((s) => s.paid) ? v230Btn("closeApp", "Закрыть заявку", "", r.id) : ""}</div>`,
    );
  }
  if (
    v230Reconcile.has(r.id) &&
    !$("detail").querySelector('[data-v230="reconcile"]')
  ) {
    $("detail")
      .querySelector(".next")
      ?.insertAdjacentHTML(
        "afterbegin",
        `<div class="v230-warn">Требуется сверка перевода. Не повторяйте перевод. ${v230Btn("reconcile", "Сверить", "", r.id)}</div>`,
      );
  }
};
const v230OriginalRender = render;
render = function () {
  v230OriginalRender();
  v230Header();
  const list = $("list");
  for (const b of list.querySelectorAll("[data-row]")) {
    const r = v230Row(b.dataset.row);
    if (r?.opsNew && isMine(r) && !b.querySelector(".v230-tag")) {
      const t = document.createElement("span");
      t.className = "v230-tag";
      t.textContent = r.opsNew;
      const title = b.querySelector("h3,b");
      if (title) title.after(t);
      else b.append(t);
    }
  }
  for (const id of v230Reconcile) {
    const r = v230Row(id);
    if (
      !isMine(r) ||
      !["finance", "tasks"].includes(page) ||
      isBoard() ||
      !["all", "payout"].includes(filter)
    )
      continue;
    const q = list.querySelector(
      `.q-row:has([data-row="${CSS.escape(id)}"])`,
    );
    if (q) {
      q.querySelector(".q-meta")?.insertAdjacentHTML(
        "afterbegin",
        '<span class="v230-tag">Требуется сверка</span>',
      );
      const a = q.querySelector(".q-actions");
      if (a) a.innerHTML = v230Btn("reconcile", "Сверить", "", id);
    }
  }
};
// Keep the ownership marker in the existing record and never insert a duplicate queue item.
document.addEventListener(
  "click",
  (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const id = b.dataset.row || b.dataset.nextRow || b.dataset.quickRow;
    if (id) {
      const r = v230Row(id);
      if (isMine(r) && r.opsNew) {
        delete r.opsNew;
        v230Notices.filter((n) => n.row === id).forEach((n) => (n.read = true));
        v230Header();
      }
    }
    if (
      v230Offline &&
      b.matches(
        "#next,[data-next-row],[data-team-transfer],[data-pay-stage],[data-q-payout],[data-mat-status],[data-mat-reject],[data-res-apply],[data-pkg-send]",
      )
    ) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Нет соединения. Изменения недоступны.");
    }
  },
  true,
);
document.addEventListener(
  "submit",
  (e) => {
    if (v230Offline) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toast("Нет соединения. Данные не изменены.");
    }
  },
  true,
);

const v230OldTransfer = openTransfer;
openTransfer = function (r) {
  if (v230Offline) return toast("Нет соединения");
  if (v230Reconcile.has(r.id))
    return toast("Сначала завершите сверку финансовой операции");
  v230OldTransfer(r);
  $("teamTo").innerHTML = v230Recipients();
  $("teamReason").placeholder = "Например, высокая нагрузка";
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-v230]");
  if (!b) return;
  const a = b.dataset.v230,
    v = b.dataset.value || "";
  switch (a) {
    case "close":
      v230Close();
      break;
    case "profile":
      v230Profile();
      break;
    case "notices":
      v230Filter = "all";
      v230NoticesDraw();
      break;
    case "noticefilter":
      v230Filter = v;
      v230NoticesDraw();
      break;
    case "readall":
      void workspaceMarkRead(v230Notices.map((n) => n.id)).then(
        v230NoticesDraw,
      );
      break;
    case "notice": {
      const n = v230Notices.find((x) => x.id === v);
      if (!n) break;
      void workspaceMarkRead([n.id]);
      v230Header();
      if (n.type === "handoff") void managerHandoffsOpen();
      else if (n.issue) v230Issue(n.issue);
      else if (n.row && v230Reconcile.has(n.row)) v230ReconcileOpen(n.row);
      else if (n.row) v230Go(v230Row(n.row));
      else v230NoticesDraw();
      break;
    }
    case "search":
      v230Search();
      break;
    case "assignments":
      v230Assignments();
      break;
    case "goto":
      v230Go(v230Row(v));
      break;
    case "drafts":
      v230Drafts();
      break;
    case "quoteDraft":
      v230Go(v230Row(v), "", true);
      break;
    case "chatDraft": {
      let [id, role] = v.split("|");
      v230Go(v230Row(id), role);
      break;
    }
    case "issues":
      v230IssuesDraw();
      break;
    case "issueNew":
      v230IssueNew(v);
      break;
    case "issue":
      v230Issue(v);
      break;
    case "reconcile":
      v230ReconcileOpen(v);
      break;
    case "transfers":
      v230TransfersDraw();
      break;
    case "bulk":
      v230Bulk();
      break;
    case "closeApp":
      v230CloseApp(v);
      break;
    case "settings":
      v230Settings();
      break;
    case "theme":
      v230Theme();
      break;
    case "permissions":
      v230Permissions();
      break;
  }
});
// A real prototype is offline-only; expose a concrete theme override rather than replacing source theme rules.

Object.assign(v230I, {
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  pin: '<path d="m16 3 5 5-4 1-3 5v4l-3-3-6 6 6-6-3-3h4l5-3z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  users:
    '<circle cx="9" cy="8" r="3"/><path d="M2 20v-2a7 7 0 0 1 14 0v2M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 4 5"/>',
  clip: '<path d="m9 15 7-7a3 3 0 0 1 4 4l-9 9a5 5 0 0 1-7-7L15 3a2 2 0 0 1 3 3L8 16"/>',
  send: '<path d="m3 3 18 9-18 9 3-9zm3 9h15"/>',
  filter: '<path d="M4 6h16M7 12h10M10 18h4"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  zap: '<path d="m13 2-9 12h7l-1 8 10-12h-7z"/>',
});
const p31Btn = (a, label, icon, value = "", extra = "") =>
  `<button type="button" class="p31-iconbtn ${extra}" data-p31="${a}" data-value="${esc(value)}" title="${esc(label)}" aria-label="${esc(label)}">${v230Svg(icon)}</button>`;
let p31Scroll = new Map();
const p31Key = () =>
  [
    page,
    filter,
    search,
    boardSort,
    [...(p31Quick[page] || [])].sort().join(","),
  ].join("|");
function p31Remember(r) {
  if (!isMine(r)) return;
  p31Recent = [r.id, ...p31Recent.filter((x) => x !== r.id)].slice(0, 12);
  p31Write("recent", p31Recent);
}
function p31Pin(r) {
  if (!isMine(r) || r.status === "closed") return;
  const was = p31Pins.has(r.id);
  was ? p31Pins.delete(r.id) : p31Pins.add(r.id);
  p31Write("pins", [...p31Pins]);
  v230Close();
  render();
  toast(was ? "Заказ откреплён" : "Закреплено для вас");
}
const p31OldCompare = compareRows;
compareRows = function (a, b) {
  return (
    Number(p31Pins.has(b.id) && isMine(b)) -
      Number(p31Pins.has(a.id) && isMine(a)) || p31OldCompare(a, b)
  );
};
function p31Matches(r, k) {
  if (k === "pin") return p31Pins.has(r.id) && isMine(r);
  if (k === "unread")
    return (
      isMine(r) && unreadRole(r, "customer") + unreadRole(r, "executor") > 0
    );
  if (k === "overdue") return !!deadlineState(r)?.late;
  if (k === "today") {
    const st = currentStage(r);
    const d = st
      ? ["assign", "found", "agree", "work", "revision"].includes(r.status)
        ? st.execDue
        : st.clientDue
      : (["assign", "found", "agree", "work", "revision"].includes(r.status)
          ? r.executorDeadline || r.customerDeadline
          : r.customerDeadline) || "";
    const today = new Date().toLocaleDateString("sv-SE", {
      timeZone: "Europe/Moscow",
    });
    return r.status !== "closed" && String(d || "").slice(0, 10) === today;
  }
  return true;
}
const p31OldVisible = visible;
visible = function () {
  let a = p31OldVisible();
  const f = p31Quick[page];
  if (f?.size) a = a.filter((r) => [...f].every((k) => p31Matches(r, k)));
  return a;
};
function p31Header() {
  v230Header();
  const host = document.querySelector(".v230-head");
  if (!host) return;
  if (!$("p31Admin")) {
    const b = document.createElement("button");
    b.type = "button";
    b.id = "p31Admin";
    b.dataset.p31 = "admin";
    b.title = "Связь с администрацией";
    b.setAttribute("aria-label", "Связь с администрацией");
    b.innerHTML =
      v230Svg("chat") +
      '<span class="p31-admin-text">Администрация</span><span class="p31-admin-badge" id="p31AdminBadge"></span>';
    host.querySelector('[data-v230="notices"]').before(b);
  }
  $("p31AdminBadge").textContent = p31AdminUnread;
  $("p31AdminBadge").hidden = !p31AdminUnread;
}
function p31HeaderBadge() {
  if ($("p31AdminBadge")) {
    $("p31AdminBadge").textContent = p31AdminUnread;
    $("p31AdminBadge").hidden = !p31AdminUnread;
  }
}
function p31Capacity() {
  const host = $("capacityWidget");
  if (!host) return;
  host.classList.add("p31-capacity");
  if (!host.querySelector(".p31-cap-label"))
    host.insertAdjacentHTML(
      "afterbegin",
      '<span class="p31-cap-label">Исполнители</span>',
    );
  const n = host.querySelector("[data-ready]");
  if (n && n.parentElement.lastChild?.nodeType === 3)
    n.parentElement.lastChild.textContent = " доступны";
  const no = host.querySelector("[data-notready]");
  if (no && no.parentElement.lastChild?.nodeType === 3)
    no.parentElement.lastChild.textContent = " недоступны";
  host.setAttribute("role", "button");
  host.tabIndex = 0;
  host.setAttribute("aria-label", "Доступность исполнителей");
}
function p31CapacityOpen() {
  const people = capacityPeople,
    ready = people.filter((p) => p.state === "ready").length;
  v230Open(
    "capacity",
    "Исполнители",
    `${ready} доступны · ${people.length - ready} недоступны`,
    `<p class="hint">Доступность — возможность получить предложение, а не статус присутствия. Менеджер не меняет эти данные.</p><input id="p31ExecutorSearch" type="search" placeholder="Имя или специализация"><div id="p31ExecutorList" class="v230-section"></div>`,
  );
  const draw = () => {
    const q = $("p31ExecutorSearch").value.toLowerCase();
    $("p31ExecutorList").innerHTML =
      people
        .filter((p) => JSON.stringify(p).toLowerCase().includes(q))
        .map((p) => {
          const n = rows.filter(
            (r) => isMine(r) && r.executor === p.name && r.status !== "closed",
          ).length;
          return `<div class="p31-person"><div class="v230-avatar">${esc(p.name.slice(0, 1))}</div><div><b>${esc(p.name)}</b><small>${esc(p.specialization || p.specialty || p.category || "Специализация не указана")}</small><small>Ваших активных заказов: ${n}</small></div><span class="${p.state === "ready" ? "p31-available" : "p31-unavailable"}">${p.state === "ready" ? "Доступен" : "Недоступен"}</span></div>`;
        })
        .join("") || v230Empty("Исполнители не найдены");
  };
  $("p31ExecutorSearch").oninput = draw;
  draw();
}
const p31OldMetrics = refreshMetrics;
function p31Metrics() {
  const old = { page, filter, search, view: views.tasks };
  let q = [];
  try {
    page = "tasks";
    filter = "all";
    search = "";
    views.tasks = "list";
    q = queueItems();
  } finally {
    page = old.page;
    filter = old.filter;
    search = old.search;
    views.tasks = old.view;
  }
  const own = rows.filter((r) => isMine(r) && r.status !== "closed");
  const vals = {
    verify: own.filter((r) => r.status === "verify").length,
    review: own.filter((r) => r.status === "review").length,
    unread: own.reduce(
      (n, r) => n + unreadRole(r, "customer") + unreadRole(r, "executor"),
      0,
    ),
    deadline: own.filter((r) => deadlineState(r)).length,
  };
  for (const [k, v] of Object.entries(vals)) {
    const b = document.querySelector(`[data-metric="${k}"]`);
    if (b) {
      b.querySelector("strong").textContent = v;
      if (k === "unread")
        b.querySelector("span").textContent = "Новые сообщения";
    }
  }
  const badge = document.querySelector('[data-nav="tasks"] .n');
  if (badge) badge.textContent = q.length;
  return q.length;
}
refreshMetrics = function () {
  p31OldMetrics();
  p31Metrics();
};
const p31OldUnread = refreshNextUnread;
refreshNextUnread = function () {
  p31OldUnread();
  const n = unreadTargets().length;
  for (const b of document.querySelectorAll("[data-next-unread]")) {
    b.classList.add("p31-compact-unread");
    b.title = n
      ? "Открыть следующий непрочитанный чат"
      : "Нет непрочитанных чатов";
    b.setAttribute("aria-label", `${b.title} · ${n}`);
    b.innerHTML = `${v230Svg("chat")}<span class="p31-unread-text">Непрочитанные</span><b class="p31-count">${n}</b>${v230Svg("next")}`;
  }
};
function p31Quickbar() {
  const head = document.querySelector(".panelHead");
  if (!head) return;
  head.querySelector(".p31-quickbar")?.remove();
  if (!["apps", "orders"].includes(page)) return;
  const f = p31Quick[page];
  if (page === "apps" && filter === "new" && f.size) f.clear();
  if (page === "apps" && filter === "new") return;
  head.insertAdjacentHTML(
    "beforeend",
    `<div class="p31-quickbar">${[
      ["unread", "Непрочитанные", "chat"],
      ["today", "Срок сегодня", "clock"],
      ["overdue", "Просроченные", "alert"],
      ["pin", "Закреплённые", "pin"],
    ]
      .map(
        ([k, t, i]) =>
          `<button type="button" class="p31-chip ${f.has(k) ? "active" : ""}" data-p31="quick" data-value="${k}" aria-pressed="${f.has(k)}">${v230Svg(i)}${t}</button>`,
      )
      .join(
        "",
      )}${p31Btn("saved", "Сохранённые фильтры", "bookmark")}${f.size ? `<button type="button" class="p31-chip" data-p31="clearQuick">Сбросить</button>` : ""}</div>`,
  );
}
function p31SavedOpen() {
  const f = p31Quick[page] || new Set(),
    mode = page;
  v230Open(
    "saved",
    "Сохранённые фильтры",
    "Личные настройки списков",
    `<form id="p31SaveFilter" class="v230-form"><label>Название текущего набора<input id="p31FilterName" maxlength="60" required placeholder="Например, срочные заказы"></label><p class="hint">Сохраняются текущая вкладка, фильтры, поиск и сортировка.</p><button class="primary" type="submit">Сохранить текущий набор</button></form><div class="v230-section">${p31Saved.length ? p31Saved.map((x, i) => `<div class="p31-person"><button class="v230-menu" data-p31="applySaved" data-value="${i}"><span><strong>${esc(x.name)}</strong><small>${x.page === "orders" ? "Заказы" : "Заявки"} · ${x.q.length} фильтров</small></span>${v230Svg("next")}</button>${p31Btn("removeSaved", "Удалить набор", "close", String(i))}</div>`).join("") : v230Empty("Нет сохранённых наборов")}</div>`,
  );
  $("p31SaveFilter").onsubmit = (e) => {
    e.preventDefault();
    const name = $("p31FilterName").value.trim();
    if (!name) return;
    p31Saved.push({
      name,
      page: mode,
      filter,
      search,
      sort: boardSort,
      q: [...f],
    });
    p31Write("filters", p31Saved);
    p31SavedOpen();
    toast("Набор сохранён");
  };
}
function p31ApplySaved(i) {
  const x = p31Saved[i];
  if (!x) return;
  v230Close();
  page = x.page;
  filter = x.filter;
  boardFilters[page] = listFilters[page] = filter;
  search = x.search;
  $("search").value = search;
  boardSort = x.sort;
  p31Quick[page] = new Set(x.q);
  selected = null;
  tab = "overview";
  mobileDetail = false;
  listOffset = 0;
  render();
}
function p31MarkCards() {
  for (const b of $("list").querySelectorAll("[data-row]")) {
    const r = v230Row(b.dataset.row);
    if (!isMine(r) || r.status === "closed") continue;
    const heading = b.querySelector("h3") || b.querySelector("b");
    if (p31Pins.has(r.id) && heading && !heading.querySelector(".p31-pin-mark"))
      heading.insertAdjacentHTML(
        "beforeend",
        `<span class="p31-pin-mark" title="Закреплено">${v230Svg("pin")}</span>`,
      );
    const parent = b.closest(".board-card,.record");
    if (parent && !parent.querySelector('[data-p31="cardMenu"]')) {
      parent.classList.add("p31-has-menu");
      parent.insertAdjacentHTML(
        "beforeend",
        p31Btn(
          "cardMenu",
          "Дополнительные действия",
          "more",
          r.id,
          "p31-row-menu",
        ),
      );
    }
  }
}
function p31Detail() {
  const r = get();
  if (!r || !isMine(r) || tab === "chat" || r.status === "closed") return;
  const d = $("detail");
  if (d.querySelector(".p31-owner")) return;
  const team = d.querySelector(".team226,.team-panel");
  if (!team) return;
  const replacement = document.createElement("div");
  replacement.className = "p31-owner";
  replacement.innerHTML = `${v230Svg("user")}<span>Ответственный: ${esc(managerName(r.managerId))}${p31Pins.has(r.id) ? " · Закреплено" : ""}</span>${p31Btn("cardMenu", "Дополнительные действия", "more", r.id)}`;
  team.replaceWith(replacement);
  if (mobileDetail) p31Remember(r);
}
function p31CardMenu(id) {
  const r = v230Row(id);
  if (!isMine(r) || r.status === "closed") return toast("Запись недоступна");
  v230Open(
    "cardMenu",
    "Действия",
    `${r.id} · ${r.title}`,
    `<div class="v230-section p31-menu-actions">${v230Menu("goto", "Открыть карточку", "", "file", id)}${v230Menu("p31Pin", p31Pins.has(id) ? "Открепить" : "Закрепить", "Личный быстрый доступ", "pin", id)}${v230Menu("p31Transfer", "Передать коллеге", "", "transfer", id)}${v230Menu("p31History", "История назначений", "", "history", id)}${v230Menu("p31AdminOrder", "Связаться с администратором", "Прикрепить этот заказ к сообщению", "chat", id)}${v230Menu("p31Reminder", "Напоминание", "Не изменяет статус и сроки", "clock", id)}${v230Menu("p31Copy", "Скопировать номер", "", "copy", id)}${r.kind === "app" && ["quote", "wait"].includes(r.status) && !r.paymentStages?.some((s) => s.paid) ? v230Menu("closeApp", "Закрыть неоплаченную заявку", "", "close", id) : ""}</div>`,
  );
}
function p31History(id) {
  const r = v230Row(id);
  if (!isMine(r)) return;
  v230Open(
    "history",
    "История назначений",
    `${r.id} · ${r.title}`,
    r.teamAudit?.length
      ? `<div class="v230-section">${[...r.teamAudit]
          .reverse()
          .map(
            (x) =>
              `<div class="p31-person"><div>${v230Svg("history")}</div><div><b>${esc(x.text)}</b><small>${esc(managerName(x.actor))} · ${esc(x.time)}</small></div></div>`,
          )
          .join("")}</div>`
      : v230Empty(
          "История назначений пуста",
          "Текущий ответственный: " + managerName(r.managerId),
        ),
    v230Btn("goto", "Открыть заказ", "file", id),
  );
}
async function p31Copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Скопировано");
  } catch {
    const t = document.createElement("textarea");
    t.value = text;
    (v230Dialog.open ? v230Dialog : document.body).append(t);
    t.select();
    const ok = document.execCommand("copy");
    t.remove();
    toast(ok ? "Скопировано" : "Не удалось скопировать");
  }
}
function p31RecentOpen() {
  const rs = p31Recent.map(v230Row).filter(isMine);
  v230Open(
    "recent",
    "Недавно открытые",
    "Только ваши доступные записи",
    rs.length
      ? `<div class="v230-section">${rs.map((r) => v230Menu("goto", r.id + " · " + r.title, info[r.status][0], "file", r.id)).join("")}</div>`
      : v230Empty("Нет недавно открытых заказов"),
  );
}
function p31RemindersOpen() {
  const rs = p31Reminders.filter((x) => isMine(v230Row(x.row)));
  v230Open(
    "reminders",
    "Напоминания",
    "Не заменяют очередь задач",
    rs.length
      ? rs
          .map(
            (x) =>
              `<div class="p31-reminder"><span><b>${esc(x.row)} · ${esc(x.text)}</b><small>${new Date(x.due).toLocaleString("ru-RU")} · ${x.notified ? "Напоминание отправлено" : "Ожидает"}</small></span>${p31Btn("snooze", "Отложить на 2 часа", "clock", x.id)}${p31Btn("removeReminder", "Удалить напоминание", "close", x.id)}</div>`,
          )
          .join("")
      : v230Empty("Нет напоминаний", "Добавьте напоминание из меню заказа."),
  );
}
function p31AdminCapture() {
  const t = $("p31AdminText");
  if (t) p31AdminDraft = t.value;
}
function p31Attachment(id, remove = false) {
  const r = v230Row(id);
  return `<div class="p31-attachment">${v230Svg("file")}<span><b>${esc(id)}${isMine(r) ? " · " + esc(r.title) : " · Доступ прекращён"}</b><small>Карточка заказа</small></span>${remove ? p31Btn("adminRemoveOrder", "Убрать заказ", "close") : isMine(r) ? p31Btn("adminGoto", "Открыть заказ", "next", id) : ""}</div>`;
}
function p31FileAttachment(f, remove = false) {
  return `<div class="p31-attachment">${v230Svg("clip")}<span><b>${esc(f.name)}</b><small>${Math.max(1, Math.round(f.size / 1024))} КБ</small></span>${remove ? p31Btn("adminRemoveFile", "Убрать файл", "close", f.id) : p31Btn("adminDownload", "Скачать файл", "file", f.id)}</div>`;
}
const p31OldOpen = v230Open;
v230Open = function (mode, ...args) {
  if (v230Mode === "adminChat") p31AdminCapture();
  v230Dialog.classList.toggle("p31-admin-dialog", mode === "adminChat");
  return p31OldOpen(mode, ...args);
};
function p31AdminPicker() {
  p31AdminCapture();
  v230Open(
    "adminPick",
    "Прикрепить заказ",
    "Только закреплённые за вами объекты",
    `<div class="p31-admin-picker"><input id="p31AdminOrderSearch" type="search" placeholder="Номер или название"><div id="p31AdminOrderList" class="p31-order-pick-list"></div></div>`,
    `<button type="button" class="secondary p31-back-btn" data-v230="p31Admin">${v230Svg("chat")}<span>Назад к переписке</span></button>`,
  );
  const draw = () => {
    const q = $("p31AdminOrderSearch").value.toLowerCase();
    const list = v230Mine().filter((r) =>
      (r.id + " " + r.title).toLowerCase().includes(q),
    );
    $("p31AdminOrderList").innerHTML = list.length
      ? list
          .map(
            (r) =>
              `<div class="p31-order-pick"><div class="p31-order-pick-title">${v230Svg("file")}<span><b>${esc(r.id)} · ${esc(r.title)}</b><small>${esc(info[r.status][0])}</small></span></div><button type="button" class="secondary" data-v230="p31AttachOrder" data-value="${esc(r.id)}">Прикрепить</button></div>`,
          )
          .join("")
      : `<div class="p31-admin-picker-empty">Заказы не найдены</div>`;
  };
  $("p31AdminOrderSearch").oninput = draw;
  draw();
}
v230Profile = p31Profile;
function p31Macros() {
  v230Open(
    "macros",
    "Макросы сообщений",
    "Выберите контекст для просмотра и редактирования",
    `<div class="v230-section">${["customer", "executor"]
      .map((role) => {
        const r = v230Mine().find((r) => roleName(r, role));
        return r
          ? v230Menu(
              "p31MacroContext",
              roleTitle(role),
              "Открыть редактор в рабочем чате",
              "zap",
              r.id + "|" + role,
            )
          : "";
      })
      .join(
        "",
      )}</div><p class="hint">Макрос вставляется в черновик, не отправляется автоматически.</p>`,
  );
}
function p31TransferOpen(id) {
  const r = v230Row(id);
  if (!isMine(r)) return toast("Доступ изменился");
  v230Close();
  if (selected !== id || tab === "chat") {
    v230Go(r);
  }
  openTransfer(r);
  if (!$("teamDialog").open) return;
  const sel = $("teamTo");
  sel.style.display = "none";
  sel.required = false;
  $("teamForm").querySelector(".p31-transfer-pick")?.remove();
  $("teamForm").querySelector(".p31-transfer-warning")?.remove();
  sel.insertAdjacentHTML(
    "afterend",
    `<div class="p31-transfer-pick">${Object.entries(managers)
      .filter(([id]) => id !== managerId)
      .map(
        ([id, name], i) =>
          `<label><input type="radio" name="p31Recipient" value="${esc(id)}" ${i === 0 ? "checked" : ""}><span><b>${esc(name)}</b><small>${rows.filter((r) => r.managerId === id && r.status !== "closed" && r.kind === "order").length} активных заказов · ${rows.filter((r) => r.managerId === id && inApps(r) && r.status !== "closed").length} заявок</small></span></label>`,
      )
      .join("")}</div>`,
  );
  const pick = $("teamForm").querySelector(".p31-transfer-pick");
  pick.onchange = (e) => {
    if (e.target.name === "p31Recipient") sel.value = e.target.value;
  };
  $("teamForm")
    .querySelector(".actions")
    .insertAdjacentHTML(
      "beforebegin",
      '<div class="p31-transfer-warning">После подтверждения вы потеряете доступ к заказу. Все этапы, документы, переписка и финансовая история останутся без изменений.</div>',
    );
}
const p31BaseTransfer = openTransfer; // direct legacy controls remain available, including chat tools
// Compact the existing transfer form consistently, also when invoked through its legacy action.
const p31BaseRenderDetail = renderDetail;
renderDetail = function () {
  p31BaseRenderDetail();
  p31Detail();
};
const p31BaseRender = render;
render = function () {
  if (page === "apps" && filter === "new") p31Quick.apps.clear();
  p31BaseRender();
  $("main").classList.add("p31-main");
  $("main").classList.toggle("p31-finance", page === "finance");
  p31Header();
  p31Capacity();
  p31Quickbar();
  p31MarkCards();
  p31Detail();
  p31Metrics();
  refreshNextUnread();
  const input = $("search");
  input.classList.toggle(
    "p31-search-hidden",
    page === "tasks" &&
      matchMedia("(max-width:767px)").matches &&
      !p31SearchExpanded &&
      !search,
  );
  const head = document.querySelector(".panelHead");
  if (head) {
    head.querySelector(".p31-queue-search")?.remove();
    if (page === "tasks" && matchMedia("(max-width:767px)").matches) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "p31-iconbtn p31-queue-search";
      b.style.display = "inline-flex";
      b.dataset.p31 = "toggleSearch";
      b.title = "Поиск в задачах";
      b.setAttribute("aria-label", "Поиск в задачах");
      b.innerHTML = v230Svg("search");
      const filters = $("filters");
      filters.style.flex = "1";
      let wrap = filters.parentElement;
      if (!wrap.classList.contains("p31-filter-line")) {
        wrap = document.createElement("div");
        wrap.className = "p31-filter-line";
        filters.before(wrap);
        wrap.append(filters);
      }
      wrap.append(b);
    }
  }
};
// Mobile board can repaint asynchronously after render, e.g. after changing stage/sort.
let p31PaintPending = false;
new MutationObserver(() => {
  if (p31PaintPending) return;
  p31PaintPending = true;
  requestAnimationFrame(() => {
    p31PaintPending = false;
    p31MarkCards();
  });
}).observe($("list"), { childList: true, subtree: true });
window.ManagerWorkspaceQuery = (panel) => ({
  quick: [...(p31Quick[panel] || [])].join(","),
  pinned: [...p31Pins].join(","),
});
const p31OldGo = v230Go;
v230Go = function (r, ...args) {
  if (isMine(r)) {
    p31Remember(r);
    if (
      p31Quick[inApps(r) ? "apps" : "orders"]?.size &&
      ![...p31Quick[inApps(r) ? "apps" : "orders"]].every((k) =>
        p31Matches(r, k),
      )
    )
      p31Quick[inApps(r) ? "apps" : "orders"].clear();
  }
  return p31OldGo(r, ...args);
};
function p31OpenRecentContext(id) {
  const [rid, role] = id.split("|"),
    r = v230Row(rid);
  if (!isMine(r) || !roleName(r, role)) return;
  v230Go(r, role);
  if (get() === r && typeof window.openManagerChatTemplates === "function")
    window.openManagerChatTemplates(r, role);
}
function p31Handle(a, v) {
  switch (a) {
    case "admin":
    case "p31Admin":
      p31AdminOpen();
      break;
    case "p31AdminOrder":
      p31AdminOpen(v);
      break;
    case "adminPick":
      p31AdminPicker();
      break;
    case "p31AttachOrder":
      p31AdminOpen(v);
      break;
    case "adminRemoveOrder":
      p31AdminCapture();
      p31AdminOrder = "";
      p31AdminOpen();
      break;
    case "adminFile":
      $("p31AdminFileInput")?.click();
      break;
    case "adminRemoveFile":
      p31AdminCapture();
      p31AdminFiles = p31AdminFiles.filter((f) => f.id !== v);
      p31AdminOpen();
      break;
    case "adminDownload":
      void workspaceDownload(v);
      break;
    case "adminGoto":
      v230Go(v230Row(v));
      break;
    case "adminReply":
      workspaceReplyTo = v;
      workspaceMessageKey = "";
      void p31AdminOpen();
      break;
    case "adminCancelReply":
      workspaceReplyTo = "";
      workspaceMessageKey = "";
      void p31AdminOpen();
      break;
    case "adminIssues":
      v230IssuesDraw();
      break;
    case "cardMenu":
      p31CardMenu(v);
      break;
    case "p31Pin":
      p31Pin(v230Row(v));
      break;
    case "p31Transfer":
      p31TransferOpen(v);
      break;
    case "p31History":
      p31History(v);
      break;
    case "p31Copy":
      if (isMine(v230Row(v))) void p31Copy(v);
      break;
    case "p31Reminder":
      p31ReminderOpen(v);
      break;
    case "p31Reminders":
      p31RemindersOpen();
      break;
    case "snooze":
      void workspaceReminderAction(v, "PUT");
      break;
    case "removeReminder":
      void workspaceReminderAction(v, "DELETE");
      break;
    case "p31Recent":
      p31RecentOpen();
      break;
    case "p31Shifts":
      void managerShiftsOpen();
      break;
    case "p31ShiftAction":
      void managerShiftAction(v);
      break;
    case "p31Handoffs":
      void managerHandoffsOpen();
      break;
    case "p31HandoffCreate":
      managerHandoffCreate();
      break;
    case "p31HandoffAccept":
      void managerHandoffAccept(v);
      break;
    case "p31HandoffConfirm":
      void managerHandoffConfirm();
      break;
    case "p31HandoffCancel":
      managerHandoffCancelOpen(v);
      break;
    case "p31Roles":
      p31Roles();
      break;
    case "p31Macros":
      p31Macros();
      break;
    case "p31MacroContext":
      p31OpenRecentContext(v);
      break;
    case "quick": {
      const f = p31Quick[page];
      if (f) {
        f.has(v) ? f.delete(v) : f.add(v);
        selected = null;
        listOffset = 0;
        render();
      }
      break;
    }
    case "clearQuick":
      p31Quick[page]?.clear();
      render();
      break;
    case "saved":
      p31SavedOpen();
      break;
    case "applySaved":
      p31ApplySaved(+v);
      break;
    case "removeSaved":
      p31Saved.splice(+v, 1);
      p31Write("filters", p31Saved);
      p31SavedOpen();
      break;
    case "toggleSearch":
      p31SearchExpanded = !p31SearchExpanded;
      $("search").classList.toggle(
        "p31-search-hidden",
        !p31SearchExpanded && !search,
      );
      if (p31SearchExpanded) $("search").focus();
      break;
  }
}
document.addEventListener(
  "click",
  (e) => {
    const el = e.target.closest(
      '[data-p31], [data-v230^="p31"], #capacityWidget',
    );
    if (el) {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (el.id === "capacityWidget") p31CapacityOpen();
      else p31Handle(el.dataset.p31 || el.dataset.v230, el.dataset.value || "");
      return;
    }
    const notice = e.target.closest('[data-v230="notice"]');
    if (
      notice &&
      v230Notices.find((n) => n.id === notice.dataset.value)?.adminChat
    ) {
      e.preventDefault();
      e.stopImmediatePropagation();
      p31AdminOpen();
      return;
    }
    const b = e.target.closest(
      "[data-row],[data-quick-row],[data-next-row],#back",
    );
    if (b) {
      const id = b.dataset.row || b.dataset.quickRow || b.dataset.nextRow;
      if (id) {
        p31Remember(v230Row(id));
        if (!mobileDetail) p31Scroll.set(p31Key(), window.scrollY);
      } else if (b.id === "back") {
        const y = p31Scroll.get(p31Key());
        if (y !== undefined) requestAnimationFrame(() => window.scrollTo(0, y));
      }
    }
  },
  true,
);
document.addEventListener(
  "keydown",
  (e) => {
    if (e.target.id === "capacityWidget" && ["Enter", " "].includes(e.key)) {
      e.preventDefault();
      e.stopPropagation();
      p31CapacityOpen();
    }
  },
  true,
);
v230Dialog.addEventListener("close", () => {
  p31AdminCapture();
  v230Dialog.classList.remove("p31-admin-dialog");
});
setInterval(p31Tick, 15000);
// Keep old visual hierarchy; the only new entry point in the header is internal communication.

async function workspaceRefresh() {
  if (!serverConnected || workspaceLoading || document.hidden) return;
  workspaceLoading = true;
  try {
    workspaceState = await workspaceRequest();
    v230Notices = workspaceState.notices;
    v230Issues = workspaceState.issues || [];
    v230Reconcile = new Set(workspaceState.reconcile || []);
    p31Reminders = workspaceState.reminders;
    p31AdminUnread = workspaceState.adminUnread;
    capacityPeople.splice(
      0,
      capacityPeople.length,
      ...workspaceState.executors,
    );
    if (!workspaceInitialized) {
      const preferences = workspaceState.preferences;
      p31Pins = new Set(preferences.pins || []);
      p31Saved = preferences.filters || [];
      p31Recent = preferences.recent || [];
      workspaceApplyTheme(preferences.theme || "system");
      workspaceInitialized = true;
      render();
    }
    v230Offline = false;
    v230Header();
    p31Header();
    if (v230Mode === "adminChat" && v230Dialog.open && !workspaceSending) {
      await workspaceLoadMessages();
      workspaceDrawMessages();
    }
  } catch (error) {
    v230Offline = true;
    if (error.status === 401 || error.status === 403) {
      p31Messages = [];
      v230Notices = [];
      v230Close();
    }
  } finally {
    workspaceLoading = false;
  }
}
function p31Tick() {
  void workspaceRefresh();
}
async function workspaceMarkRead(ids) {
  try {
    await workspaceRequest("/read", { method: "POST", body: { ids } });
    v230Notices.forEach((n) => {
      if (ids.includes(n.id)) n.read = true;
    });
    v230Header();
  } catch (error) {
    workspaceError(error);
  }
}
function workspaceApplyTheme(theme) {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.v230Theme;
  else root.dataset.v230Theme = theme;
  for (const name of ["--bg", "--surface", "--ink", "--sub", "--blue"])
    root.style.removeProperty(name);
  document.body.style.removeProperty("background");
  root.style.removeProperty("background");
}
function v230Theme() {
  v230Open(
    "theme",
    "Оформление",
    "Тема интерфейса",
    `<div class="v230-section">${[
      ["system", "Как на устройстве"],
      ["light", "Светлая"],
      ["dark", "Тёмная"],
    ]
      .map(([value, label]) =>
        v230Menu("setTheme", label, "", "settings", value),
      )
      .join("")}</div>`,
  );
}
function p31Profile() {
  const count = v230Mine();
  v230Open(
    "profile",
    "Рабочий профиль",
    "Менеджер",
    `<div class="v230-profile"><div class="v230-avatar">${esc(managerName(managerId).slice(0, 1))}</div><div><b>${esc(managerName(managerId))}</b><small>Доступ активен</small></div></div><div class="v230-kpis"><div><strong>${count.filter((r) => r.kind === "order").length}</strong><small>Заказы</small></div><div><strong>${count.filter(inApps).length}</strong><small>Заявки в работе</small></div><div><strong>${p31Metrics()}</strong><small>Задачи</small></div></div><div class="v230-section">${managerShiftsEnabled ? v230Menu("p31Shifts", "Мои смены", "График и рабочий статус", "clock") : ""}${v230Menu("drafts", "Черновики", "Формы и сообщения", "file")}${v230Menu("p31Recent", "Недавно открытые", "", "history")}${v230Menu("p31Macros", "Макросы сообщений", "", "zap")}${v230Menu("p31Handoffs", "Передача заявок", "Объекты и открытые задачи", "transfer")}${v230Menu("transfers", "Передачи заказов", "История и массовая передача", "transfer")}${v230Menu("p31Reminders", "Напоминания", "", "clock")}${v230Menu("p31Admin", "Администрация", "Внутренняя переписка", "chat")}${v230Menu("assignments", "Новые назначения", "", "inbox")}</div><div class="v230-section">${v230Menu("notices", "Уведомления", "", "bell")}${v230Menu("theme", "Оформление", "", "settings")}${v230Menu("permissions", "Мои полномочия", "", "shield")}${v230Menu("p31Roles", "Сменить роль", "Через меню бота", "user")}${workspaceState.canReply ? v230Menu("staffInbox", "Обращения менеджеров", "", "chat") : ""}</div><small>Manager V2.30.2</small>`,
  );
}
function v230Permissions() {
  v230Open(
    "permissions",
    "Мои полномочия",
    "Менеджер",
    `<p>Свободные заявки и свои закреплённые заказы. Проверка платежей, выплаты и возвраты, передача заказов другим менеджерам.</p><p>Доступ к каждой операции проверяется сервером.</p>`,
  );
}
function p31Roles() {
  v230Open(
    "roles",
    "Смена роли",
    "Меню Telegram-бота",
    "<p>Закройте панель и нажмите «Сменить роль» в боте. Для работы в этой панели необходим доступ менеджера.</p>",
    v230Btn("closeAppWindow", "Открыть бот", "user"),
  );
}
async function v230Search() {
  v230Open(
    "search",
    "Поиск по CRM",
    "Доступные заявки и заказы",
    '<input id="v230Search" type="search" placeholder="Номер, название, заказчик"><div id="v230SearchResults"></div>',
  );
  let sequence = 0,
    timer;
  const input = $("v230Search");
  input.oninput = () => {
    clearTimeout(timer);
    const query = input.value.trim(),
      revision = ++sequence;
    if (!query) {
      $("v230SearchResults").textContent = "Введите поисковый запрос";
      return;
    }
    timer = setTimeout(async () => {
      try {
        const results = await Promise.all(
          ["apps", "orders"].map((panel) =>
            serverApi.listRequests({
              panel,
              search: query,
              filter: "all",
              limit: 50,
            }),
          ),
        );
        if (revision !== sequence || v230Mode !== "search") return;
        const matches = [
          ...new Map(
            results
              .flatMap((result) => result.rows)
              .map((row) => [row.id, row]),
          ).values(),
        ];
        for (const row of matches) {
          if (!v230Row(row.id)) rows.push(row);
        }
        const q = query.toLocaleLowerCase("ru");
        const issueHits = v230Issues
          .filter((issue) =>
            (issue.title + " " + issue.id).toLocaleLowerCase("ru").includes(q),
          )
          .slice(0, 10);
        const cards = [
          ...matches.map((r) =>
            v230Menu(
              "goto",
              `${r.displayId || r.id} · ${r.title}`,
              info[r.status]?.[0] || r.status,
              "file",
              r.id,
            ),
          ),
          ...issueHits.map((issue) =>
            v230Menu("issue", issue.title, issue.id, "chat", issue.id),
          ),
        ];
        $("v230SearchResults").innerHTML = cards.length
          ? `<div class="v230-section">${cards.slice(0, 40).join("")}</div>`
          : v230Empty("Ничего не найдено");
      } catch (error) {
        workspaceError(error);
      }
    }, 250);
  };
  input.focus();
}
async function v230TransfersDraw() {
  const records = await workspaceRequest("/transfers").catch((error) => {
    workspaceError(error);
    return { transfers: [] };
  });
  v230Open(
    "transfers",
    "Передачи заказов",
    "История назначений",
    records.transfers.length
      ? records.transfers
          .map(
            (t) =>
              `<div class="v230-note"><b>${esc(t.title)}</b><p>${esc(t.from)} → ${esc(t.to)}</p><p>${esc(t.reason)}</p><small>${esc(t.time)}</small></div>`,
          )
          .join("")
      : v230Empty("Передач пока нет"),
    v230Btn("bulk", "Передать несколько заказов", "transfer") + v230Btn("p31Handoffs", "Передача заявок", "transfer"),
  );
}
function v230Bulk() {
  v230Open(
    "bulk",
    "Передать несколько заказов",
    "Каждая передача подтверждается сервером",
    `<form id="workspaceBulk" class="v230-form"><div class="v230-choices">${v230Mine()
      .filter((r) => !v230Reconcile.has(r.id))
      .map(
        (r) =>
          `<label class="v230-choice"><input type="checkbox" name="order" value="${esc(r.id)}"><span>${esc(r.displayId || r.id)} · ${esc(r.title)}</span></label>`,
      )
      .join(
        "",
      )}</div><label>Новый ответственный<select id="workspaceRecipient" required><option value="">Выберите менеджера</option>${v230Recipients()}</select></label><label>Причина<textarea id="workspaceReason" required maxlength="500"></textarea></label><p>После передачи доступ к выбранным заказам будет прекращён.</p></form>`,
    `<button type="submit" form="workspaceBulk" class="primary">Передать выбранные</button>`,
  );
  $("workspaceBulk").onsubmit = async (event) => {
    event.preventDefault();
    const ids = [...event.target.querySelectorAll("input:checked")].map(
      (e) => e.value,
    );
    const recipient = $("workspaceRecipient").value,
      reason = $("workspaceReason").value.trim();
    if (!ids.length || !reason)
      return toast("Выберите заказы и укажите причину");
    const submit = v230Dialog.querySelector("[type=submit]");
    submit.disabled = true;
    const done = [],
      failed = [];
    for (const id of ids) {
      try {
        await ensureManagerRowHydrated(id);
        const row = v230Row(id);
        if (
          row &&
          (await runServerCommand(row, "request.transfer", {
            managerId: recipient,
            reason,
          }))
        )
          done.push(id);
        else failed.push(id);
      } catch (error) {
        failed.push(id);
      }
    }
    v230Open(
      "bulkResult",
      "Результат передачи",
      `Передано ${done.length} из ${ids.length}`,
      failed.length
        ? `<p>Остались у вас или требуют проверки</p><p>${failed.map(esc).join(", ")}</p>`
        : "<p>Все выбранные заказы переданы.</p>",
    );
  };
}
function v230CloseApp(id) {
  const row = v230Row(id);
  if (!isMine(row)) return;
  v230Open(
    "closeApp",
    "Закрыть неоплаченную заявку",
    row.title,
    `<form class="v230-form" id="workspaceClose"><label>Причина<select id="workspaceCloseReason" required><option value="">Выберите причину</option>${(window.managerCloseReasons?.length ? window.managerCloseReasons : ["Не устроила стоимость", "Не подошли сроки", "Заказчик перестал отвечать", "Не найден исполнитель", "Заказчик отказался", "Другое"]).map((x) => `<option>${esc(x)}</option>`).join("")}</select></label><label>Комментарий<textarea id="workspaceCloseComment" maxlength="500"></textarea></label></form>`,
    `<button class="danger" type="submit" form="workspaceClose">Закрыть заявку</button>`,
  );
  $("workspaceClose").onsubmit = async (event) => {
    event.preventDefault();
    const reason = $("workspaceCloseReason").value,
      comment = $("workspaceCloseComment").value.trim();
    if (reason === "Другое" && !comment) return toast("Укажите комментарий");
    await ensureManagerRowHydrated(id);
    await runServerCommand(
      v230Row(id),
      "order.cancel",
      {
        reason: reason + (comment ? " · " + comment : ""),
        closeReason: reason,
        closeComment: comment,
      },
      v230Close,
    );
  };
}
function p31ReminderOpen(id) {
  const row = v230Row(id);
  if (!isMine(row)) return;
  v230Open(
    "reminder",
    "Напоминание",
    row.title,
    `<form id="workspaceReminder" class="v230-form"><label>Когда напомнить<select id="workspaceWhen"><option value="30">Через 30 минут</option><option value="120">Через 2 часа</option><option value="1440">Через сутки</option></select></label><label>Комментарий<input id="workspaceReminderText" maxlength="200" placeholder="Вернуться к заказу"></label><p class="hint">Появится в уведомлениях панели. Сохраняется после закрытия приложения.</p></form>`,
    `<button class="primary" type="submit" form="workspaceReminder">Сохранить</button>`,
  );
  $("workspaceReminder").onsubmit = async (event) => {
    event.preventDefault();
    try {
      await workspaceRequest("/reminders", {
        method: "POST",
        body: {
          row: id,
          text: $("workspaceReminderText").value.trim() || "Вернуться к заказу",
          due: Date.now() + Number($("workspaceWhen").value) * 60000,
        },
      });
      v230Close();
      await workspaceRefresh();
      toast("Напоминание сохранено");
    } catch (error) {
      workspaceError(error);
    }
  };
}
async function workspaceReminderAction(id, method) {
  try {
    await workspaceRequest("/reminders/" + id, {
      method,
      body: method === "PUT" ? { due: Date.now() + 7200000 } : undefined,
    });
    await workspaceRefresh();
    p31RemindersOpen();
  } catch (error) {
    workspaceError(error);
  }
}
async function workspaceLoadMessages() {
  const result = await workspaceRequest("/messages");
  p31Messages = result.messages;
  const ids = p31Messages.filter((m) => !m.mine && !m.read).map((m) => m.id);
  if (ids.length)
    await workspaceRequest("/messages/read", { method: "POST", body: { ids } });
  p31AdminUnread = 0;
  p31HeaderBadge();
}
function workspaceDrawMessages() {
  const host = $("workspaceMessages");
  if (!host) return;
  const nearEnd = host.scrollHeight - host.scrollTop - host.clientHeight < 90;
  const markup = p31Messages
    .map(
      (m) =>
        `<div class="p31-bubble ${m.mine ? "mine" : ""}"><small>${esc(m.who)}</small>${m.reply_to ? `<blockquote>${esc(p31Messages.find(x => x.id === m.reply_to)?.text || "Сообщение")}</blockquote>` : ""}${esc(m.text)}${m.order ? p31Attachment(m.order) : ""}${m.files.map((f) => p31FileAttachment(f)).join("")}<time>${esc(new Date(m.time).toLocaleString("ru-RU"))}</time>${p31Btn("adminReply", "Ответить", "chat", m.id)}</div>`,
    )
    .join("");
  if (host.innerHTML !== markup) {
    host.innerHTML = markup;
    if (nearEnd) host.scrollTop = host.scrollHeight;
  }
}
async function p31AdminOpen(id = "") {
  p31AdminCapture();
  if (id && isMine(v230Row(id))) p31AdminOrder = id;
  if (p31AdminOrder && !isMine(v230Row(p31AdminOrder))) p31AdminOrder = "";
  v230Open(
    "adminChat",
    "Администрация",
    "Внутренняя рабочая переписка",
    '<div class="p31-admin-intro">Переписка менеджера с администрацией</div><div id="workspaceMessages" class="workspace-messages"></div>',
    `<form class="p31-compose" id="p31AdminForm"><div class="p31-attachment-list">${workspaceReplyTo ? `<div class="p31-attachment"><span>Ответ: ${esc(p31Messages.find(m => m.id === workspaceReplyTo)?.text || "Вложение")}</span>${p31Btn("adminCancelReply", "Отменить ответ", "close")}</div>` : ""}${p31AdminOrder ? p31Attachment(p31AdminOrder, true) : ""}${p31AdminFiles.map((f) => p31FileAttachment(f, true)).join("")}</div><textarea id="p31AdminText" rows="2" maxlength="4000" placeholder="Написать администратору…">${esc(p31AdminDraft)}</textarea><div class="p31-compose-actions">${p31Btn("adminPick", "Прикрепить заказ", "file")}${p31Btn("adminFile", "Прикрепить файл", "clip")}<input type="file" id="p31AdminFileInput" multiple hidden><button type="submit" class="primary" id="p31AdminSend">Отправить</button></div><small>${workspaceState.adminAvailable ? "" : "Администратор ещё не назначен. Обратитесь к владельцу сервиса."}</small></form>`,
  );
  const input = $("p31AdminText"),
    send = $("p31AdminSend");
  const check = () => {
    p31AdminDraft = input.value;
    send.disabled =
      workspaceSending ||
      !workspaceState.adminAvailable ||
      !(input.value.trim() || p31AdminOrder || p31AdminFiles.length);
  };
  input.oninput = () => {
    workspaceMessageKey = "";
    check();
  };
  check();
  input.onkeydown = (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      $("p31AdminForm").requestSubmit();
    }
  };
  $("p31AdminFileInput").onchange = (e) => {
    for (const file of e.target.files) {
      if (file.size > 20 * 1024 * 1024) {
        toast("Файл больше 20 МБ");
        continue;
      }
      if (p31AdminFiles.length >= 5) {
        toast("Не более пяти файлов");
        break;
      }
      p31AdminFiles.push({
        id: "pending-" + ++p31FileSeq,
        name: file.name,
        size: file.size,
        file,
      });
    }
    workspaceMessageKey = "";
    void p31AdminOpen();
  };
  $("p31AdminForm").onsubmit = async (e) => {
    e.preventDefault();
    if (workspaceSending) return;
    p31AdminCapture();
    workspaceSending = true;
    check();
    const body = new FormData();
    body.append("text", p31AdminDraft);
    body.append("order", p31AdminOrder);
    body.append("reply_to", workspaceReplyTo);
    workspaceMessageKey ||= crypto.randomUUID();
    body.append("key", workspaceMessageKey);
    for (const file of p31AdminFiles)
      body.append("files", file.file, file.name);
    try {
      await workspaceRequest("/messages", { method: "POST", body });
      input.value = "";
      p31AdminDraft = "";
      p31AdminFiles = [];
      p31AdminOrder = "";
      workspaceReplyTo = "";
      workspaceMessageKey = "";
      workspaceSending = false;
      await p31AdminOpen();
    } catch (error) {
      workspaceError(error);
    } finally {
      workspaceSending = false;
      if (input.isConnected) check();
    }
  };
  try {
    await workspaceLoadMessages();
    workspaceDrawMessages();
  } catch (error) {
    workspaceError(error);
  }
}
async function workspaceDownload(id) {
  const file = p31Messages.flatMap((m) => m.files).find((f) => f.id === id);
  if (!file) return;
  try {
    const blob = await workspaceRequest("/files/" + encodeURIComponent(id), {
      blob: true,
    });
    const url = URL.createObjectURL(blob),
      a = document.createElement("a");
    a.href = url;
    a.download = file.name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  } catch (error) {
    workspaceError(error);
  }
}
if (typeof showModal === "function") {
  const v230BaseShow = showModal;
  showModal = function (edit = false) {
    const r = get();
    if (
      r &&
      v230Reconcile.has(r.id) &&
      ["payout", "refund"].includes(r.status)
    )
      return v230ReconcileOpen(r.id);
    if (v230Offline) return toast("Нет соединения");
    return v230BaseShow(edit);
  };
}
async function workspaceStaffInbox() {
  try {
    const data = await workspaceRequest("/staff/threads");
    v230Open(
      "staffInbox",
      "Обращения менеджеров",
      "Внутренняя переписка",
      data.threads
        .map((t) =>
          v230Menu(
            "staffThread",
            "Менеджер " + t.id,
            t.count + " сообщений",
            "chat",
            t.id,
          ),
        )
        .join("") || v230Empty("Обращений пока нет"),
    );
  } catch (error) {
    workspaceError(error);
  }
}
async function workspaceStaffThread(id) {
  try {
    const data = await workspaceRequest("/staff/threads/" + id);
    p31Messages = data.messages;
    v230Open(
      "staffThread",
      "Менеджер " + id,
      "Внутренняя переписка",
      `<div class="workspace-messages">${data.messages.map((m) => `<div class="p31-bubble ${m.mine ? "mine" : ""}"><small>${esc(m.who)}</small>${esc(m.text)}${m.order ? `<p>Заявка ${esc(m.order)}</p>` : ""}${m.files.map((f) => p31FileAttachment(f)).join("")}</div>`).join("")}</div><form id="workspaceStaffReply" class="v230-form"><textarea id="workspaceStaffText" required maxlength="4000" placeholder="Ответ менеджеру"></textarea><input type="file" id="workspaceStaffFiles" multiple></form>`,
      `<button type="submit" form="workspaceStaffReply" class="primary">Ответить</button>`,
    );
    let key = crypto.randomUUID();
    $("workspaceStaffText").oninput = () => {
      key = crypto.randomUUID();
    };
    $("workspaceStaffReply").onsubmit = async (e) => {
      e.preventDefault();
      const submit = v230Dialog.querySelector("[type=submit]");
      submit.disabled = true;
      const body = new FormData();
      body.append("text", $("workspaceStaffText").value);
      body.append("key", key);
      for (const file of $("workspaceStaffFiles").files)
        body.append("files", file, file.name);
      try {
        await workspaceRequest("/staff/threads/" + id, {
          method: "POST",
          body,
        });
        await workspaceStaffThread(id);
      } catch (error) {
        workspaceError(error);
        submit.disabled = false;
      }
    };
  } catch (error) {
    workspaceError(error);
  }
}
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-v230]");
  if (!button) return;
  const action = button.dataset.v230;
  if (action === "setTheme") {
    workspaceApplyTheme(button.dataset.value);
    p31Write("theme", button.dataset.value);
    v230Close();
  }
  if (action === "closeAppWindow") {
    window.Telegram?.WebApp?.close?.();
  }
  if (action === "staffInbox") void workspaceStaffInbox();
  if (action === "staffThread") void workspaceStaffThread(button.dataset.value);
});
const workspaceApplySnapshot = applyServerSnapshot;
applyServerSnapshot = function (...args) {
  const result = workspaceApplySnapshot(...args);
  void workspaceRefresh();
  return result;
};
v230Header();
render();
void workspaceRefresh();

v230Dialog.addEventListener("input", (event) => {
  if (event.target.closest("form") && v230Mode !== "adminChat")
    v230Dialog.dataset.ux29Dirty = "1";
});
v230Dialog.addEventListener("close", p31AdminCapture);


let managerShiftBusy = false;
async function managerShiftsOpen() {
  if (!managerShiftsEnabled) return;
  try {
    const now = new Date();
    const start = new Date(now.getTime() - 7 * 86400000).toISOString();
    const end = new Date(now.getTime() + 21 * 86400000).toISOString();
    const data = await serverApi.request("/api/manager/shifts?" + new URLSearchParams({ start, end }));
    const labels = {
      scheduled: "Запланирована", active: "В работе", break: "Перерыв",
      ending: "Передача", closed: "Завершена", cancelled: "Отменена", missed: "Пропущена",
    };
    const actions = {
      scheduled: [["start", "Начать смену"]],
      active: [["break", "Перерыв"], ["end", "Закончить работу"]],
      break: [["resume", "Вернуться к работе"]],
      ending: [["close", "Завершить смену"]],
    };
    const when = (value) => new Date(value).toLocaleString("ru-RU", {
      timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
    });
    const cards = data.shifts.map((shift) => {
      const available = shift.state === "scheduled" &&
        (now < new Date(shift.starts_at) || now >= new Date(shift.start_deadline || shift.ends_at))
        ? [] : actions[shift.state] || [];
      return `<section class="v230-section"><strong>${esc(labels[shift.state] || shift.state)}</strong>
        <p>${esc(when(shift.starts_at))} — ${esc(when(shift.ends_at))} МСК</p>
        <p>${esc(shift.reason)}</p><div class="v230-actions">${available.map(([action, label]) =>
          v230Btn("p31ShiftAction", label, "", `${shift.id}|${shift.version}|${action}`)).join("")}</div></section>`;
    }).join("");
    v230Open("p31Shifts", "Мои смены", "Прошлая неделя и ближайшие три недели", cards || v230Empty("Смен пока нет"),
      v230Btn("p31Shifts", "Обновить", "") + v230Btn("p31Handoffs", "Передача заявок", "transfer"));
  } catch (error) {
    workspaceError(error);
  }
}
async function managerShiftAction(value) {
  if (!managerShiftsEnabled) return;
  if (managerShiftBusy) return;
  managerShiftBusy = true;
  try {
    const [id, version, action] = value.split("|");
    await serverApi.request(`/api/manager/shifts/${encodeURIComponent(id)}/${encodeURIComponent(action)}`, {
      method: "POST", body: { expected_version: Number(version) },
    });
    await managerShiftsOpen();
  } catch (error) {
    workspaceError(error);
  } finally {
    managerShiftBusy = false;
  }
}

let managerHandoffBusy = false;
function managerHandoffCard(row, incoming = false) {
  const items = row.items || [];
  const accepted = row.state === "accepted";
  const cancelled = row.state === "cancelled";
  return `<section class="v230-section"><div class="p31-person"><div><b>${esc(managerName(row.from_manager_id))} → ${esc(managerName(row.to_manager_id))}</b><small>${esc(row.reason || "")}</small><small>${items.length} объектов · ${row.counts?.openTasks ?? 0} задач · ${row.counts?.reconcile ?? 0} сверок · ${accepted ? "принята" : cancelled ? "отменена" : "ожидает принятия"}</small></div>${incoming && row.state === "pending" ? v230Btn("p31HandoffAccept", "Принять", "", `${row.id}|${row.version}`) : ""}${!incoming && row.state === "pending" ? v230Btn("p31HandoffCancel", "Отменить", "", row.id) : ""}</div><p class="hint">${items.map((item) => esc(item.displayId || item.id) + " · " + esc(item.title)).join("<br>")}</p></section>`;
}
async function managerHandoffsOpen() {
  try {
    const data = await serverApi.handoffs();
    window.__managerHandoffs = data.handoffs || [];
    const incoming = (data.incoming || []).filter((row) => row.state === "pending");
    const outgoing = (data.outgoing || []).filter((row) => row.state === "pending");
    const history = (data.handoffs || []).filter((row) => row.state !== "pending").slice(0, 20);
    v230Open(
      "handoffs",
      "Передача заявок",
      "Получатель принимает объекты и открытые задачи",
      `${incoming.length ? `<h3>Входящие</h3>${incoming.map((row) => managerHandoffCard(row, true)).join("")}` : ""}${outgoing.length ? `<h3>Исходящие</h3>${outgoing.map((row) => managerHandoffCard(row)).join("")}` : ""}${history.length ? `<h3>История</h3>${history.map((row) => managerHandoffCard(row)).join("")}` : ""}${!incoming.length && !outgoing.length && !history.length ? v230Empty("Передач пока нет", "Выберите заявки и нового ответственного.") : ""}`,
      `${v230Btn("p31HandoffCreate", "Создать передачу", "transfer")}${v230Btn("p31Handoffs", "Обновить", "")}`,
    );
  } catch (error) {
    workspaceError(error);
  }
}
async function managerHandoffAccept(value) {
  if (managerHandoffBusy) return;
  const [id, version] = value.split("|");
  managerHandoffBusy = true;
  try {
    await serverApi.acceptHandoff(id, Number(version));
    toast("Задачи приняты. Обновите список.");
    await workspaceRefresh();
    await managerHandoffsOpen();
  } catch (error) {
    workspaceError(error);
  } finally {
    managerHandoffBusy = false;
  }
}

function managerHandoffCreate() {
  const objects = v230Mine().filter((row) => row.status !== "closed");
  v230Open(
    "handoffNew",
    "Новая передача",
    "Выберите объекты, получателя и причину",
    `<form id="workspaceHandoff" class="v230-form"><div class="v230-choices">${objects.map((row) => `<label class="v230-choice"><input type="checkbox" name="handoffObject" value="${esc(row.id)}"><span>${esc(row.displayId || row.id)} · ${esc(row.title)}</span></label>`).join("") || v230Empty("Нет доступных объектов")}</div><label>Получатель<select id="handoffRecipient" required><option value="">Выберите менеджера</option>${v230Recipients()}</select></label><label>Причина<textarea id="handoffReason" required maxlength="1000" placeholder="Например, перераспределение нагрузки"></textarea></label><p class="hint">До принятия объекты остаются у вас. Открытые задачи перейдут атомарно.</p></form>`,
    `<button type="submit" form="workspaceHandoff" class="primary">Проверить передачу</button>`,
  );
  $("workspaceHandoff").onsubmit = async (event) => {
    event.preventDefault();
    const object_ids = [...event.target.querySelectorAll("input[name=handoffObject]:checked")].map((input) => input.value);
    const to_manager_id = Number($("handoffRecipient").value);
    const reason = $("handoffReason").value.trim();
    if (!object_ids.length || !to_manager_id || !reason) return toast("Выберите объекты, получателя и причину");
    try {
      const preview = await serverApi.previewHandoff({ object_ids });
      window.__managerHandoffPending = { to_manager_id, object_ids, reason };
      v230Open(
        "handoffPreview",
        "Проверка передачи",
        `${preview.counts.objects} объектов · ${preview.counts.openTasks} задач · ${preview.counts.reconcile} сверок`,
        `${preview.items.map((item) => `<div class="v230-note"><b>${esc(item.displayId || item.id)} · ${esc(item.title)}</b><p>${esc(item.statusLabel)} · задач ${item.openTasks}${item.reconcile ? " · сверка" : ""}</p></div>`).join("")}<p class="hint">Получатель увидит точные версии документов и историю. Статусы, суммы и этапы не изменятся.</p>`,
        `${v230Btn("p31HandoffConfirm", "Подтвердить передачу", "transfer")}${v230Btn("p31HandoffCreate", "Назад", "history")}`,
      );
    } catch (error) {
      workspaceError(error);
    }
  };
}
async function managerHandoffConfirm() {
  if (managerHandoffBusy) return;
  const payload = window.__managerHandoffPending;
  if (!payload) return toast("Проверка устарела");
  managerHandoffBusy = true;
  try {
    await serverApi.createHandoff(payload);
    window.__managerHandoffPending = null;
    toast("Передача создана. Получатель должен её принять.");
    await managerHandoffsOpen();
  } catch (error) {
    workspaceError(error);
  } finally {
    managerHandoffBusy = false;
  }
}
function managerHandoffCancelOpen(id) {
  const row = (window.__managerHandoffs || []).find((item) => item.id === id);
  v230Open(
    "handoffCancel",
    "Отменить передачу",
    row ? `${managerName(row.from_manager_id)} → ${managerName(row.to_manager_id)}` : "",
    `<form id="workspaceHandoffCancel" class="v230-form"><label>Причина отмены<textarea id="handoffCancelReason" required maxlength="1000">Передача отменена</textarea></label></form>`,
    `<button type="submit" form="workspaceHandoffCancel" class="danger">Отменить передачу</button>`,
  );
  $("workspaceHandoffCancel").onsubmit = async (event) => {
    event.preventDefault();
    const reason = $("handoffCancelReason").value.trim();
    if (!reason) return toast("Укажите причину");
    try {
      await serverApi.cancelHandoff(id, reason);
      toast("Передача отменена");
      await managerHandoffsOpen();
    } catch (error) {
      workspaceError(error);
    }
  };
}