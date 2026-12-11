"""Human-readable identifiers in addition to immutable UUIDs.

The API contract (Doc 11) keeps UUIDs as technical identifiers.  Business
documents also use short identifiers from the source specification:

* customer: ``К000123`` (letter K + five sequence digits + control digit);
* executor: ``И000045``;
* order: ``КР-К000123-004`` (work type + customer + per-customer sequence);
* payment: ``П1`` ... ``ПN``.

The counters live in ``MemoryStore.sequences`` and are persisted together with
the rest of the JSON snapshot.
"""

from __future__ import annotations

from typing import Any

WORK_TYPE_PREFIX = {
    "lab": "ЛБ",
    "practice": "ПР",
    "coursework": "КР",
    "thesis_higher": "ДП",
    "thesis_spo": "ДП",
    "article_rinc": "СТ",
    "article_vak1": "СТ",
    "article_vak2": "СТ",
    "article_vak3": "СТ",
    "formatting": "ОФ",
}


def control_digit(value: int) -> int:
    """Return one control digit for the five-digit sequence.

    The source specification only requires a control digit and does not fix the
    algorithm.  A deterministic weighted sum is enough for human verification.
    """

    digits = f"{int(value):05d}"
    return sum((index + 1) * int(digit) for index, digit in enumerate(digits)) % 10


def party_code(prefix: str, sequence: int) -> str:
    sequence = max(1, int(sequence))
    return f"{prefix}{sequence:05d}{control_digit(sequence)}"


def _next_sequence(store: Any, key: str) -> int:
    sequences = getattr(store, "sequences", None)
    if sequences is None:
        sequences = {}
        setattr(store, "sequences", sequences)
    value = int(sequences.get(key) or 0) + 1
    sequences[key] = value
    return value


def customer_code(store: Any, telegram_id: int) -> str:
    party = getattr(store, "party_ids", None)
    if party is None:
        party = {}
        setattr(store, "party_ids", party)
    key = f"customer:{int(telegram_id)}"
    if key not in party:
        party[key] = party_code("К", _next_sequence(store, "customer"))
    return str(party[key])


def executor_code(store: Any, telegram_id: int) -> str:
    party = getattr(store, "party_ids", None)
    if party is None:
        party = {}
        setattr(store, "party_ids", party)
    key = f"executor:{int(telegram_id)}"
    if key not in party:
        party[key] = party_code("И", _next_sequence(store, "executor"))
    return str(party[key])


def ensure_application_identity(store: Any, app: Any) -> None:
    code = customer_code(store, app.customer_telegram_id)
    if not getattr(app, "customer_number", ""):
        app.customer_number = code


def order_number(store: Any, app: Any) -> str:
    ensure_application_identity(store, app)
    key = f"orders:{int(app.customer_telegram_id)}"
    sequences = getattr(store, "sequences", None) or {}
    sequence = int(sequences.get(key) or 0) + 1
    prefix = WORK_TYPE_PREFIX.get(getattr(app, "work_type_code", ""), "ЗК")
    return f"{prefix}-{app.customer_number}-{sequence:03d}"


def assign_order_number(store: Any, app: Any, order: Any) -> str:
    number = getattr(order, "number", "") or order_number(store, app)
    key = f"orders:{int(app.customer_telegram_id)}"
    sequences = getattr(store, "sequences", None)
    if sequences is None:
        sequences = {}
        setattr(store, "sequences", sequences)
    # order_number() already calculated the next value; persist it once.
    if not getattr(order, "number", ""):
        sequences[key] = int(sequences.get(key) or 0) + 1
        order.number = number
    return number


def payment_code(sequence: int) -> str:
    return f"П{max(1, int(sequence))}"


def order_display(order: Any) -> str:
    return getattr(order, "number", "") or str(getattr(order, "id", ""))[:8]


def application_display(app: Any) -> str:
    return getattr(app, "customer_number", "") or str(getattr(app, "id", ""))[:8]


def payment_comment(order: Any, sequence: int) -> str:
    return f"{order_display(order)} {payment_code(sequence)}"
