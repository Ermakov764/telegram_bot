"""Business modules must stay independent of transport adapters.

The operations under ``services/crm/modules`` accept plain data and persist
notification intent; they must not construct a Telegram client or reach into the
dialog handlers. This test pins that boundary so future edits keep the separation.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES_DIR = ROOT / "services" / "crm" / "modules"

FORBIDDEN_PREFIXES = (
    "aiogram",       # Telegram SDK
    "bot.handlers",  # dialog adapters translate Telegram messages into commands
    "bot.bot_client",  # Telegram client factory
    "fastapi",       # HTTP transport
)


def _module_files():
    if not MODULES_DIR.is_dir():
        return []
    return sorted(path for path in MODULES_DIR.rglob("*.py"))


def _imported_modules(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


@pytest.mark.parametrize(
    "path", _module_files(), ids=lambda p: str(p.relative_to(ROOT))
)
def test_business_module_has_no_transport_import(path: Path):
    for name in _imported_modules(path):
        assert not name.startswith(FORBIDDEN_PREFIXES), (
            f"{path.relative_to(ROOT)} imports {name!r}, which couples a business "
            "operation to a transport adapter. Handlers must translate messages "
            "into plain CRM commands instead."
        )
