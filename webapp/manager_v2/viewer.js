/* V2.29 file preview controls (zoom, gallery, inline decisions). */
(() => {
  "use strict";
  let ux29PreviewScope = null;
  let ux29PreviewIds = [];
  let ux29PreviewId = null;
  let ux29Zoom = 100;
  let ux29Rotate = 0;
  let ux29PreviewObserver = null;

  document.addEventListener(
    "click",
    (e) => {
      const b = e.target.closest("[data-preview-file]");
      if (!b) return;
      const host = b.closest("dialog") || b.closest("#detail") || document;
      const group = b.closest(".file-stack,.mat-list") || host;
      ux29PreviewScope = host;
      ux29PreviewIds = [
        ...new Set(
          [...group.querySelectorAll("[data-preview-file]")]
            .map((x) => x.dataset.previewFile)
            .filter((id) => fileRegistry.has(id)),
        ),
      ];
      if (!ux29PreviewIds.includes(b.dataset.previewFile))
        ux29PreviewIds = [b.dataset.previewFile];
    },
    true,
  );

  function ux29ViewScale() {
    const body = $("filePreviewBody");
    const img = body.querySelector("img");
    const pre = body.querySelector("pre");
    if (img) {
      img.style.maxWidth = "none";
      img.style.width = ux29Zoom + "%";
      img.style.transform = "rotate(" + ux29Rotate + "deg)";
      img.style.margin = ux29Rotate % 180 ? "24px auto" : "auto";
    }
    if (pre) pre.style.fontSize = Math.round(14 * (ux29Zoom / 100)) + "px";
    const z = $("ux29ZoomLabel");
    if (z) z.textContent = ux29Zoom + "%";
    if ($("ux29Rotate")) $("ux29Rotate").hidden = !img;
    if ($("ux29ZoomOut")) $("ux29ZoomOut").disabled = !(img || pre) || ux29Zoom <= 100;
    if ($("ux29ZoomIn")) $("ux29ZoomIn").disabled = !(img || pre) || ux29Zoom >= 250;
  }

  function ux29Decision() {
    const host = $("ux29ViewDecision");
    host.replaceChildren();
    if (!ux29PreviewScope?.isConnected || !isMine(get())) return;
    const b = [...ux29PreviewScope.querySelectorAll("[data-preview-file]")].find(
      (x) => x.dataset.previewFile === ux29PreviewId,
    );
    const row = b?.closest(".mat-file");
    if (!row) return;
    const approve = row.querySelector('button[data-mat-status="accepted"]');
    const reject = row.querySelector("button[data-mat-reject]");
    const select = row.querySelector("[data-res-state]");
    if (approve && !approve.disabled) {
      const a = document.createElement("button");
      a.type = "button";
      a.className = "primary";
      a.textContent = "✓ Одобрить";
      a.onclick = () => {
        approve.click();
        toast("Материал одобрен");
        ux29Decision();
      };
      host.append(a);
    }
    if (reject && !reject.disabled) {
      const a = document.createElement("button");
      a.type = "button";
      a.className = "secondary danger";
      a.textContent = "Не одобрить";
      a.onclick = () => {
        $("filePreview").close();
        reject.click();
      };
      host.append(a);
    }
    if (select) {
      const fix = document.createElement("button");
      fix.type = "button";
      fix.className = "secondary";
      fix.textContent = "На доработку";
      fix.onclick = () => {
        const input = row.querySelector("[data-res-note]");
        $("filePreview").close();
        select.value = "fix";
        select.dispatchEvent(new Event("change", { bubbles: true }));
        input?.focus();
      };
      const a = document.createElement("button");
      a.type = "button";
      a.className = "primary";
      a.textContent = "✓ Одобрить файл";
      a.onclick = () => {
        select.value = "approved";
        select.dispatchEvent(new Event("change", { bubbles: true }));
        toast("Решение по файлу сохранено");
      };
      host.append(fix, a);
    }
  }

  function ux29PreparePreview(id) {
    if (!fileRegistry.has(id)) return false;
    const d = $("filePreview");
    const same = d.open;
    if (
      !same &&
      (!ux29PreviewIds.includes(id) || !ux29PreviewScope?.isConnected)
    ) {
      ux29PreviewIds = [id];
      ux29PreviewScope = null;
    }
    ux29PreviewId = id;
    ux29Zoom = 100;
    ux29Rotate = 0;
    ux29PreviewObserver?.disconnect();
    for (const el of d.querySelectorAll(
      ".ux29-view-meta,.ux29-view-controls,.ux29-view-decision",
    ))
      el.remove();
    return true;
  }

  function ux29AttachChrome(id) {
    if (!fileRegistry.has(id)) return;
    const d = $("filePreview");
    const head = d.querySelector(".file-preview-head");
    const body = $("filePreviewBody");
    const index = ux29PreviewIds.indexOf(id);
    head.insertAdjacentHTML(
      "afterend",
      `<div class="ux29-view-meta"><span>Документ ${Math.max(0, index) + 1} из ${Math.max(1, ux29PreviewIds.length)}</span><span>Оригинал не изменяется</span></div>`,
    );
    body.insertAdjacentHTML(
      "afterend",
      '<div class="ux29-view-controls"><button class="secondary" type="button" id="ux29PrevFile" aria-label="Предыдущий файл">‹</button><button class="secondary" type="button" id="ux29ZoomOut" aria-label="Уменьшить">−</button><span id="ux29ZoomLabel">100%</span><button class="secondary" type="button" id="ux29ZoomIn" aria-label="Увеличить">＋</button><button class="secondary" type="button" id="ux29Rotate" aria-label="Повернуть" hidden>↻</button><button class="secondary" type="button" id="ux29Fit" aria-label="По ширине">По ширине</button><button class="secondary" type="button" id="ux29NextFile" aria-label="Следующий файл">›</button></div><div class="ux29-view-decision" id="ux29ViewDecision"></div>',
    );
    $("ux29PrevFile").disabled = index <= 0;
    $("ux29NextFile").disabled = index < 0 || index >= ux29PreviewIds.length - 1;
    $("ux29PrevFile").onclick = () => previewFile(ux29PreviewIds[index - 1]);
    $("ux29NextFile").onclick = () => previewFile(ux29PreviewIds[index + 1]);
    $("ux29ZoomIn").onclick = () => {
      ux29Zoom = Math.min(250, ux29Zoom + 25);
      ux29ViewScale();
    };
    $("ux29ZoomOut").onclick = () => {
      ux29Zoom = Math.max(100, ux29Zoom - 25);
      ux29ViewScale();
    };
    $("ux29Fit").onclick = () => {
      ux29Zoom = 100;
      ux29Rotate = 0;
      ux29ViewScale();
      body.scrollTo(0, 0);
    };
    $("ux29Rotate").onclick = () => {
      ux29Rotate = (ux29Rotate + 90) % 360;
      ux29ViewScale();
    };
    ux29Decision();
    ux29ViewScale();
    ux29PreviewObserver = new MutationObserver(ux29ViewScale);
    ux29PreviewObserver.observe(body, { childList: true, subtree: true });
  }

  const ux29OriginalPreview = previewFile;
  previewFile = function (id) {
    if (!ux29PreparePreview(id)) return;
    const out = ux29OriginalPreview(id);
    if (out && typeof out.then === "function") {
      return out.then((value) => {
        ux29AttachChrome(id);
        return value;
      });
    }
    ux29AttachChrome(id);
    return out;
  };
  window.ManagerViewer = Object.freeze({
    decorate: (id) => {
      if (!ux29PreparePreview(id)) return;
      ux29AttachChrome(id);
    },
  });
  $("filePreview").addEventListener("close", () => {
    ux29PreviewObserver?.disconnect();
    ux29PreviewObserver = null;
    const body = $("filePreviewBody");
  if (body) {
      for (const node of body.querySelectorAll("img,video,audio,iframe")) {
        const src = node.currentSrc || node.src;
        if (src?.startsWith("blob:")) URL.revokeObjectURL(src);
      }
      body.replaceChildren();
    }
    ux29PreviewScope = null;
    ux29PreviewIds = [];
    ux29PreviewId = null;
    ux29Zoom = 100;
    ux29Rotate = 0;
  });
})();