/* V2.29 viewport + Telegram bridge (safe area, keyboard, BackButton). */
(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  let stableHeight = 0;
  let lastWidth = 0;
  let backBound = false;

  function applyInset(prop, className) {
    const value = tg?.[prop];
    if (value && typeof value === "object") {
      const top = value.top || 0;
      const bottom = value.bottom || 0;
      const left = value.left || 0;
      const right = value.right || 0;
      const root = document.documentElement.style;
      root.setProperty("--ux29-safe-top", `max(${top}px, env(safe-area-inset-top, 0px))`);
      root.setProperty("--ux29-safe-bottom", `max(${bottom}px, env(safe-area-inset-bottom, 0px))`);
      root.setProperty("--ux29-safe-left", `max(${left}px, env(safe-area-inset-left, 0px))`);
      root.setProperty("--ux29-safe-right", `max(${right}px, env(safe-area-inset-right, 0px))`);
    }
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

  function handleBack() {
    const openDialog = [...document.querySelectorAll("dialog[open]")].pop();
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
    applyInset("safeAreaInset");
    applyInset("contentSafeAreaInset");
    tg.onEvent?.("safeAreaChanged", () => {
      applyInset("safeAreaInset");
      applyInset("contentSafeAreaInset");
      syncViewport();
    });
    tg.onEvent?.("contentSafeAreaChanged", () => {
      applyInset("contentSafeAreaInset");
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