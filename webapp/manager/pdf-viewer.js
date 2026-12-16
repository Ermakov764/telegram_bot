/* PDF.js canvas viewer for large PDFs in Telegram WebView (UFS-14). */
(() => {
  "use strict";

  const PDFJS_VER = "3.11.174";
  const scriptCache = new Map();

  function loadScript(url, isReady) {
    if (scriptCache.has(url)) return scriptCache.get(url);
    const p = new Promise((resolve, reject) => {
      if (isReady()) return resolve();
      const s = document.createElement("script");
      s.src = url;
      s.async = true;
      s.onload = () => (isReady() ? resolve() : reject(new Error("pdfjs load")));
      s.onerror = () => reject(new Error("pdfjs script"));
      document.head.appendChild(s);
    });
    scriptCache.set(url, p);
    return p;
  }

  const LOCAL_MAIN = "/manager-static/vendor/pdfjs/pdf.min.js";
  const LOCAL_WORKER = "/manager-static/vendor/pdfjs/pdf.worker.min.js";
  const CDN_MAIN = `https://cdn.jsdelivr.net/npm/pdfjs-dist@${PDFJS_VER}/build/pdf.min.js`;
  const CDN_WORKER = `https://cdn.jsdelivr.net/npm/pdfjs-dist@${PDFJS_VER}/build/pdf.worker.min.js`;

  async function ensurePdfJs() {
    try {
      await loadScript(LOCAL_MAIN, () => typeof globalThis.pdfjsLib !== "undefined");
      globalThis.pdfjsLib.GlobalWorkerOptions.workerSrc = LOCAL_WORKER;
    } catch {
      await loadScript(CDN_MAIN, () => typeof globalThis.pdfjsLib !== "undefined");
      globalThis.pdfjsLib.GlobalWorkerOptions.workerSrc = CDN_WORKER;
    }
    return globalThis.pdfjsLib;
  }

  /**
   * @param {HTMLElement} body
   * @param {Blob|ArrayBuffer} source
   * @param {{ maxPages?: number, fileName?: string }} opts
   */
  async function renderPdfCanvas(body, source, opts = {}) {
    const maxPages = opts.maxPages ?? 100;
    const fileName = opts.fileName || "document.pdf";
    body.replaceChildren();
    const wait = document.createElement("p");
    wait.className = "preview-note227";
    wait.textContent = "Разбор PDF (PDF.js)…";
    body.append(wait);

    const pdfjs = await ensurePdfJs();
    const buf = source instanceof Blob ? await source.arrayBuffer() : source;
    const pdf = await pdfjs.getDocument({ data: buf }).promise;

    body.replaceChildren();
    const status = document.createElement("p");
    status.className = "preview-note227";
    status.setAttribute("role", "status");
    status.textContent = `${pdf.numPages} стр. · ${fileName}`;
    const wrap = document.createElement("div");
    wrap.className = "preview-pdfjs-pages227";
    body.append(status, wrap);

    const scale =
      (window.innerWidth < 400 ? 0.9 : window.innerWidth < 720 ? 1.05 : 1.2) *
      Math.min(window.devicePixelRatio || 1, 2);
    const pagesToRender = Math.min(pdf.numPages, maxPages);

    for (let pageNum = 1; pageNum <= pagesToRender; pageNum += 1) {
      status.textContent = `Рендер ${pageNum} / ${pagesToRender} (всего ${pdf.numPages})…`;
      const page = await pdf.getPage(pageNum);
      const viewport = page.getViewport({ scale });
      const canvas = document.createElement("canvas");
      canvas.className = "preview-pdfjs-page227";
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      const ctx = canvas.getContext("2d");
      await page.render({ canvasContext: ctx, viewport }).promise;
      const cap = document.createElement("div");
      cap.className = "preview-pdfjs-cap227";
      cap.textContent = `стр. ${pageNum}`;
      const block = document.createElement("figure");
      block.append(canvas, cap);
      wrap.append(block);
    }

    if (pdf.numPages > pagesToRender) {
      status.textContent = `Показаны первые ${pagesToRender} из ${pdf.numPages} стр. Остальное — скачайте оригинал.`;
    } else {
      status.textContent = `${pdf.numPages} стр.`;
    }
  }

  globalThis.ManagerPdfViewer = { renderPdfCanvas, ensurePdfJs };
})();