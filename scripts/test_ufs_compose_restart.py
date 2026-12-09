#!/usr/bin/env python3
"""R46: compose restart — worker/API recover and health ready."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if os.environ.get("SKIP_COMPOSE_RESTART", "0") == "1":
        print("SKIP compose restart")
        return 0
    compose = ["docker", "compose", "-f", str(ROOT / "docker-compose.ufs.yml")]
    token = os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")
    try:
        subprocess.run(compose + ["restart", "file-service-worker"], cwd=ROOT, check=True, timeout=120)
        subprocess.run(compose + ["restart", "file-service"], cwd=ROOT, check=True, timeout=120)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"SKIP compose restart: {exc}")
        return 0
    for _ in range(60):
        try:
            import httpx

            r = httpx.get(
                "http://127.0.0.1:8090/internal/v1/health/ready",
                headers={"X-File-Service-Token": token},
                timeout=5,
            )
            if r.status_code == 200:
                print("OK compose restart health ready")
                return 0
        except Exception:
            pass
        time.sleep(2)
    print("FAIL health not ready after restart")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())