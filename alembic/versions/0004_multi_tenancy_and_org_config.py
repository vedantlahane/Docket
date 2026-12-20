"""Add multi-tenant organizations, org config schema, master data, and conditional policy rules.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20 01:45:00.000000
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op
from backend.app.config_engine.constants import (
    DEFAULT_CATEGORY_DEFINITIONS,
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_NAME,
    DEFAULT_TENANT_SLUG,
)

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFAULT_TENANT_HEX = DEFAULT_TENANT_ID.hex
_DEFAULT_TENANT_STR = str(DEFAULT_TENANT_ID)


def _drop_audit_triggers() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_events_prevent_update;")
        op.execute("DROP TRIGGER IF EXISTS trg_audit_events_prevent_delete;")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_events_immutable ON audit_events;")


def _install_audit_triggers() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_events_prevent_update
            BEFORE UPDATE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only; updates are forbidden');
            END;
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_events_prevent_delete
            BEFORE DELETE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only; deletes are forbidden');
            END;
            """
        )
    elif dialect == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_audit_events_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'audit_events is append-only; % operations are forbidden', TG_OP;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute("DROP TRIGGER IF EXISTS trg_audit_events_immutable ON audit_events;")
        op.execute(
            """
            CREATE TRIGGER trg_audit_events_immutable
            BEFORE UPDATE OR DELETE ON audit_events
            FOR EACH ROW EXECUTE FUNCTION prevent_audit_events_mutation();
            """
        )


def _backfill_tenant_id(table_name: str) -> None:
    bind = op.get_bind()
    tenant_param = DEFAULT_TENANT_ID if bind.dialect.name == "postgresql" else _DEFAULT_TENANT_HEX
    bind.execute(
        sa.text(f"UPDATE {table_name} SET tenant_id = :tid WHERE tenant_id IS NULL"),
        {"tid": tenant_param},
    )


