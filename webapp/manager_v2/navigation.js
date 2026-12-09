/* V2.29 mobile list navigation + server-side pagination (UX-03). */
(() => {
  "use strict";
  const ux29Compact = matchMedia("(max-width:1279px)");
  const ux29Stages = {};
  const ux29Offsets = {};
  const ux29Scroll = {};
  const ux29ListKey = () =>
    [page, filter, ux29Stages[page] || "all", search, boardSort].join("|");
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

  const ux29OldBoard = renderBoard;
  renderBoard = function () {
    if (ux29Compact.matches) void ux29MobileBoard();
    else ux29OldBoard();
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
        if (ux29Compact.matches && isBoard()) {
          ux29Offsets[ux29ListKey()] = 0;
          ux29MobileBoard();
        }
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