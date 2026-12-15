#!/usr/bin/env python3
"""Concurrent processes writing the same CRM object lose no changes.

Six separate processes each append their own marker to one application's panel state in a
CRM transaction, all at once. Every marker must be present afterwards.

Needs CRM_DATABASE_URL (initialized) and CRM_TEST_DATABASE=1.
"""
import asyncio
import os
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot import crm_db
from bot.crm_unit_of_work import transaction
from bot.storage import store

WRITERS = 6
ROUNDS = 3

WRITER = """
import asyncio, os, sys
sys.path.insert(0, os.environ["REPO_ROOT"])
from bot.crm_unit_of_work import transaction
from bot.storage import store

APP_ID, MARKER, ROUNDS = os.environ["APP_ID"], os.environ["MARKER"], int(os.environ["ROUNDS"])


async def main():
    for round_number in range(ROUNDS):
        async with transaction():
            app = store.applications[APP_ID]
            app.manager_panel.setdefault("probe", []).append(f"{MARKER}-{round_number}")


asyncio.run(main())
"""


async def create_shared_application(customer: int) -> str:
    async with transaction():
        return store.create_application(customer).id


async def read_probe(app_id: str) -> list[str]:
    async with transaction():
        return list(store.applications[app_id].manager_panel.get("probe", []))


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test writes a draft and probe markers")
    crm_db.init_crm_db()
    customer = random.randint(1_000_000_000, 2_000_000_000)
    app_id = asyncio.run(create_shared_application(customer))

    processes = []
    for index in range(WRITERS):
        env = dict(os.environ)
        env.update({"REPO_ROOT": str(ROOT), "APP_ID": app_id, "MARKER": f"w{index}", "ROUNDS": str(ROUNDS)})
        processes.append(subprocess.Popen([sys.executable, "-c", WRITER], cwd=ROOT, env=env,
                                          stderr=subprocess.PIPE))
    for process in processes:
        _, stderr = process.communicate(timeout=600)
        assert process.returncode == 0, stderr.decode()[-2000:]

    probe = asyncio.run(read_probe(app_id))
    expected = {f"w{index}-{round_number}" for index in range(WRITERS) for round_number in range(ROUNDS)}
    assert len(probe) == len(set(probe)) == WRITERS * ROUNDS, (len(probe), len(set(probe)))
    assert set(probe) == expected, sorted(expected - set(probe))
    print(f"OK: {WRITERS} concurrent processes x {ROUNDS} rounds: all {len(expected)} writes persisted")


if __name__ == "__main__":
    main()
