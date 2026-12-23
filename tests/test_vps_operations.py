"""Regression checks for retention and alert suppression."""
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path


def load_script(name):
    path = Path(__file__).resolve().parents[1] / "deploy/vps" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_retention_preserves_recent_and_coalesces_old_snapshots():
    module = load_script("backup-retention")
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    stamps = [(now - timedelta(hours=hours)).strftime("%Y%m%dT%H%M%SZ")
              for hours in range(0, 250 * 24, 6)]
    keep = module.retained_snapshots(stamps, now)
    assert stamps[0] in keep
    assert set(stamps[:29]).issubset(keep)
    assert len([stamp for stamp in keep if stamp.startswith("20261210")]) == 1
    assert len([stamp for stamp in keep if stamp.startswith("202610")]) == 1
    assert not any(stamp.startswith("202605") for stamp in keep)


def test_monitor_requires_three_failures_and_sends_recovery():
    module = load_script("monitor")
    state = {}
    for expected in [False, False, True]:
        state, notify = module.update_state(state, ["unavailable"], 100000)
        assert notify == expected
    state.update(reported_errors=["unavailable"], reported_at=100000)
    state, notify = module.update_state(state, ["unavailable"], 100060)
    assert not notify
    state, notify = module.update_state(state, [], 100120)
    assert notify
    assert state["failures"] == 0
