(() => {
  "use strict";

  function saveBlob(blob, filename, revokeAfterMs = 30000) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), revokeAfterMs);
    }
  }

  window.FileDownload = { saveBlob };
})();
