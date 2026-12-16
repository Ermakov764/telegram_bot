/* V2.29 reusable bottom sheets (Telegram mobile). */
(() => {
  "use strict";
  function ux29Dialog(id) {
    const d = document.createElement("dialog");
    d.id = id;
    d.className = "ux29-sheet";
    d.setAttribute("aria-modal", "true");
    document.body.append(d);
    return d;
  }
  function ux29Header(title, sub = "") {
    return `<div class="ux29-sheet-head"><div><h2>${esc(title)}</h2>${sub ? `<small class="ux29-note">${esc(sub)}</small>` : ""}</div><button type="button" class="secondary ux29-icon" data-ux29-close aria-label="Закрыть">×</button></div>`;
  }
  function ux29Show(d, title, sub, content, foot = "", screen = false) {
    d.classList.toggle("ux29-screen", screen);
    d.innerHTML =
      ux29Header(title, sub) +
      `<div class="ux29-sheet-body">${content}</div>` +
      (foot ? `<div class="ux29-sheet-foot">${foot}</div>` : "");
    d.setAttribute("aria-label", title);
    d.querySelector("[data-ux29-close]").onclick = () => d.close();
    if (!d.open) d.showModal();
    window.ManagerViewport?.syncBackButton?.();
    return d;
  }
  const ux29Sheet = ux29Dialog("ux29Sheet");
  const ux29Edit = ux29Dialog("ux29Edit");
  window.ManagerDialogs = Object.freeze({ ux29Dialog, ux29Show, ux29Sheet, ux29Edit });
})();