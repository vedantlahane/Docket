"""Add config_proposals and config_proposal_items tables for Phase 3 compiler.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20 23:16:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "config_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("policy_version", sa.String(length=32), nullable=False),
        sa.Column("base_config_version_id", sa.Uuid(), nullable=True),
        sa.Column("base_config_version", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("compiler_engine", sa.String(length=32), nullable=False, server_default="deterministic"),
        sa.Column("source_chunk_hashes_json", sa.JSON(), nullable=False),
        sa.Column("diff_summary_json", sa.JSON(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_config_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft','partially_published','published','rejected')",
            name="ck_config_proposals_valid_status",
        ),
        sa.ForeignKeyConstraint(["base_config_version_id"], ["org_config_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["policy_id"], ["policies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["published_config_version_id"], ["org_config_versions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_config_proposals_policy_id", "config_proposals", ["policy_id"], unique=False)
    op.create_index("ix_config_proposals_status", "config_proposals", ["status"], unique=False)
    op.create_index("ix_config_proposals_tenant_id", "config_proposals", ["tenant_id"], unique=False)
    op.create_index(
        "ix_config_proposals_tenant_status", "config_proposals", ["tenant_id", "status"], unique=False
    )

    op.create_table(
        "config_proposal_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_type", sa.String(length=32), nullable=False),
        sa.Column("operation", sa.String(length=24), nullable=False, server_default="create"),
        sa.Column("target_key", sa.String(length=160), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("proposed_payload_json", sa.JSON(), nullable=False),
        sa.Column("existing_payload_json", sa.JSON(), nullable=True),
        sa.Column("source_chunk_id", sa.Uuid(), nullable=True),
        sa.Column("source_section", sa.String(length=200), nullable=True),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("source_excerpt", sa.Text(), nullable=True),
        sa.Column("citation_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.8"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column("published_entity_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "item_type IN ('category','field','declaration','attachment','rule','approval_policy')",
            name="ck_config_proposal_items_valid_type",
        ),
        sa.CheckConstraint(
            "operation IN ('create','update','unchanged','conflict')",
            name="ck_config_proposal_items_valid_op",
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','published')",
            name="ck_config_proposal_items_valid_status",
        ),
        sa.ForeignKeyConstraint(["proposal_id"], ["config_proposals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_chunk_id"], ["policy_chunks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_config_proposal_items_proposal_id", "config_proposal_items", ["proposal_id"], unique=False
    )
    op.create_index(
        "ix_config_proposal_items_proposal_status",
        "config_proposal_items",
        ["proposal_id", "status"],
        unique=False,
    )
    op.create_index("ix_config_proposal_items_status", "config_proposal_items", ["status"], unique=False)
    op.create_index(
        "ix_config_proposal_items_tenant_id", "config_proposal_items", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_config_proposal_items_tenant_id", table_name="config_proposal_items")
    op.drop_index("ix_config_proposal_items_status", table_name="config_proposal_items")
    op.drop_index("ix_config_proposal_items_proposal_status", table_name="config_proposal_items")
    op.drop_index("ix_config_proposal_items_proposal_id", table_name="config_proposal_items")
    op.drop_table("config_proposal_items")

    op.drop_index("ix_config_proposals_tenant_status", table_name="config_proposals")
    op.drop_index("ix_config_proposals_tenant_id", table_name="config_proposals")
    op.drop_index("ix_config_proposals_status", table_name="config_proposals")
    op.drop_index("ix_config_proposals_policy_id", table_name="config_proposals")
    op.drop_table("config_proposals")
