"""rate_hits: request limits shared by every API process (docs/plan-ui-speed.md, phase 4)

Revision ID: c71f0e2b9a44
Revises: b3e8a1d5c702
Create Date: 2026-12-24 22:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c71f0e2b9a44'
down_revision: str | Sequence[str] | None = 'b3e8a1d5c702'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'rate_hits',
        sa.Column('key', sa.String(200), nullable=False),
        sa.Column('until', sa.BigInteger(), nullable=False),  # epoch seconds when the window ends
        sa.Column('n', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('key', 'until'),
    )
    op.create_index('ix_rate_hits_until', 'rate_hits', ['until'])


def downgrade() -> None:
    op.drop_index('ix_rate_hits_until', table_name='rate_hits')
    op.drop_table('rate_hits')
