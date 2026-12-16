"""Shared CRM infrastructure: database, transactions, auth, outbox, messaging.

The business modules under ``services.crm.modules`` depend on this layer, never on
transport adapters. Code is migrated here from ``bot/`` incrementally.
"""
