(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  window.AdminAPI = window.SharedAPI.createClient("/api/admin", { sendFalsyBody: false });
  if (tg) {
    try {
      tg.ready();
      tg.expand?.();
    } catch {
      /* ignore */
    }
  }
})();
