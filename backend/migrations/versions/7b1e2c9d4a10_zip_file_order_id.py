"""files.order_id: a ZIP of a whole order (V2) belongs to the order, not to one item

Revision ID: 7b1e2c9d4a10
Revises: 4c09f0fd1dc2
Create Date: 2026-12-24 18:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7b1e2c9d4a10'
down_revision: str | Sequence[str] | None = '4c09f0fd1dc2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('files', sa.Column('order_id', sa.String(length=32), nullable=True))
    op.create_foreign_key('fk_files_order_id', 'files', 'orders', ['order_id'], ['id'])
    op.create_index(op.f('ix_files_order_id'), 'files', ['order_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_files_order_id'), table_name='files')
    op.drop_constraint('fk_files_order_id', 'files', type_='foreignkey')
    op.drop_column('files', 'order_id')
