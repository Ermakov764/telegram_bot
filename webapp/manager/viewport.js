/* V2.29 viewport + Telegram bridge (safe area, keyboard, BackButton). */
(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  let stableHeight = 0;
  let lastWidth = 0;
  let backBound = false;

  function applyInsets() {
    const safe = tg?.safeAreaInset || {};
    const content = tg?.contentSafeAreaInset || {};
    const sum = (a, b) => (Number(a) || 0) + (Number(b) || 0);
    const root = document.documentElement.style;
    root.setProperty(
      "--ux29-safe-top",
      `max(${sum(safe.top, content.top)}px, env(safe-area-inset-top, 0px))`,
    );
    root.setProperty(
      "--ux29-safe-bottom",
      `max(${sum(safe.bottom, content.bottom)}px, env(safe-area-inset-bottom, 0px))`,
    );
    root.setProperty(
      "--ux29-safe-left",
      `max(${sum(safe.left, content.left)}px, env(safe-area-inset-left, 0px))`,
    );
    root.setProperty(
      "--ux29-safe-right",
      `max(${sum(safe.right, content.right)}px, env(safe-area-inset-right, 0px))`,
    );
  }

  function topOpenDialog() {
    const open = [...document.querySelectorAll("dialog[open]")];
    if (!open.length) return null;
    return open.reduce((top, node) => {
      const z = Number.parseInt(getComputedStyle(node).zIndex, 10) || 0;
      const topZ = Number.parseInt(getComputedStyle(top).zIndex, 10) || 0;
      return z >= topZ ? node : top;
    });
  }

  function syncViewport() {
    const vv = window.visualViewport;
    const w = window.innerWidth;
    const h = vv?.height || window.innerHeight;
    if (Math.abs(w - lastWidth) > 40) {
      stableHeight = 0;
      lastWidth = w;
    }
    const editable = document.activeElement?.matches?.(
      'input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea,[contenteditable="true"]',
    );
    if (!editable) stableHeight = Math.max(window.innerHeight, h);
    else stableHeight = Math.max(stableHeight, window.innerHeight);
    const keyboard = Boolean(editable && stableHeight - h > 110);
    const px = `${Math.round(h)}px`;
    document.documentElement.style.setProperty("--ux29-h", px);
    document.documentElement.style.setProperty(
      "--ux29-offset",
      `${Math.max(0, Math.round(vv?.offsetTop || 0))}px`,
    );
    document.body.classList.toggle("ux29-keyboard", keyboard);
    window.ManagerAPI?.applyDesktopViewport?.();
  }

  function routeDepth() {
    let depth = 0;
    if (document.querySelector("dialog[open]")) depth += 1;
    if (typeof mobileDetail !== "undefined" && mobileDetail) depth += 1;
    if (typeof tab !== "undefined" && tab === "chat") depth += 1;
    return depth;
  }

  function syncBackButton() {
    if (!tg?.BackButton) return;
    const depth = routeDepth();
    if (depth > 0) {
      if (!backBound) {
        tg.BackButton.onClick(handleBack);
        backBound = true;
      }
      tg.BackButton.show();
    } else {
      tg.BackButton.hide();
    }
  }

  async function handleBack() {
    if (window.ManagerNavStack) {
      const handled = await window.ManagerNavStack.back("telegram");
      if (handled) {
        syncBackButton();
        return;
      }
    }
    const openDialog = topOpenDialog();
    if (openDialog) {
      openDialog.close();
      syncBackButton();
      return;
    }
    if (typeof tab !== "undefined" && tab === "chat" && typeof $("chatBack")?.click === "function") {
      $("chatBack").click();
      syncBackButton();
      return;
    }
    if (typeof mobileDetail !== "undefined" && mobileDetail && $("back")) {
      $("back").click();
      syncBackButton();
    }
  }

  function bindTelegram() {
    if (!tg) return;
    applyInsets();
    tg.onEvent?.("safeAreaChanged", () => {
      applyInsets();
      syncViewport();
    });
    tg.onEvent?.("contentSafeAreaChanged", () => {
      applyInsets();
      syncViewport();
    });
    tg.onEvent?.("viewportChanged", syncViewport);
  }

  window.addEventListener("resize", syncViewport, { passive: true });
  window.visualViewport?.addEventListener("resize", syncViewport, { passive: true });
  window.visualViewport?.addEventListener("scroll", syncViewport, { passive: true });
  document.addEventListener("focusin", syncViewport);
  document.addEventListener("focusout", () => requestAnimationFrame(syncViewport));
  document.addEventListener("dialog", () => requestAnimationFrame(syncBackButton), true);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      syncViewport();
      syncBackButton();
      window.dispatchEvent(new CustomEvent("manager:resume"));
    }
  });
  window.addEventListener("pageshow", () => {
    syncViewport();
    syncBackButton();
  });

  bindTelegram();
  syncViewport();
  syncBackButton();
  window.ManagerViewport = Object.freeze({ sync: syncViewport, syncBackButton });
})();