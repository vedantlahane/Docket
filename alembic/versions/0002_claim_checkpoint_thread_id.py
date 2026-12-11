"""add claim checkpoint_thread_id

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 21:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add checkpoint_thread_id column and index on claims."""
    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.add_column(sa.Column("checkpoint_thread_id", sa.String(length=128), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_claims_checkpoint_thread_id"), ["checkpoint_thread_id"], unique=False
        )


def downgrade() -> None:
    """Remove checkpoint_thread_id column and index from claims."""
    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_claims_checkpoint_thread_id"))
        batch_op.drop_column("checkpoint_thread_id")
