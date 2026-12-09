"""Initial UFS schema (UFS-21).

Revision ID: 20251209_0001
Revises:
Create Date: 2025-12-09
"""

from alembic import op

revision = "20251209_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Schema created via models; revision records deploy step for production pipelines.
    # On empty DB, run: python -c "from app.db import init_db; init_db()" once, then stamp head,
    # or use autogenerate in CI against fresh PostgreSQL.
    pass


def downgrade() -> None:
    pass