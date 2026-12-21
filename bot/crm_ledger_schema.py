"""Database-enforced immutability and balanced postings for the financial journal."""
from sqlalchemy import text


IMMUTABLE_FUNCTION = """
CREATE OR REPLACE FUNCTION crm_reject_journal_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Posted financial journal rows are immutable; record a reversal';
END;
$$ LANGUAGE plpgsql
"""
BALANCED_FUNCTION = """
CREATE OR REPLACE FUNCTION crm_require_balanced_operation() RETURNS trigger AS $$
DECLARE
    posting_count integer;
    total bigint;
BEGIN
    SELECT count(*), coalesce(sum(CASE WHEN side = 'debit' THEN amount_kopecks
                                     ELSE -amount_kopecks END), 0)
      INTO posting_count, total
      FROM crm_financial_postings WHERE operation_id = NEW.id;
    IF posting_count <> 2 OR total <> 0 THEN
        RAISE EXCEPTION 'Financial operation % must have two balanced postings', NEW.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""


def install_ledger_guards(engine):
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(718420034)"))
        connection.execute(text(IMMUTABLE_FUNCTION))
        connection.execute(text(BALANCED_FUNCTION))
        for table in ("crm_financial_operations", "crm_financial_postings"):
            name = table + "_immutable"
            if not connection.scalar(text("SELECT 1 FROM pg_trigger WHERE tgname = :name"), {"name": name}):
                connection.execute(text(f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table} "
                                        "FOR EACH ROW EXECUTE FUNCTION crm_reject_journal_mutation()"))
        name = "crm_financial_operation_balanced"
        if not connection.scalar(text("SELECT 1 FROM pg_trigger WHERE tgname = :name"), {"name": name}):
            connection.execute(text(f"CREATE CONSTRAINT TRIGGER {name} AFTER INSERT ON crm_financial_operations "
                                    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
                                    "EXECUTE FUNCTION crm_require_balanced_operation()"))
