#!/usr/bin/env bash
# Pin PDF.js into manager_v2 for offline/Telegram WebView (UFS-14).
set -euo pipefail
VER=3.11.174
DEST="$(dirname "$0")/../webapp/manager_v2/vendor/pdfjs"
mkdir -p "$DEST"
curl -fsSL "https://cdn.jsdelivr.net/npm/pdfjs-dist@${VER}/build/pdf.min.js" -o "$DEST/pdf.min.js"
curl -fsSL "https://cdn.jsdelivr.net/npm/pdfjs-dist@${VER}/build/pdf.worker.min.js" -o "$DEST/pdf.worker.min.js"
echo "OK vendored pdfjs ${VER} -> $DEST"