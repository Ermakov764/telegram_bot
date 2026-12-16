/* Signed Telegram launch data remains in memory and travels in API headers. */
(() => {
  "use strict";
  let launchData = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";

  function initData() {
    const direct = window.Telegram?.WebApp?.initData;
    if (direct) launchData = direct;
    return launchData;
  }

  async function ready() {
    for (let attempt = 0; attempt < 20 && !initData(); attempt += 1) {
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    return initData();
  }

  // Preserve the signed session when moving between the two administrative panels.
  document.addEventListener("click", event => {
    const link = event.target.closest?.("a[href]");
    if (!link || !initData()) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || !["/admin", "/owner", "/superuser"].includes(url.pathname)) return;
    const hash = new URLSearchParams(url.hash.slice(1));
    hash.set("tgWebAppData", initData());
    url.hash = hash.toString();
    link.href = url.href;
  });

  window.TelegramAuth = { initData, ready };
})();
