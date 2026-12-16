"""Translate financial facts into an immutable, balanced RUB journal."""
from sqlalchemy import select

from bot.crm_core_models import FinancialSource
from bot.crm_repositories import FinancialLedger
from bot.domain_errors import DomainError, ErrorCode

ACCOUNTS = {
    "customer_receipt": ("cash", "customer_funds"),
    "customer_refund": ("customer_funds", "cash"),
    "executor_payout": ("executor_payable", "cash"),
    "executor_accrual": ("executor_expense", "executor_payable"),
    "manager_payout": ("manager_payable", "cash"),
    "manager_accrual": ("manager_expense", "manager_payable"),
    "advertising_payment": ("advertising_expense", "cash"),
    "other_actual_expense": ("other_expense", "cash"),
}


def financial_facts(state, *, scope=None):
    from bot.owner_analytics import _receipt_rows

    if scope is None:
        from bot.owner_analytics import _payment_operations

        facts = _payment_operations(state)
    else:
        # Scoped view: only receipts/refunds of the affected applications. Global
        # facts (payouts, accruals, expenses, advertising) are owned by the full
        # transaction and must be left untouched by a scoped reconciliation.
        facts = _receipt_rows(state, scope=scope)
    payouts = {str(row.get("id")): row for row in state.executor_payouts}
    managers = {str(row.get("id")): row for row in state.owner_manager_payouts}
    for fact in facts:
        if fact["type"] == "executor_payout":
            payout = payouts.get(str(fact["reference"]), {})
            fact["party_id"] = payout.get("executor_telegram_id") or payout.get("executor_id")
        elif fact["type"] == "manager_payout":
            payout = managers.get(fact["id"].removeprefix("manager_payout:"), {})
            fact["party_id"] = payout.get("manager_id")
    if scope is None:
        for kind, collection, party_key in (("manager_accrual", state.owner_accruals, "manager_id"),
                                             ("executor_accrual", state.executor_payouts, "executor_telegram_id")):
            for row in collection:
                amount = int(row.get("amount_kopecks") or 0)
                if row.get("state", row.get("status")) in {"reversed", "cancelled"}:
                    amount = 0
                facts.append({"id": f"{kind}:{row['id']}", "type": kind, "amount_kopecks": amount,
                              "actual_at": row.get("created_at"), "actor_id": row.get("created_by"),
                              "party_id": row.get(party_key) or row.get("executor_id"),
                              "order_id": row.get("order_id"), "app_id": None})
    return facts


def _journal_values(fact):
    debit, credit = ACCOUNTS[fact["type"]]
    amount = int(fact["amount_kopecks"])
    if amount < 0:
        debit, credit = credit, debit
    return {"operation_type": fact["type"], "amount_kopecks": abs(amount), "debit": debit,
            "credit": credit, "occurred_at": fact.get("actual_at") or "unknown",
            "party_id": str(fact["party_id"]) if fact.get("party_id") is not None else None,
            "application_id": fact.get("app_id"),
            "details": {"actor_id": fact.get("actor_id"), "order_id": fact.get("order_id"),
                        "source_id": fact["id"], "currency": "RUB"}}


def synchronize(db, state, *, scope=None):
    """Record explicit reversals on corrections; never rewrite posted operations."""
    ledger = FinancialLedger(db)
    prior = {row.id: row for row in db.scalars(select(FinancialSource))}
    current = {row["id"]: _journal_values(row) for row in financial_facts(state, scope=scope)}
    if scope is None:
        missing = set(prior) - set(current)
    else:
        scoped = set(scope)
        in_scope_prior = {
            identifier for identifier, source in prior.items()
            if str(source.body.get("application_id") or "") in scoped
        }
        missing = in_scope_prior - set(current)
    if missing:
        raise DomainError(ErrorCode.CONFLICT, "Нельзя удалить проведённую финансовую операцию. Оформите корректировку.")
    for identifier, values in current.items():
        source = prior.get(identifier)
        if source and source.body == values:
            continue
        version = source.version + 1 if source else 1
        if source and source.body["amount_kopecks"]:
            reversal = {**source.body, "debit": source.body["credit"], "credit": source.body["debit"],
                        "details": {**source.body["details"], "reversal_of_version": source.version}}
            ledger.post(source_key=f"{identifier}:{version}:reversal", **reversal)
        if values["amount_kopecks"]:
            ledger.post(source_key=f"{identifier}:{version}", **values)
        if source:
            source.body, source.version = values, version
        else:
            db.add(FinancialSource(id=identifier, version=version, body=values))
    db.flush()
