#!/usr/bin/env python3
"""Host-level monitoring and Telegram delivery independent of CRM availability."""
import argparse
from datetime import datetime, timezone
import fcntl
import http.client
import json
import os
import re
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import time
import urllib.request


def command(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError("Command failed: " + args[0])
    return result.stdout.strip()


def collect(config):
    errors = []
    for service in config["services"]:
        try:
            state = json.loads(command([
                "docker", "inspect", "--format", "{{json .State}}", service,
            ]))
            if not state["Running"] or state.get("Health", {}).get("Status", "healthy") != "healthy":
                errors.append(f"Сервис {service} недоступен")
        except (RuntimeError, ValueError, subprocess.TimeoutExpired):
            errors.append(f"Не удалось проверить {service}")
    for url in config.get("urls", []):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                if json.load(response).get("status") != "ready":
                    errors.append(f"Проверка готовности не пройдена: {url}")
        except Exception:
            errors.append(f"Недоступен адрес {url}")
    for endpoint in config.get("tls_endpoints", []):
        try:
            with socket.create_connection((endpoint["host"], 443), timeout=10) as raw:
                with ssl.create_default_context().wrap_socket(
                    raw, server_hostname=endpoint["server_name"],
                ) as connection:
                    expiry = ssl.cert_time_to_seconds(connection.getpeercert()["notAfter"])
            if expiry - time.time() < 14 * 86400:
                errors.append(f'Сертификат {endpoint["server_name"]} истекает менее чем через 14 дней')
        except (OSError, ValueError, KeyError):
            errors.append(f'Не удалось проверить сертификат {endpoint["server_name"]}')
    disk = shutil.disk_usage("/")
    if disk.used / disk.total >= 0.85:
        errors.append(f"Диск заполнен на {disk.used / disk.total:.0%}")
    marker = Path(config["backup_marker"])
    for filename, message in {
        'offsite-failure': 'Ошибка создания внешней резервной копии',
        'sync-failure': 'Ошибка обновления резервного сервера',
        'restore-in-progress': 'Восстановление резервного сервера ещё не завершено',
    }.items():
        status_file = marker.parent / filename
        if status_file.exists() and (filename != 'restore-in-progress'
                                     or time.time() - status_file.stat().st_mtime > 900):
            errors.append(message)
    try:
        stamp = datetime.strptime(marker.read_text().strip(), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        if age > config.get("backup_max_age_seconds", 25200):
            errors.append(f"Последняя резервная копия старше {age / 3600:.1f} ч")
    except (OSError, ValueError):
        errors.append("Отсутствует отметка успешного резервирования")
    try:
        version = command(["docker", "exec", "telegram-crm-ufs-clamav-1", "clamscan", "--version"])
        stamp = datetime.strptime(version.split("/", 2)[2], "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - stamp).total_seconds() > 3 * 86400:
            errors.append("Антивирусные сигнатуры старше трёх дней")
    except (RuntimeError, ValueError, IndexError, subprocess.TimeoutExpired):
        errors.append("Не удалось определить возраст антивирусных сигнатур")
    return sorted(errors)


def send(config, message):
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=15)
    if config.get("telegram_ip"):
        raw = socket.create_connection((config["telegram_ip"], 443), timeout=15)
        connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname="api.telegram.org")
    try:
        payload = json.dumps({"chat_id": config["chat_id"], "text": message})
        connection.request("POST", f'/bot{config["bot_token"]}/sendMessage', payload,
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status != 200 or not result.get("ok"):
            raise RuntimeError("Telegram notification delivery failed")
    finally:
        connection.close()


def update_state(previous, errors, now):
    state = dict(previous)
    state["failures"] = previous.get("failures", 0) + 1 if errors else 0
    alert = errors and state["failures"] >= 3
    # Compare conditions independently of changing measurements in their text.
    def conditions(messages):
        return sorted(re.sub(r"\d+(?:\.\d+)?", "#", message)
                      if message.startswith(("Последняя резервная копия старше ", "Диск заполнен на "))
                      else message for message in messages)

    changed = conditions(errors) != conditions(previous.get("reported_errors", []))
    reminder = now - previous.get("reported_at", 0) >= 21600
    recovery = not errors and bool(previous.get("reported_errors"))
    return state, bool((alert and (changed or reminder)) or recovery)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    if args.test:
        send(config, f'Мониторинг {config["name"]} подключён. Это проверочное сообщение.')
        print("Notification delivered")
        return
    state_path = Path(config["state_path"])
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.with_suffix(".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        errors = collect(config)
        print(json.dumps({"name": config["name"], "errors": errors}, ensure_ascii=False))
        if args.check_only:
            return
        previous = json.loads(state_path.read_text()) if state_path.exists() else {}
        now = time.time()
        state, notify = update_state(previous, errors, now)
        if notify:
            message = "\n".join(errors) if errors else "Проверки снова проходят успешно."
            send(config, f'{config["name"]}\n{message}')
            state.update(reported_errors=errors, reported_at=now)
        temporary = state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state))
        temporary.replace(state_path)


if __name__ == "__main__":
    main()
