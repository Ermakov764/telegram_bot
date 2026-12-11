/* V2.29 mobile list navigation + server-side pagination (UX-03). */
(() => {
  "use strict";
  const ux29Compact = matchMedia("(max-width:1279px)");
  const ux29Stages = {};
  const ux29Offsets = {};
  const ux29Scroll = {};
  const ux29ListKey = () =>
    [page, filter, ux29Stages[page] || "all", search, boardSort, JSON.stringify(window.ManagerWorkspaceQuery?.(page) || {})].join("|");
  let ux29ListRequest = 0;

  function ux29MergeRows(list) {
    for (const r of list) {
      const idx = rows.findIndex((x) => x.id === r.id);
      if (idx >= 0) Object.assign(rows[idx], r);
      else rows.push(r);
    }
  }

  function ux29PaintBoard(a, chosen, list, offset, limit, extras, statusCounts) {
    const codes = [...new Set(boardStages().flatMap((s) => s.statuses))];
    const options = [
      ["all", "Все статусы"],
      ...codes.map((c) => [c, info[c][0]]),
    ];
    $("list").innerHTML = `<div class="ux29-list-head"><label><span class="ux29-field-label">Этап воронки</span><select id="ux29Status" aria-label="Этап воронки">${options
      .map(
        ([c, n]) =>
          `<option value="${esc(c)}" ${chosen === c ? "selected" : ""}>${esc(n)} · ${c === "all" ? a.length : statusCounts?.[c] ?? a.filter((r) => r.status === c).length}</option>`,
      )
      .join("")}</select></label><label><span class="ux29-field-label">Сортировка</span><select id="boardSort" aria-label="Сортировка карточек"><option value="priority" ${boardSort === "priority" ? "selected" : ""}>По приоритету</option><option value="deadline" ${boardSort === "deadline" ? "selected" : ""}>По сроку</option><option value="unread" ${boardSort === "unread" ? "selected" : ""}>Непрочитанные</option><option value="amount" ${boardSort === "amount" ? "selected" : ""}>По сумме</option></select></label></div><div class="ux29-list-sub"><span>${chosen === "all" ? "Все статусы" : esc(info[chosen][0])} · ${list.length}</span><button type="button" class="secondary" data-next-unread>Непрочитанные</button></div><div class="ux29-list">${list
      .map((r) => boardCard(r).replace(/ draggable="true"/g, ""))
      .join("")}${extras ? `<section class="ux29-panel"><h3>Отдельный поиск будущих этапов</h3>${extras}</section>` : ""}${!list.length && !extras ? '<div class="lane-empty">Нет записей. Выберите другой статус или измените поиск.</div>' : ""}</div>${list.length > limit || offset > 0 ? `<div class="list-pager"><button class="secondary" type="button" data-ux29-page="${Math.max(0, offset - limit)}" ${offset === 0 ? "disabled" : ""} aria-label="Предыдущая страница">‹</button><small>${list.length ? offset + 1 : 0}–${offset + list.length} из ${a.length}</small><button class="secondary" type="button" data-ux29-page="${offset + limit}" ${offset + limit >= a.length ? "disabled" : ""} aria-label="Следующая страница">›</button></div>` : ""}`;
    $("ux29Status").onchange = (e) => {
      ux29Stages[page] = e.target.value;
      ux29Offsets[ux29ListKey()] = 0;
      ux29MobileBoard();
      refreshNextUnread();
    };
    const sortEl = $("boardSort");
    if (sortEl)
      sortEl.onchange = (e) => {
        boardSort = e.target.value;
        ux29Offsets[ux29ListKey()] = 0;
        ux29MobileBoard();
      };
    refreshNextUnread();
  }

  async function ux29MobileBoard() {
    const chosen = (() => {
      let c = ux29Stages[page] || "all";
      const codes = [...new Set(boardStages().flatMap((s) => s.statuses))];
      if (c !== "all" && !codes.includes(c)) c = "all";
      ux29Stages[page] = c;
      return c;
    })();
    const key = ux29ListKey();
    const limit = 12;
    let offset = ux29Offsets[key] || 0;

    if (
      typeof serverConnected !== "undefined" &&
      serverConnected &&
      window.ManagerAPI?.listRequests
    ) {
      const reqId = ++ux29ListRequest;
      $("list").innerHTML =
        '<div class="lane-empty"><span class="spin227" aria-hidden="true"></span> Загрузка списка…</div>';
      try {
        const data = await window.ManagerAPI.listRequests({
          panel: page,
          filter,
          search,
          status: chosen,
          sort: boardSort,
          offset,
          limit,
          board: true,
        });
        if (reqId !== ux29ListRequest) return;
        ux29MergeRows(data.rows || []);
        const total = data.total ?? data.rows?.length ?? 0;
        offset = Math.min(offset, Math.max(0, total - 1));
        ux29Offsets[key] = offset;
        const extras =
          chosen === "all" || chosen === "assign"
            ? futureSearchCards(data.rows || [])
            : "";
        ux29PaintBoard(
          { length: total },
          chosen,
          data.rows || [],
          offset,
          limit,
          extras,
          data.statusCounts,
        );
        return;
      } catch {
        if (reqId !== ux29ListRequest) return;
      }
    }

    const a = visible().filter(scopeRow);
    const codes = [...new Set(boardStages().flatMap((s) => s.statuses))];
    let list = a.filter((r) => chosen === "all" || r.status === chosen);
    offset = Math.min(
      offset,
      Math.max(0, Math.floor((list.length - 1) / limit) * limit),
    );
    ux29Offsets[key] = offset;
    const extras =
      chosen === "all" || chosen === "assign" ? futureSearchCards(a) : "";
    ux29PaintBoard(
      a,
      chosen,
      list.slice(offset, offset + limit),
      offset,
      limit,
      extras,
    );
  }

  function ux29ServerReady() {
    return (
      typeof serverConnected !== "undefined" &&
      serverConnected &&
      window.ManagerAPI?.listRequests
    );
  }

  function ux29UseServerList() {
    return (
      ux29ServerReady() &&
      typeof isBoard === "function" &&
      !isBoard() &&
      ["tasks", "apps", "orders", "chats"].includes(page)
    );
  }

  function ux29ListRecordHtml(r) {
    return `<div class="record ${selected === r.id ? "selected" : ""}"><button class="item ${selected === r.id ? "active" : ""}" data-row="${esc(r.id)}"><div class="line"><small>${esc(r.displayId || r.id)} · ${esc(r.person)}${draftMark(r)}</small><span class="tag ${hot(r) ? "hot" : r.status === "closed" ? "good" : ""}">${info[r.status][0]}</span></div><h3>${esc(r.title)}</h3><div class="line"><small>${esc(r.due)}${r.amount ? " · " + money(r.amount) : ""}</small><span class="item-arrow" aria-hidden="true">›</span></div>${ownerChip(r)}${deadlineHTML(r)}${continuationHTML(r)}${stageBadge(r)}</button>${
      isMine(r) && r.status !== "closed"
        ? `<div class="record-actions">${["customer", "executor"]
            .filter((role) => roleName(r, role))
            .map(
              (role) =>
                `<button class="quick-chat ${unreadRole(r, role) ? "unread" : ""}" data-quick-row="${esc(r.id)}" data-quick-role="${role}" aria-label="Чат: ${roleTitle(role)} ${esc(roleName(r, role))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons.chats}</svg><span>${roleTitle(role)}</span>${countBadge(unreadRole(r, role))}</button>`,
            )
            .join("")}</div>`
        : ""
    }</div>`;
  }

  function ux29ServerPager(total, offset, limit) {
    if (total <= limit) return "";
    return `<div class="list-pager"><button class="secondary" data-list-offset="${Math.max(0, offset - limit)}" ${offset === 0 ? "disabled" : ""}>‹</button><small>${offset + 1}–${Math.min(offset + limit, total)} из ${total}</small><button class="secondary" data-list-offset="${offset + limit}" ${offset + limit >= total ? "disabled" : ""}>›</button></div>`;
  }

  let ux29ServerListReq = 0;
  async function ux29RefreshServerList() {
    if (!ux29UseServerList()) return;
    const reqId = ++ux29ServerListReq;
    const limit = 30;
    const board = page !== "tasks";
    $("list").innerHTML =
      '<div class="lane-empty"><span class="spin227" aria-hidden="true"></span> Загрузка списка…</div>';
    try {
      const data = await window.ManagerAPI.listRequests({
        panel: page,
        filter,
        search,
        sort: boardSort || "priority",
        offset: listOffset,
        limit,
        board,
      });
      if (reqId !== ux29ServerListReq) return;
      ux29MergeRows(data.rows || []);
      const list = data.rows || [];
      const total = data.total ?? list.length;
      $("list").innerHTML = list.length
        ? list.map(ux29ListRecordHtml).join("")
        : '<div class="empty">Ничего не найдено. Измените фильтр или поиск.</div>';
      if (total > limit)
        $("list").insertAdjacentHTML(
          "beforeend",
          ux29ServerPager(total, data.offset ?? listOffset, limit),
        );
    } catch {
      if (reqId !== ux29ServerListReq) return;
      $("list").innerHTML =
        '<div class="empty">Не удалось загрузить список. Обновите снимок.</div>';
    }
  }

  let ux29DesktopBoardReq = 0;
  let ux29PaintedBoardKey = "";
  let ux29BoardInFlightKey = "";

  function ux29BoardQueryKey() {
    return JSON.stringify([
      page,
      filter,
      search,
      boardSort || "priority",
      boardPageSize(),
      compactBoard,
      boardStages().map((x) => [x.id, laneOffsets[page + "|" + x.id] || 0]),
    ]);
  }

  function ux29PaintBoardFromRows() {
    const scroll = $("boardScroll");
    const left = scroll?.scrollLeft || 0;
    const top = scroll?.scrollTop || 0;
    ux29OldBoard();
    ux29PaintedBoardKey = ux29BoardQueryKey();
    const next = $("boardScroll");
    if (!next) return;
    next.scrollLeft = left;
    next.scrollTop = top;
  }

  async function ux29DesktopBoard() {
    if (!ux29ServerReady()) return ux29OldBoard();
    const queryKey = ux29BoardQueryKey();
    // Selection and server snapshots update cards in place. Re-fetching every
    // lane here made each click look like a full board reload.
    if (queryKey === ux29PaintedBoardKey) return ux29PaintBoardFromRows();
    if (queryKey === ux29BoardInFlightKey) return;
    const reqId = ++ux29DesktopBoardReq;
    ux29BoardInFlightKey = queryKey;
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
    const ss = boardStages();
    if (!ss.some((x) => x.id === stageFocus[page]))
      stageFocus[page] =
        ss.find((x) => rows.some((r) => x.statuses.includes(r.status)))?.id ||
        ss[0]?.id;
    const f = stageFocus[page];
    const lim = boardPageSize();
    $("list").innerHTML =
      '<div class="lane-empty"><span class="spin227" aria-hidden="true"></span> Загрузка доски…</div>';
    try {
      const lanes = await Promise.all(
        ss.map(async (x) => {
          const key = page + "|" + x.id;
          const offset = laneOffsets[key] || 0;
          const data = await window.ManagerAPI.listRequests({
            panel: page,
            filter,
            search,
            statuses: x.statuses.join(","),
            sort: boardSort || "priority",
            offset,
            limit: lim,
            board: true,
          });
          return { x, data, key, offset, lim };
        }),
      );
      if (reqId !== ux29DesktopBoardReq) return;
      const merged = [];
      for (const lane of lanes) ux29MergeRows(lane.data.rows || []);
      for (const lane of lanes) merged.push(...(lane.data.rows || []));
      const laneHtml = lanes
        .map(({ x, data, offset, lim: laneLim }) => {
          const items = data.rows || [];
          const total = data.total ?? items.length;
          const key = page + "|" + x.id;
          laneOffsets[key] = Math.min(
            offset,
            Math.max(0, Math.floor((Math.max(total, 1) - 1) / laneLim) * laneLim),
          );
          return `<section class="lane" id="lane-${esc(x.id)}" data-lane="${esc(x.id)}" style="--stage:${x.color}"><div class="lane-head"><b>${x.name}</b><span class="lane-count">${total}</span></div>${lanePager(x.id, total, laneOffsets[key], laneLim)}${items
            .map(boardCard)
            .join("")}${["assign", "work"].includes(x.id) ? futureSearchCards(merged) : ""}${
            !items.length &&
            !(
              ["assign", "work"].includes(x.id) && futureSearchCards(merged)
            )
              ? '<div class="lane-empty">Нет карточек</div>'
              : ""
          }</section>`;
        })
        .join("");
      $("list").innerHTML = `<div class="stage-strip" aria-label="Этапы воронки">${ss
        .map((x) => {
          const lane = lanes.find((l) => l.x.id === x.id);
          const count = lane?.data.total ?? 0;
          return `<button data-stage="${esc(x.id)}" class="${x.id === f ? "active" : ""}"><i class="stage-dot" style="--stage:${x.color}"></i>${x.name} <b>${count}</b></button>`;
        })
        .join("")}</div><p class="board-help">Карточка открывает детали. Перетаскивание на следующий этап открывает подтверждение действия.</p>${boardControls(
        lanes.reduce((n, l) => n + (l.data.total || 0), 0),
      )}<div class="board-scroll ${compactBoard ? "compact-board" : ""}" id="boardScroll">${laneHtml}</div>`;
      ux29PaintedBoardKey = ux29BoardQueryKey();
      const scroll = $("boardScroll");
      const lane = $("lane-" + f);
      if (scroll && lane)
        scroll.scrollLeft = lane.offsetLeft - scroll.offsetLeft;
      document.querySelectorAll(".lane").forEach((l) => {
        l.ondragover = (e) => {
          e.preventDefault();
          l.classList.add("drag-over");
        };
        l.ondragleave = () => l.classList.remove("drag-over");
        l.ondrop = (e) => {
          e.preventDefault();
          l.classList.remove("drag-over");
          const id = e.dataTransfer.getData("text/plain");
          const r = rows.find((z) => z.id === id);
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
    } catch {
      if (reqId !== ux29DesktopBoardReq) return;
      ux29OldBoard();
    } finally {
      if (ux29BoardInFlightKey === queryKey) ux29BoardInFlightKey = "";
    }
  }

  const ux29OldBoard = renderBoard;
  renderBoard = function () {
    if (ux29Compact.matches) void ux29MobileBoard();
    else if (ux29ServerReady()) void ux29DesktopBoard();
    else ux29OldBoard();
  };

  const ux29OldRenderBase = renderBase;
  renderBase = function () {
    ux29OldRenderBase();
    if (ux29UseServerList()) void ux29RefreshServerList();
  };

  function ux29Filters() {
    if (!ux29Compact.matches) return;
    const host = $("filters");
    if (!host) return;
    const btns = [...host.querySelectorAll("button[data-filter]")];
    if (!btns.length) return;
    host.querySelector(".ux29-filter-select")?.remove();
    const sel = document.createElement("select");
    sel.className = "ux29-filter-select";
    sel.setAttribute("aria-label", "Фильтр записей");
    btns.forEach((b) => {
      const o = new Option(
        b.textContent.trim(),
        b.dataset.filter,
        b.dataset.filter === filter,
        b.dataset.filter === filter,
      );
      sel.add(o);
    });
    sel.onchange = () =>
      btns.find((b) => b.dataset.filter === sel.value)?.click();
    host.append(sel);
  }

  const ux29OldRender = render;
  render = function () {
    if (ux29Compact.matches && ["apps", "orders"].includes(page))
      views[page] = "board";
    ux29OldRender();
    ux29Filters();
    window.ManagerNavStack?.syncRouteLayers?.();
  };

  const ux29OldNav = navigate;
  navigate = function (p, f = "all") {
    if (ux29Compact.matches && !mobileDetail)
      ux29Scroll[ux29ListKey()] = window.scrollY;
    ux29OldNav(p, f);
    if (ux29Compact.matches)
      requestAnimationFrame(() =>
        window.scrollTo(0, ux29Scroll[ux29ListKey()] || 0),
      );
  };

  document.addEventListener(
    "click",
    (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (
        ux29Compact.matches &&
        b.matches("[data-row],[data-next-row],[data-quick-row]") &&
        !mobileDetail
      )
        ux29Scroll[ux29ListKey()] = window.scrollY;
      if (ux29Compact.matches && b.id === "back") {
        const y = ux29Scroll[ux29ListKey()] || 0;
        requestAnimationFrame(() => window.scrollTo(0, y));
      }
      if (b.dataset.ux29Page !== undefined) {
        e.preventDefault();
        ux29Offsets[ux29ListKey()] = +b.dataset.ux29Page;
        ux29MobileBoard();
        $("ux29Status")?.scrollIntoView({ block: "start" });
      }
    },
    true,
  );

  ux29Compact.addEventListener("change", () => {
    if (
      !document.querySelector("dialog[open]") &&
      tab !== "chat" &&
      !mobileDetail
    )
      render();
  });

  let ux29SearchTimer;
  const searchInput = document.getElementById("search");
  if (searchInput) {
    const nativeOninput = searchInput.oninput;
    searchInput.addEventListener("input", (e) => {
      if (nativeOninput) nativeOninput.call(searchInput, e);
      clearTimeout(ux29SearchTimer);
      ux29SearchTimer = setTimeout(() => {
        listOffset = 0;
        if (ux29Compact.matches && isBoard()) {
          ux29Offsets[ux29ListKey()] = 0;
          ux29MobileBoard();
        } else if (ux29UseServerList()) void ux29RefreshServerList();
        else if (!ux29Compact.matches && isBoard()) void ux29DesktopBoard();
      }, 350);
    });
  }

  window.ManagerNavigation = Object.freeze({
    ux29MobileBoard,
    ux29Compact,
    ux29Stages,
    ux29Offsets,
    ux29Scroll,
    ux29ListKey,
  });
})();