"""Scripted tests: route the global store of every loaded bot module to an in-memory store.

Modules bind ``store`` by name at import time, so reassigning ``bot.storage.store`` alone
leaves them on the PostgreSQL-backed proxy, which requires an active CRM transaction.
"""
import sys

from bot import storage


def use_memory_store():
    previous = storage.store
    store = storage.MemoryStore()
    storage.store = store
    for module in list(sys.modules.values()):
        if getattr(module, "store", None) is previous:
            module.store = store
    return store
