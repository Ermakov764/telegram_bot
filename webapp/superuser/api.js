(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  const { request, initData } = window.SharedAPI.createClient("/api/superuser");

  function saveBlob(blob, name) {
    window.FileDownload.saveBlob(blob, name || "report", 5000);
  }

  async function download(path, name) {
    const blob = await request(path, { blob: true });
    const filename = name || "report";
    saveBlob(blob, filename);
    return { blob, filename, size: blob.size };
  }

  window.OwnerAPI = { request, download, saveBlob, initData };
  if (tg) {
    try {
      tg.ready();
      tg.expand?.();
      tg.setHeaderColor?.("secondary_bg_color");
      tg.enableClosingConfirmation?.();
    } catch {
      /* Telegram host may be partial */
    }
  }
})();
