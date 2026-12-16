"""Compatibility entry point for installations using python -m bot."""
from services.telegram_service.app import main

__all__ = ["main"]
