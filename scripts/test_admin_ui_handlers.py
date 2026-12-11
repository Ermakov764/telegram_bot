#!/usr/bin/env python3
"""Static regression guard: every administrator button must have a real handler."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADMIN = (ROOT / "webapp" / "admin_v1" / "admin.js").read_text(encoding="utf-8")


def main() -> None:
    actions = set(re.findall(r'btn\("([A-Za-z0-9_-]+)"', ADMIN))
    actions |= set(re.findall(r'data-ad="([A-Za-z0-9_-]+)"', ADMIN))
    handlers = set(re.findall(r'case "([A-Za-z0-9_-]+)"', ADMIN))
    missing = sorted(actions - handlers)
    assert not missing, f"buttons without handlers: {missing}"
    required = {
        "archive",
        "bulkBeginOne",
        "bulkWizardBack",
        "bulkWizardReview",
        "bulkWizardSubmit",
        "dlgBack",
        "finNoteSave",
        "finFilter",
        "handoffCreate",
        "handoffNew",
        "handoffPreview",
        "notices",
        "noticesReadAll",
        "rowMenu",
        "settingsSave",
    }
    assert required <= handlers, f"missing critical handlers: {sorted(required - handlers)}"
    bulk_case = re.search(r'case "bulk":(.*?)break;', ADMIN, re.S)
    assert bulk_case and "beginBulk(" in bulk_case.group(1), "bulk route must honour its argument"
    assert len(re.findall(r"beginBulk\(", ADMIN)) >= 2, "bulk wizard must be reachable"
    print(f"PASS: {len(actions)} admin UI actions, all have a handler")


if __name__ == "__main__":
    main()
