"""UFS retention / legal hold columns (UFS-19, UFS-21).

Revision ID: 20251209_0002
Revises: 20251209_0001
"""

from alembic import op
import sqlalchemy as sa

revision = "20251209_0002"
down_revision = "20251209_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Idempotent for dev DBs created via create_all() before this revision existed.
    op.execute(
        "ALTER TABLE files ADD COLUMN IF NOT EXISTS legal_hold BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE files ADD COLUMN IF NOT EXISTS retention_until TIMESTAMPTZ")


def downgrade() -> None:
    op.drop_column("files", "retention_until")
    op.drop_column("files", "legal_hold")