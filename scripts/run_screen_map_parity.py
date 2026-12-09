#!/usr/bin/env python3
"""Validate SCREEN_MAP production markers + UI parity hooks (UFS-23)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "Universal_File_Service_V1" / "tests" / "screen_map_production.json"

TOOLS_HOOKS = {
    "S12": ["ufsDiffDialog", "dataset.ufsDiff", "ufs-compare-split"],
    "S14": ["ufsManifestDialog", "data-ufs-manifest-freeze"],
    "S23": ["ufsSemanticDialog", "data-ufs-semantic"],
    "S25": ["ufsCompletenessDialog", "data-ufs-completeness"],
    "S06": ["mountSpreadsheetPreview"],
}

UI_HOOKS = {
    "S03": ["tagPreviewScreen", "dataset.screenMap", "uxPreviewGeneration"],
    "S04": ["renderPdfVisual", "PDF_EMBED_MAX_BYTES"],
    "S05": ["SERVER_OFFICE_PREVIEW_RE", '"S05"'],
    "S06": ["mountSpreadsheetPreview", "manager-sheet-preview"],
    "S07": ["preview-image227", "preview-ocr227", "SERVER_IMAGE_PREVIEW_RE"],
    "S08": ["manager-zip-preview", "entry_count"],
    "S09": ["preview.text", 'preview?.kind === "html"'],
    "S10": ["preview-media227", "preview?.kind === \"media\""],
}

GATEWAY_HOOKS = {
    "archive": ["preview_kind == \"archive\"", '"kind": "zip"'],
    "image": ['"kind": "image"', "derivative=thumbnail"],
    "media": ['"kind": "media"', "media_type"],
    "sheet": ["fetch_sheet_cells", "next_cursor"],
}


def main() -> int:
    if not MAP_PATH.is_file():
        print("FAIL: screen_map_production.json missing")
        return 1
    data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    screens = data.get("screens", [])
    if len(screens) != 25:
        print(f"FAIL: expected 25 screens, got {len(screens)}")
        return 1

    failed = []
    for screen in screens:
        markers = screen.get("markers", [])
        paths = [ROOT / p for p in screen.get("paths", [])]
        blob = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in paths if p.is_file())
        miss = [m for m in markers if m not in blob]
        if miss:
            failed.append(f"{screen.get('id')}: markers {miss}")

    integ = (ROOT / "webapp/manager_v2/integration.js").read_text(encoding="utf-8")
    for sid, hooks in UI_HOOKS.items():
        miss = [h for h in hooks if h not in integ]
        if miss:
            failed.append(f"{sid}: ui {miss}")

    tools = (ROOT / "webapp/manager_v2/ufs_tools.js").read_text(encoding="utf-8")
    api_js = (ROOT / "webapp/manager_v2/api.js").read_text(encoding="utf-8")
    for sid, hooks in TOOLS_HOOKS.items():
        miss = [h for h in hooks if h not in tools and h not in integ and h not in api_js]
        if miss:
            failed.append(f"{sid}: tools {miss}")

    client = (ROOT / "bot/file_service_client.py").read_text(encoding="utf-8")
    for name, hooks in GATEWAY_HOOKS.items():
        miss = [h for h in hooks if h not in client]
        if miss:
            failed.append(f"gateway/{name}: {miss}")

    if failed:
        print("SCREEN_MAP parity FAIL:")
        for line in failed:
            print(" -", line)
        return 1
    print("SCREEN_MAP parity PASS: 25 screens + viewer UFS hooks")
    return 0


if __name__ == "__main__":
    sys.exit(main())