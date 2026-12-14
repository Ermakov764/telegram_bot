#!/usr/bin/env python3
"""Verify CRM migration by default. --apply commits the verified transaction."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import crm_db
from bot.crm_migration import import_and_verify, legacy_postgres_payload
from bot.crm_unit_of_work import acquire_database_lock


async def run(args):
    crm_db.init_crm_db()
    with crm_db.session() as db, db.begin():
        await acquire_database_lock(db)
        if args.source == "empty":
            from sqlalchemy import select
            from bot.storage import CRMState

            for model in (crm_db.ApplicationEntity, crm_db.OrderEntity, crm_db.WorkTaskEntity, crm_db.StoreAuxRow):
                if db.scalar(select(model).limit(1)) is not None:
                    raise ValueError("An empty import requires an empty CRM database")
            payload = CRMState().payload()
        else:
            payload = (json.loads(Path(args.json).read_text(encoding="utf-8")) if args.json
                       else legacy_postgres_payload(db, snapshot=args.source == "snapshot"))
        result = import_and_verify(db, payload)
        result["committed"] = args.apply
        if not args.apply:
            db.rollback()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--json", help="Explicit path to the legacy store.json")
    source.add_argument("--source", choices=["normalized", "snapshot", "empty"])
    parser.add_argument("--apply", action="store_true", help="Commit after reconciliation")
    asyncio.run(run(parser.parse_args()))
