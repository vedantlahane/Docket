"""add document dhash, watermark metadata, claim gstin and matched rule

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13 22:55:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add perceptual dhash/watermark columns on claim_documents and GSTIN/matched_rule_id on claims."""
    with op.batch_alter_table("claim_documents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("image_dhash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("document_status", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("document_status_evidence", sa.Text(), nullable=True))
        batch_op.create_index(batch_op.f("ix_claim_documents_image_dhash"), ["image_dhash"], unique=False)

    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.add_column(sa.Column("vendor_gstin", sa.String(length=15), nullable=True))
        batch_op.add_column(sa.Column("buyer_gstin", sa.String(length=15), nullable=True))
        batch_op.add_column(sa.Column("matched_rule_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Revert claim_documents and claims schema additions."""
    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.drop_column("matched_rule_id")
        batch_op.drop_column("buyer_gstin")
        batch_op.drop_column("vendor_gstin")

    with op.batch_alter_table("claim_documents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_claim_documents_image_dhash"))
        batch_op.drop_column("document_status_evidence")
        batch_op.drop_column("document_status")
        batch_op.drop_column("image_dhash")
