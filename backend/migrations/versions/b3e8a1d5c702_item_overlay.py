"""order_items.overlay: numbers for the rulers drawn on the preview (docs/plan-ui-speed.md, phase 3)

Revision ID: b3e8a1d5c702
Revises: 9d2f4a7c1e33
Create Date: 2026-12-24 21:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b3e8a1d5c702'
down_revision: str | Sequence[str] | None = '9d2f4a7c1e33'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('order_items', sa.Column('overlay', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('order_items', 'overlay')
