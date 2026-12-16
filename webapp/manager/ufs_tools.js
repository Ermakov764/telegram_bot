/* UFS manager tools: semantic search S23, completeness S25, diff S12, manifest S14 */
(() => {
  "use strict";
  const serverApi = () => window.ManagerAPI;
  const toast = (m) => window.toast?.(m);

  function catalogIdFromContext() {
    const row =
      window.matRow ||
      window.resRow ||
      window.pkgRow ||
      (window.selected && window.rows?.find((r) => r.id === window.selected));
    return row?.id || window.selected || "";
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  }

  function ufsCatalogItems(appId) {
    const items = [];
    for (const [id, meta] of window.fileRegistry || []) {
      if (!id.startsWith(appId + "_")) continue;
      items.push({
        catalog_file_id: id,
        name: meta.name,
        category: meta.category,
        kind: meta.category || meta.kind,
        ufs_version_id: meta.ufs_version_id,
      });
    }
    return items;
  }

  async function ensureUfsCaps() {
    if (window._ufsCaps) return window._ufsCaps;
    try {
      window._ufsCaps = await serverApi().previewCapabilities();
    } catch {
      window._ufsCaps = {};
    }
    return window._ufsCaps;
  }

  function renderCellChanges(changes) {
    if (!changes?.length) return "";
  const rows = changes
      .slice(0, 200)
      .map(
        (c) =>
          `<tr><td>${esc(c.sheet)}</td><td>${c.row}</td><td>${c.col}</td><td>${esc(
            c.from,
          )}</td><td>${esc(c.to)}</td></tr>`,
      )
      .join("");
    return `<table class="ufs-cell-diff"><thead><tr><th>Лист</th><th>Строка</th><th>Кол</th><th>Было</th><th>Стало</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function renderDiffHunks(hunks) {
    return (hunks || [])
      .map((line) => {
        let cls = "ufs-diff-line";
        if (line.startsWith("+")) cls += " ufs-diff-add";
        else if (line.startsWith("-")) cls += " ufs-diff-del";
        else if (line.startsWith("@@")) cls += " ufs-diff-meta";
        return `<div class="${cls}">${esc(line)}</div>`;
      })
      .join("");
  }

  async function openSemanticSearch(appId) {
    const dlg = document.getElementById("ufsSemanticDialog");
    if (!dlg) return;
    dlg.dataset.screenMap = "S23";
    const input = dlg.querySelector('[data-ufs-semantic-query]');
    const mode = dlg.querySelector('[data-ufs-semantic-mode]');
    const body = dlg.querySelector('[data-ufs-semantic-results]');
    body.innerHTML = '<p class="muted">Введите запрос — поиск в пределах заявки (scope).</p>';
    dlg.showModal();
    const run = async (cursor = 0) => {
      const query = (input.value || "").trim();
      if (query.length < 2) {
        body.innerHTML = '<p class="muted">Минимум 2 символа.</p>';
        return;
      }
      body.innerHTML = '<div class="load227">Ищем…</div>';
      const res = await serverApi().ufsSearch(appId, {
        query,
        mode: mode.value || "metadata",
        cursor,
      });
      const items = res.items || [];
      body.innerHTML =
        `<p class="preview-note227">Режим: ${esc(res.mode || mode.value)} · найдено: ${items.length}</p>` +
        (items
          .map(
            (hit) =>
              `<article class="ufs-hit"><b>${esc(hit.name || hit.title || "Файл")}</b><small>${esc(hit.snippet || hit.body || hit.version_id || "")}</small></article>`,
          )
          .join("") || '<p class="empty">Ничего не найдено.</p>') +
        (res.next_cursor != null
          ? `<button type="button" class="secondary" data-ufs-semantic-more data-cursor="${res.next_cursor}">Ещё</button>`
          : "");
    };
    dlg.querySelector('[data-ufs-semantic-run]').onclick = () => void run(0);
    dlg.onclick = (e) => {
      const more = e.target.closest("[data-ufs-semantic-more]");
      if (more) void run(Number(more.dataset.cursor) || 0);
    };
    input.onkeydown = (e) => {
      if (e.key === "Enter") void run(0);
    };
  }

  async function openCompleteness(appId) {
    const dlg = document.getElementById("ufsCompletenessDialog");
    if (!dlg) return;
    dlg.dataset.screenMap = "S25";
    const body = dlg.querySelector("[data-ufs-completeness-body]");
    dlg.showModal();
    body.innerHTML = '<div class="load227">Проверяем комплект…</div>';
    const catalog = ufsCatalogItems(appId);
    const items = catalog.map((c) => ({
      name: c.name,
      category: c.category,
      kind: c.kind,
    }));
    const requirements = [
      { kind: "material", label: "Материалы заказчика" },
      { kind: "result", label: "Результаты работ" },
      { kind: "payment", label: "Чеки оплаты" },
    ];
    try {
      const res = await serverApi().ufsCompleteness(appId, { items, requirements });
      const miss = res.missing || [];
      body.innerHTML = `<div class="banner ${res.complete ? "green" : "amber"}">${
        res.complete ? "Комплект по правилам UFS полный" : "Есть пропуски"
      }</div><ul class="ufs-completeness-list">${requirements
        .map((req) => {
          const ok = !miss.some((m) => m.kind === req.kind);
          return `<li class="${ok ? "ok" : "miss"}">${esc(req.label)} — ${ok ? "есть" : "нет"}</li>`;
        })
        .join("")}</ul><details><summary>Все файлы scope (${items.length})</summary>${items
        .map((x) => `<div>${esc(x.name)} <small>${esc(x.category)}</small></div>`)
        .join("")}</details>`;
    } catch (err) {
      body.innerHTML = `<p class="ufs-error">${esc(err.message)}</p>`;
    }
  }

  async function openDiff(fileId, item) {
    const dlg = document.getElementById("ufsDiffDialog");
    if (!dlg || !fileId) return;
    dlg.dataset.screenMap = "S12";
    const body = dlg.querySelector("[data-ufs-diff-body]");
    dlg.showModal();
    body.innerHTML = '<div class="load227">Загружаем версии…</div>';
    try {
      const versions = await serverApi().ufsFileVersions(fileId);
      const list = versions.items || [];
      if (list.length < 2) {
        body.innerHTML = "<p>Нужно минимум две версии UFS для сравнения.</p>";
        return;
      }
      const current = list[0];
      const previous = list[1];
      body.innerHTML = `<div class="ufs-compare-split"><section><small>v${esc(previous.version_no)} · ${esc(previous.name)}</small><div class="ufs-diff-pane" id="ufsDiffA">…</div></section><section><small>v${esc(current.version_no)} · ${esc(current.name)}</small><div class="ufs-diff-pane" id="ufsDiffB">…</div></section></div><p class="load227">Строим diff…</p>`;
      const isSheet = /\.(xlsx|xls|ods|csv)$/i.test(item?.name || "");
      const started = await serverApi().ufsStartDiff(fileId, {
        version_a: previous.version_id,
        version_b: current.version_id,
        kind: isSheet ? "spreadsheet" : "text",
      });
      let job = { state: "queued" };
      for (let i = 0; i < 40; i += 1) {
        await new Promise((r) => setTimeout(r, 800));
        job = await serverApi().ufsPollDiff(fileId, started.job_id, current.version_id);
        if (job.state === "completed" || job.state === "failed") break;
      }
      if (job.state !== "completed") {
        body.querySelector(".load227")?.replaceWith(
          Object.assign(document.createElement("p"), {
            textContent: job.last_error || "Diff не завершён",
          }),
        );
        return;
      }
      const cellChanges = job.diff?.cell_changes || [];
      const hunks = job.diff?.hunks || [];
      const pane = document.createElement("div");
      pane.className = "ufs-diff-unified";
      if (cellChanges.length) {
        pane.innerHTML = renderCellChanges(cellChanges);
        if (job.diff?.truncated) {
          pane.insertAdjacentHTML(
            "beforeend",
            '<p class="preview-note227">Показаны первые 200 изменений ячеек.</p>',
          );
        }
      } else {
        pane.innerHTML = renderDiffHunks(hunks);
      }
      body.replaceChildren(pane);
      if (!hunks.length && !cellChanges.length) {
        body.append(
          Object.assign(document.createElement("p"), {
            className: "preview-note227",
            textContent: "Изменений в текстовом слое не найдено (бинарные форматы могут дать пустой diff).",
          }),
        );
      }
    } catch (err) {
      body.innerHTML = `<p class="ufs-error">${esc(err.message)}</p>`;
    }
  }

  async function openManifest(appId) {
    const dlg = document.getElementById("ufsManifestDialog");
    if (!dlg) return;
    dlg.dataset.screenMap = "S14";
    const list = dlg.querySelector("[data-ufs-manifest-list]");
    const out = dlg.querySelector("[data-ufs-manifest-out]");
    out.textContent = "";
    const catalog = ufsCatalogItems(appId).filter((x) => x.ufs_version_id);
    list.innerHTML = catalog.length
      ? catalog
          .map(
            (c) =>
              `<label class="res-check"><input type="checkbox" data-ufs-manifest-pick value="${esc(c.catalog_file_id)}" checked> ${esc(c.name)} <small>${esc(c.category)}</small></label>`,
          )
          .join("")
      : '<p class="empty">Нет файлов с UFS версией в заявке.</p>';
    dlg.showModal();
    dlg.querySelector("[data-ufs-manifest-freeze]").onclick = async () => {
      const picks = [...list.querySelectorAll("[data-ufs-manifest-pick]:checked")].map((el) => el.value);
      if (!picks.length) return toast("Выберите файлы");
      out.textContent = "Создаём immutable manifest…";
      try {
        const created = await serverApi().ufsCreateManifest(appId, {
          business_ref: `crm:${appId}`,
          entries: picks.map((id) => ({ catalog_file_id: id })),
        });
        const manifest = await serverApi().ufsGetManifest(appId, created.manifest_id);
        const mid = created.manifest_id;
        out.innerHTML = `<div class="banner green">Манифест зафиксирован</div><p><code>${esc(mid)}</code></p><p>hash: <code>${esc(created.manifest_hash || manifest.hash)}</code></p><ol>${(manifest.items || [])
          .map((it) => `<li>${esc(it.display_name || it.name || it.version_id)}</li>`)
          .join("")}</ol><button type="button" class="secondary" data-ufs-manifest-zip-id="${esc(mid)}">Собрать ZIP (очередь)</button>`;
        out.querySelector("[data-ufs-manifest-zip-id]")?.addEventListener("click", async () => {
          const job = await serverApi().ufsManifestZip(appId, mid);
          toast(`ZIP job: ${job.job_id}`);
        });
      } catch (err) {
        out.innerHTML = `<p class="ufs-error">${esc(err.message)}</p>`;
      }
    };
  }

  function mountPreviewTools(fileId, item) {
    const host = document.getElementById("filePreviewUfsTools");
    if (!host || !item?.ufs_version_id || !window.serverConnected) {
      if (host) host.replaceChildren();
      return;
    }
    host.replaceChildren();
    const diff = document.createElement("button");
    diff.type = "button";
    diff.className = "secondary";
    diff.textContent = "Сравнить версии";
    diff.dataset.ufsDiff = fileId;
    host.append(diff);
  }

  document.addEventListener("click", async (e) => {
    const sem = e.target.closest("[data-ufs-semantic]");
    if (sem) {
      const appId = catalogIdFromContext();
      if (!appId) return toast("Откройте заявку");
      const caps = await ensureUfsCaps();
      if (!caps.ufs) return toast("UFS недоступен");
      return openSemanticSearch(appId);
    }
    const comp = e.target.closest("[data-ufs-completeness]");
    if (comp) {
      const appId = catalogIdFromContext();
      if (!appId) return toast("Откройте заявку");
      return openCompleteness(appId);
    }
    const man = e.target.closest("[data-ufs-manifest]");
    if (man) {
      const appId = catalogIdFromContext();
      if (!appId) return toast("Откройте заявку");
      return openManifest(appId);
    }
    const diffBtn = e.target.closest("[data-ufs-diff]");
    if (diffBtn) {
      const fileId = diffBtn.dataset.ufsDiff;
      const item = window.fileRegistry?.get(fileId);
      return openDiff(fileId, item);
    }
    const close = e.target.closest("[data-ufs-dialog-close]");
    if (close) close.closest("dialog")?.close();
  });

  window.ManagerUfs = Object.freeze({
    mountPreviewTools,
    openSemanticSearch,
    openCompleteness,
    openDiff,
    openManifest,
  });
})();