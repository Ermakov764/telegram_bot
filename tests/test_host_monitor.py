import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('host_monitor', Path(__file__).parents[1] / 'deploy/vps/monitor.py')
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def test_backup_age_changes_do_not_repeat_alert():
    previous = {'failures': 10, 'reported_errors': ['Последняя резервная копия старше 8.5 ч'], 'reported_at': 100}
    errors = ['Последняя резервная копия старше 9.5 ч']
    assert monitor.update_state(previous, errors, 400)[1] is False
    assert monitor.update_state(previous, errors, 21700)[1] is True
    assert monitor.update_state(previous, [], 400)[1] is True
    assert monitor.update_state(previous, errors + ['Сервис crm недоступен'], 400)[1] is True
