/* CRM-03 unified navigation stack (BackButton, Escape, backdrop, dirty). */
(() => {
  "use strict";
  /** @type {{ id: string, kind: string, close: (reason?: string) => void, dirtyCheck?: (reason?: string) => boolean | Promise<boolean> }[]} */
  const stack = [];

  function syncChrome() {
    window.ManagerViewport?.syncBackButton?.();
  }

  function register(entry) {
    if (!entry?.id || typeof entry.close !== "function") return;
    const idx = stack.findIndex((row) => row.id === entry.id);
    if (idx >= 0) stack.splice(idx, 1);
    stack.push(entry);
    syncChrome();
  }

  function insertRouteLayer(entry) {
    if (!entry?.id || typeof entry.close !== "function") return;
    unregister(entry.id);
    const dialogIdx = stack.findIndex((row) => row.kind === "dialog");
    if (dialogIdx < 0) stack.push(entry);
    else stack.splice(dialogIdx, 0, entry);
    syncChrome();
  }

  function unregister(id) {
    const idx = stack.findIndex((row) => row.id === id);
    if (idx >= 0) stack.splice(idx, 1);
    syncChrome();
  }

  function top() {
    return stack.length ? stack[stack.length - 1] : null;
  }

  async function requestClose(entry, reason = "back") {
    if (!entry) return false;
    if (entry.dirtyCheck) {
      const ok = await entry.dirtyCheck(reason);
      if (!ok) return true;
    }
    entry.close(reason);
    unregister(entry.id);
    return true;
  }

  async function back(reason = "back") {
    const entry = top();
    if (!entry) return false;
    return requestClose(entry, reason);
  }

  let lastFocus = null;

  function dialogDirtyConfirm(dialog) {
    if (dialog.dataset.ux29Dirty === "1") {
      return window.confirm("Закрыть без сохранения?");
    }
    const draft = document.getElementById("quoteDraftState");
    if (dialog.id === "modal" && draft) {
      const state = draft.textContent || "";
      if (state.includes("Сохранение") || state.includes("несохран")) {
        return window.confirm("Закрыть форму? Несохранённые изменения могут быть потеряны.");
      }
    }
    return true;
  }

  function bindDialogs() {
    const proto = HTMLDialogElement.prototype;
    const nativeShow = proto.showModal;
    const nativeClose = proto.close;
    proto.showModal = function showModalTracked() {
      lastFocus = document.activeElement;
      const dialog = this;
      if (dialog._navBackdropAbort) {
        dialog._navBackdropAbort.abort();
      }
      dialog._navBackdropAbort = new AbortController();
      nativeShow.call(dialog);
      dialog.addEventListener(
        "click",
        (event) => {
          if (event.target !== dialog) return;
          void back("backdrop");
        },
        { signal: dialog._navBackdropAbort.signal },
      );
      register({
        id: `dialog:${dialog.id || "anonymous"}`,
        kind: "dialog",
        dirtyCheck: () => dialogDirtyConfirm(dialog),
        close: () => {
          if (dialog.open) nativeClose.call(dialog);
        },
      });
    };
    proto.close = function closeTracked(...args) {
      if (this._navBackdropAbort) {
        this._navBackdropAbort.abort();
        this._navBackdropAbort = null;
      }
      nativeClose.apply(this, args);
      unregister(`dialog:${this.id || "anonymous"}`);
      if (lastFocus && typeof lastFocus.focus === "function" && lastFocus.isConnected) {
        try {
          lastFocus.focus();
        } catch {
          /* ignore */
        }
      }
      lastFocus = null;
    };
  }

  function syncRouteLayers() {
    unregister("layer:chat");
    unregister("layer:detail");
    if (typeof tab !== "undefined" && tab === "chat" && typeof selected !== "undefined" && selected) {
      insertRouteLayer({
        id: "layer:chat",
        kind: "chat",
        close: () => {
          if (typeof $("chatBack")?.click === "function") $("chatBack").click();
          else {
            tab = "overview";
            if (typeof render === "function") render();
          }
        },
      });
    } else if (typeof mobileDetail !== "undefined" && mobileDetail) {
      insertRouteLayer({
        id: "layer:detail",
        kind: "detail",
        close: () => {
          if ($("back")) $("back").click();
          else {
            mobileDetail = false;
            if (typeof render === "function") render();
          }
        },
      });
    }
  }

  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "Escape" || !stack.length) return;
      const entry = top();
      if (!entry || entry.kind !== "dialog") return;
      event.preventDefault();
      void back("escape");
    },
    true,
  );

  document.addEventListener(
    "cancel",
    (event) => {
      const dialog = event.target;
      if (!(dialog instanceof HTMLDialogElement) || !dialog.open) return;
      event.preventDefault();
      void back("escape");
    },
    true,
  );

  bindDialogs();

  const oldRender = typeof render === "function" ? render : null;
  if (oldRender) {
    render = function renderWithNavStack(...args) {
      const result = oldRender.apply(this, args);
      syncRouteLayers();
      return result;
    };
  } else {
    document.addEventListener("DOMContentLoaded", syncRouteLayers);
  }

  window.ManagerNavStack = Object.freeze({
    register,
    unregister,
    insertRouteLayer,
    top,
    back,
    requestClose,
    syncRouteLayers,
    depth: () => stack.length,
  });
})();