def upgrade() -> None:
    now_utc = datetime.now(UTC)

    # 1. Organizations table + default tenant backfill
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("default_currency", sa.String(length=3), nullable=False),
        sa.Column("country_code", sa.String(length=2), nullable=False),
        sa.Column("tax_regime", sa.String(length=32), nullable=False),
        sa.Column("settings_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index(op.f("ix_organizations_slug"), "organizations", ["slug"], unique=True)

    orgs_table = sa.table(
        "organizations",
        sa.column("id", sa.Uuid()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("is_active", sa.Boolean()),
        sa.column("default_currency", sa.String()),
        sa.column("country_code", sa.String()),
        sa.column("tax_regime", sa.String()),
        sa.column("settings_json", sa.JSON()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        orgs_table,
        [
            {
                "id": DEFAULT_TENANT_ID,
                "slug": DEFAULT_TENANT_SLUG,
                "name": DEFAULT_TENANT_NAME,
                "is_active": True,
                "default_currency": "INR",
                "country_code": "IN",
                "tax_regime": "india_gst",
                "settings_json": {},
                "created_at": now_utc,
                "updated_at": now_utc,
            }
        ],
    )

    # 2. New multi-tenant configuration tables
    op.create_table(
        "org_config_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("schema_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("published_by", sa.Uuid(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["published_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "version", name="uq_org_config_versions_tenant_ver"),
    )
    op.create_index(op.f("ix_org_config_versions_status"), "org_config_versions", ["status"], unique=False)
    op.create_index(
        op.f("ix_org_config_versions_tenant_id"), "org_config_versions", ["tenant_id"], unique=False
    )

    op.create_table(
        "expense_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("canonical_archetype", sa.String(length=32), nullable=False),
        sa.Column("aliases_json", sa.JSON(), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("requires_receipt_default", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_expense_categories_tenant_code"),
    )
    op.create_index(op.f("ix_expense_categories_code"), "expense_categories", ["code"], unique=False)
    op.create_index(
        op.f("ix_expense_categories_is_active"), "expense_categories", ["is_active"], unique=False
    )
    op.create_index(
        op.f("ix_expense_categories_tenant_id"), "expense_categories", ["tenant_id"], unique=False
    )

    cats_table = sa.table(
        "expense_categories",
        sa.column("id", sa.Uuid()),
        sa.column("tenant_id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("label", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("canonical_archetype", sa.String()),
        sa.column("aliases_json", sa.JSON()),
        sa.column("display_order", sa.Integer()),
        sa.column("requires_receipt_default", sa.Boolean()),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        cats_table,
        [
            {
                "id": uuid.uuid5(DEFAULT_TENANT_ID, f"cat:{cat['code']}"),
                "tenant_id": DEFAULT_TENANT_ID,
                "code": str(cat["code"]),
                "label": str(cat["label"]),
                "description": None,
                "canonical_archetype": str(cat["canonical_archetype"]),
                "aliases_json": list(cat["aliases"]),  # type: ignore[arg-type]
                "display_order": int(cat["display_order"]),  # type: ignore[arg-type]
                "requires_receipt_default": True,
                "is_active": True,
                "created_at": now_utc,
                "updated_at": now_utc,
            }
            for cat in DEFAULT_CATEGORY_DEFINITIONS
        ],
    )

    op.create_table(
        "field_definitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("category_code", sa.String(length=64), nullable=False),
        sa.Column("field_key", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("field_type", sa.String(length=32), nullable=False),
        sa.Column("widget_hint", sa.String(length=32), nullable=False),
        sa.Column("options_json", sa.JSON(), nullable=False),
        sa.Column("lookup_source", sa.String(length=48), nullable=True),
        sa.Column("is_required", sa.Boolean(), nullable=False),
        sa.Column("visible_when", sa.JSON(), nullable=True),
        sa.Column("required_when", sa.JSON(), nullable=True),
        sa.Column("validation_json", sa.JSON(), nullable=False),
        sa.Column("extraction_hint", sa.Text(), nullable=True),
        sa.Column("prompt_hint", sa.Text(), nullable=True),
        sa.Column("source_chunk_id", sa.Uuid(), nullable=True),
        sa.Column("source_rule_code", sa.String(length=64), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_chunk_id"], ["policy_chunks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "category_code",
            "field_key",
            name="uq_field_definitions_tenant_cat_key",
        ),
    )
    op.create_index(
        op.f("ix_field_definitions_category_code"), "field_definitions", ["category_code"], unique=False
    )
    op.create_index(op.f("ix_field_definitions_is_active"), "field_definitions", ["is_active"], unique=False)
    op.create_index(op.f("ix_field_definitions_tenant_id"), "field_definitions", ["tenant_id"], unique=False)

    op.create_table(
        "master_data_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("data_type", sa.String(length=48), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("attributes_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "data_type", "code", name="uq_master_data_tenant_type_code"),
    )
    op.create_index(op.f("ix_master_data_items_data_type"), "master_data_items", ["data_type"], unique=False)
    op.create_index(op.f("ix_master_data_items_is_active"), "master_data_items", ["is_active"], unique=False)
    op.create_index(op.f("ix_master_data_items_tenant_id"), "master_data_items", ["tenant_id"], unique=False)

    op.create_table(
        "approval_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("when_predicate", sa.JSON(), nullable=True),
        sa.Column("steps_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_approval_policies_tenant_code"),
    )
    op.create_index(op.f("ix_approval_policies_code"), "approval_policies", ["code"], unique=False)
    op.create_index(op.f("ix_approval_policies_is_active"), "approval_policies", ["is_active"], unique=False)
    op.create_index(op.f("ix_approval_policies_tenant_id"), "approval_policies", ["tenant_id"], unique=False)

    # 3. Alter existing tables to add tenant_id + org config columns (backfilling DEFAULT_TENANT_ID)
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("department", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("grade", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("location", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("country_code", sa.String(length=2), nullable=True))
        batch_op.add_column(sa.Column("cost_center_code", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("manager_id", sa.Uuid(), nullable=True))
    _backfill_tenant_id("users")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_index(op.f("ix_users_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_users_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )
        batch_op.create_foreign_key(
            "fk_users_manager_id", "users", ["manager_id"], ["id"], ondelete="SET NULL"
        )

    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("cost_center_code", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("config_version_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("config_version", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("metadata_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("declarations_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("approval_chain_snapshot", sa.JSON(), nullable=True))
    _backfill_tenant_id("claims")
    op.execute("UPDATE claims SET metadata_json = '{}' WHERE metadata_json IS NULL")
    op.execute("UPDATE claims SET declarations_json = '{}' WHERE declarations_json IS NULL")
    op.execute("UPDATE claims SET approval_chain_snapshot = '[]' WHERE approval_chain_snapshot IS NULL")
    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.alter_column("metadata_json", existing_type=sa.JSON(), nullable=False)
        batch_op.alter_column("declarations_json", existing_type=sa.JSON(), nullable=False)
        batch_op.alter_column("approval_chain_snapshot", existing_type=sa.JSON(), nullable=False)
        batch_op.create_index(op.f("ix_claims_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_claims_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )
        batch_op.create_foreign_key(
            "fk_claims_config_version_id",
            "org_config_versions",
            ["config_version_id"],
            ["id"],
            ondelete="SET NULL",
        )

    _drop_audit_triggers()
    with op.batch_alter_table("audit_events", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
    _backfill_tenant_id("audit_events")
    with op.batch_alter_table("audit_events", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_index(op.f("ix_audit_events_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_audit_events_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )
    _install_audit_triggers()

    with op.batch_alter_table("policies", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.drop_constraint("uq_policy_title_version", type_="unique")
    _backfill_tenant_id("policies")
    with op.batch_alter_table("policies", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_index(op.f("ix_policies_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_unique_constraint("uq_policy_tenant_title_version", ["tenant_id", "title", "version"])
        batch_op.create_foreign_key(
            "fk_policies_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )

    with op.batch_alter_table("policy_chunks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("scope_tags_json", sa.JSON(), nullable=True))
    _backfill_tenant_id("policy_chunks")
    op.execute("UPDATE policy_chunks SET scope_tags_json = '{}' WHERE scope_tags_json IS NULL")
    with op.batch_alter_table("policy_chunks", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.alter_column("scope_tags_json", existing_type=sa.JSON(), nullable=False)
        batch_op.create_index(op.f("ix_policy_chunks_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_policy_chunks_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )

    op.drop_index("uq_policy_rules_active_rule_code", table_name="policy_rules")
    with op.batch_alter_table("policy_rules", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("per_unit", sa.String(length=24), nullable=True))
        batch_op.add_column(sa.Column("priority", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("scope_predicate", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("required_fields_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("required_doc_types_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("required_declarations_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("source_chunk_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("source_excerpt", sa.Text(), nullable=True))
    _backfill_tenant_id("policy_rules")
    op.execute("UPDATE policy_rules SET priority = 100 WHERE priority IS NULL")
    op.execute("UPDATE policy_rules SET required_fields_json = '[]' WHERE required_fields_json IS NULL")
    op.execute("UPDATE policy_rules SET required_doc_types_json = '[]' WHERE required_doc_types_json IS NULL")
    op.execute(
        "UPDATE policy_rules SET required_declarations_json = '[]' WHERE required_declarations_json IS NULL"
    )
    with op.batch_alter_table("policy_rules", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.alter_column("priority", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("required_fields_json", existing_type=sa.JSON(), nullable=False)
        batch_op.alter_column("required_doc_types_json", existing_type=sa.JSON(), nullable=False)
        batch_op.alter_column("required_declarations_json", existing_type=sa.JSON(), nullable=False)
        batch_op.create_index(op.f("ix_policy_rules_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_policy_rules_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )
        batch_op.create_foreign_key(
            "fk_policy_rules_source_chunk_id",
            "policy_chunks",
            ["source_chunk_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index(
        "uq_policy_rules_active_rule_code",
        "policy_rules",
        ["tenant_id", "rule_code"],
        unique=True,
        sqlite_where=sa.text("is_active = 1"),
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    for tbl in ("notifications", "jobs", "failed_jobs", "evaluation_runs"):
        with op.batch_alter_table(tbl, schema=None) as batch_op:
            batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        _backfill_tenant_id(tbl)
        with op.batch_alter_table(tbl, schema=None) as batch_op:
            batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
            batch_op.create_index(op.f(f"ix_{tbl}_tenant_id"), ["tenant_id"], unique=False)
            batch_op.create_foreign_key(
                f"fk_{tbl}_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="RESTRICT"
            )

    with op.batch_alter_table("fx_rates", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))
        batch_op.create_index(op.f("ix_fx_rates_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_fx_rates_tenant_id", "organizations", ["tenant_id"], ["id"], ondelete="CASCADE"
        )


def downgrade() -> None:
    with op.batch_alter_table("fx_rates", schema=None) as batch_op:
        batch_op.drop_constraint("fk_fx_rates_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_fx_rates_tenant_id"))
        batch_op.drop_column("tenant_id")

    for tbl in ("evaluation_runs", "failed_jobs", "jobs", "notifications"):
        with op.batch_alter_table(tbl, schema=None) as batch_op:
            batch_op.drop_constraint(f"fk_{tbl}_tenant_id", type_="foreignkey")
            batch_op.drop_index(op.f(f"ix_{tbl}_tenant_id"))
            batch_op.drop_column("tenant_id")

    op.drop_index("uq_policy_rules_active_rule_code", table_name="policy_rules")
    with op.batch_alter_table("policy_rules", schema=None) as batch_op:
        batch_op.drop_constraint("fk_policy_rules_source_chunk_id", type_="foreignkey")
        batch_op.drop_constraint("fk_policy_rules_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_policy_rules_tenant_id"))
        batch_op.drop_column("source_excerpt")
        batch_op.drop_column("source_chunk_id")
        batch_op.drop_column("required_declarations_json")
        batch_op.drop_column("required_doc_types_json")
        batch_op.drop_column("required_fields_json")
        batch_op.drop_column("scope_predicate")
        batch_op.drop_column("priority")
        batch_op.drop_column("per_unit")
        batch_op.drop_column("tenant_id")
    op.create_index(
        "uq_policy_rules_active_rule_code",
        "policy_rules",
        ["rule_code"],
        unique=True,
        sqlite_where=sa.text("is_active = 1"),
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    with op.batch_alter_table("policy_chunks", schema=None) as batch_op:
        batch_op.drop_constraint("fk_policy_chunks_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_policy_chunks_tenant_id"))
        batch_op.drop_column("scope_tags_json")
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("policies", schema=None) as batch_op:
        batch_op.drop_constraint("fk_policies_tenant_id", type_="foreignkey")
        batch_op.drop_constraint("uq_policy_tenant_title_version", type_="unique")
        batch_op.drop_index(op.f("ix_policies_tenant_id"))
        batch_op.drop_column("tenant_id")
        batch_op.create_unique_constraint("uq_policy_title_version", ["title", "version"])

    _drop_audit_triggers()
    with op.batch_alter_table("audit_events", schema=None) as batch_op:
        batch_op.drop_constraint("fk_audit_events_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_audit_events_tenant_id"))
        batch_op.drop_column("tenant_id")
    _install_audit_triggers()

    with op.batch_alter_table("claims", schema=None) as batch_op:
        batch_op.drop_constraint("fk_claims_config_version_id", type_="foreignkey")
        batch_op.drop_constraint("fk_claims_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_claims_tenant_id"))
        batch_op.drop_column("approval_chain_snapshot")
        batch_op.drop_column("declarations_json")
        batch_op.drop_column("metadata_json")
        batch_op.drop_column("config_version")
        batch_op.drop_column("config_version_id")
        batch_op.drop_column("cost_center_code")
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_constraint("fk_users_manager_id", type_="foreignkey")
        batch_op.drop_constraint("fk_users_tenant_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_users_tenant_id"))
        batch_op.drop_column("manager_id")
        batch_op.drop_column("cost_center_code")
        batch_op.drop_column("country_code")
        batch_op.drop_column("location")
        batch_op.drop_column("grade")
        batch_op.drop_column("department")
        batch_op.drop_column("tenant_id")

    op.drop_index(op.f("ix_approval_policies_tenant_id"), table_name="approval_policies")
    op.drop_index(op.f("ix_approval_policies_is_active"), table_name="approval_policies")
    op.drop_index(op.f("ix_approval_policies_code"), table_name="approval_policies")
    op.drop_table("approval_policies")

    op.drop_index(op.f("ix_master_data_items_tenant_id"), table_name="master_data_items")
    op.drop_index(op.f("ix_master_data_items_is_active"), table_name="master_data_items")
    op.drop_index(op.f("ix_master_data_items_data_type"), table_name="master_data_items")
    op.drop_table("master_data_items")

    op.drop_index(op.f("ix_field_definitions_tenant_id"), table_name="field_definitions")
    op.drop_index(op.f("ix_field_definitions_is_active"), table_name="field_definitions")
    op.drop_index(op.f("ix_field_definitions_category_code"), table_name="field_definitions")
    op.drop_table("field_definitions")

    op.drop_index(op.f("ix_expense_categories_tenant_id"), table_name="expense_categories")
    op.drop_index(op.f("ix_expense_categories_is_active"), table_name="expense_categories")
    op.drop_index(op.f("ix_expense_categories_code"), table_name="expense_categories")
    op.drop_table("expense_categories")

    op.drop_index(op.f("ix_org_config_versions_tenant_id"), table_name="org_config_versions")
    op.drop_index(op.f("ix_org_config_versions_status"), table_name="org_config_versions")
    op.drop_table("org_config_versions")

    op.drop_index(op.f("ix_organizations_slug"), table_name="organizations")
    op.drop_table("organizations")
