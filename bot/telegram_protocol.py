"""Transport contract shared by Telegram polling and the CRM ingress."""

INGRESS_PATH = "/internal/v1/telegram/updates"
INGRESS_SCOPE = "telegram.update.ingest"
ALLOWED_UPDATES = ("message", "callback_query")


def update_actor(payload: dict) -> int | None:
    for kind in ALLOWED_UPDATES:
        event = payload.get(kind)
        if isinstance(event, dict):
            actor = event.get("from") or {}
            identifier = actor.get("id")
            if isinstance(identifier, int) and not isinstance(identifier, bool) and identifier > 0:
                return identifier
    return None
