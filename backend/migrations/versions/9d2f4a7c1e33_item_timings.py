"""order_items.timings and upload_key (docs/plan-ui-speed.md, phases 1 and 2)

- timings: milliseconds per step of the last file check
- upload_key: the Idempotency-Key of the last upload, so a retried upload never runs twice

Revision ID: 9d2f4a7c1e33
Revises: 7b1e2c9d4a10
Create Date: 2026-12-24 20:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '9d2f4a7c1e33'
down_revision: str | Sequence[str] | None = '7b1e2c9d4a10'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('order_items', sa.Column('timings', sa.JSON(), nullable=True))
    op.add_column('order_items', sa.Column('upload_key', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('order_items', 'upload_key')
    op.drop_column('order_items', 'timings')
