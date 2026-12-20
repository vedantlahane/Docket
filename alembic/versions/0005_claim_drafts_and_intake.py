"""Add claim_drafts, claim_draft_documents, and intake_messages tables.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20 23:05:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "claim_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("category", sa.String(length=64), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("vendor_name", sa.String(length=200), nullable=True),
        sa.Column("invoice_number", sa.String(length=100), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("subtotal", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("tax_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("department", sa.String(length=80), nullable=True),
        sa.Column("cost_center_code", sa.String(length=64), nullable=True),
        sa.Column("vendor_gstin", sa.String(length=15), nullable=True),
        sa.Column("buyer_gstin", sa.String(length=15), nullable=True),
        sa.Column("line_items_json", sa.JSON(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("declarations_json", sa.JSON(), nullable=False),
        sa.Column("field_provenance_json", sa.JSON(), nullable=False),
        sa.Column("discrepancies_json", sa.JSON(), nullable=False),
        sa.Column("duplicate_warnings_json", sa.JSON(), nullable=False),
        sa.Column("config_version_id", sa.Uuid(), nullable=True),
        sa.Column("config_version", sa.Integer(), nullable=True),
        sa.Column("submitted_claim_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active','submitted','discarded')",
            name="ck_claim_drafts_valid_status",
        ),
        sa.CheckConstraint("length(currency) = 3", name="ck_claim_drafts_currency_len"),
        sa.ForeignKeyConstraint(["config_version_id"], ["org_config_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_claim_id"], ["claims.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_claim_drafts_category", "claim_drafts", ["category"], unique=False)
    op.create_index("ix_claim_drafts_expires_at", "claim_drafts", ["expires_at"], unique=False)
    op.create_index("ix_claim_drafts_owner_id", "claim_drafts", ["owner_id"], unique=False)
    op.create_index("ix_claim_drafts_status", "claim_drafts", ["status"], unique=False)
    op.create_index("ix_claim_drafts_tenant_id", "claim_drafts", ["tenant_id"], unique=False)
    op.create_index(
        "ix_claim_drafts_tenant_owner_status",
        "claim_drafts",
        ["tenant_id", "owner_id", "status"],
        unique=False,
    )

    op.create_table(
        "claim_draft_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_checksum", sa.String(length=64), nullable=False),
        sa.Column("image_dhash", sa.String(length=64), nullable=True),
        sa.Column("document_type", sa.String(length=48), nullable=False, server_default="invoice"),
        sa.Column("document_status", sa.String(length=32), nullable=True),
        sa.Column("document_status_evidence", sa.Text(), nullable=True),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("ocr_engine", sa.String(length=64), nullable=True),
        sa.Column("ocr_confidence", sa.Float(), nullable=True),
        sa.Column("ocr_payload_json", sa.JSON(), nullable=False),
        sa.Column("ocr_warnings_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["draft_id"], ["claim_drafts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key"),
    )
    op.create_index("ix_claim_draft_documents_draft_id", "claim_draft_documents", ["draft_id"], unique=False)
    op.create_index(
        "ix_claim_draft_documents_image_dhash", "claim_draft_documents", ["image_dhash"], unique=False
    )
    op.create_index(
        "ix_claim_draft_documents_sha256_checksum",
        "claim_draft_documents",
        ["sha256_checksum"],
        unique=False,
    )
    op.create_index(
        "ix_claim_draft_documents_tenant_id", "claim_draft_documents", ["tenant_id"], unique=False
    )

    op.create_table(
        "intake_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("widgets_json", sa.JSON(), nullable=False),
        sa.Column("citations_json", sa.JSON(), nullable=False),
        sa.Column("extracted_patch_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["draft_id"], ["claim_drafts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intake_messages_draft_id", "intake_messages", ["draft_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_intake_messages_draft_id", table_name="intake_messages")
    op.drop_table("intake_messages")

    op.drop_index("ix_claim_draft_documents_tenant_id", table_name="claim_draft_documents")
    op.drop_index("ix_claim_draft_documents_sha256_checksum", table_name="claim_draft_documents")
    op.drop_index("ix_claim_draft_documents_image_dhash", table_name="claim_draft_documents")
    op.drop_index("ix_claim_draft_documents_draft_id", table_name="claim_draft_documents")
    op.drop_table("claim_draft_documents")

    op.drop_index("ix_claim_drafts_tenant_owner_status", table_name="claim_drafts")
    op.drop_index("ix_claim_drafts_tenant_id", table_name="claim_drafts")
    op.drop_index("ix_claim_drafts_status", table_name="claim_drafts")
    op.drop_index("ix_claim_drafts_owner_id", table_name="claim_drafts")
    op.drop_index("ix_claim_drafts_expires_at", table_name="claim_drafts")
    op.drop_index("ix_claim_drafts_category", table_name="claim_drafts")
    op.drop_table("claim_drafts")
