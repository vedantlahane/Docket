"""Multi-tenant organization configuration, master data, approval policies, and resolver endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from backend.app.adapters.llm import LLMProvider
from backend.app.api.deps import get_current_user, get_db, get_llm, require_roles
from backend.app.db.models import (
    ApprovalPolicy,
    ExpenseCategory,
    FieldDefinition,
    MasterDataItem,
    OrgConfigVersion,
    User,
)
from backend.app.schemas.auth import UserOut
from backend.app.schemas.common import UserRole
from backend.app.schemas.config_compiler import (
    ConfigProposalOut,
    ProposalBulkDecideIn,
    ProposalCompileIn,
    ProposalItemReviewIn,
    ProposalPublishIn,
    ProposalPublishResultOut,
    ProposalRejectIn,
)
from backend.app.schemas.org_config import (
    ApprovalPolicyCreateIn,
    ApprovalPolicyOut,
    ApprovalPolicyUpdateIn,
    ExpenseCategoryCreateIn,
    ExpenseCategoryOut,
    ExpenseCategoryUpdateIn,
    FieldDefinitionCreateIn,
    FieldDefinitionOut,
    FieldDefinitionUpdateIn,
    MasterDataBulkUpsertIn,
    MasterDataItemCreateIn,
    MasterDataItemOut,
    MasterDataItemUpdateIn,
    OrganizationOut,
    OrganizationUpdateIn,
    OrgConfigVersionOut,
    OrgConfigVersionPublishIn,
    OrgDeleteOut,
    OrgUserProfileUpdateIn,
    ResolveContractIn,
    ResolvedSubmissionContractOut,
)
from backend.app.services.config_compiler_service import ConfigCompilerService
from backend.app.services.org_config_service import OrgConfigService

router = APIRouter(prefix="/org", tags=["Organization Configuration"])


# ----------------------------------------------------------------------
# Organization Profile
# ----------------------------------------------------------------------
@router.get("", response_model=OrganizationOut)
def get_organization(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrganizationOut:
    """Return the authenticated caller's organization profile and active published config version."""
    return OrgConfigService.get_organization_out(db, tenant_id=current_user.tenant_id)


@router.patch("", response_model=OrganizationOut)
def update_organization(
    payload: OrganizationUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrganizationOut:
    """Update organization metadata, currency, tax regime, or settings overrides (Admin only)."""
    return OrgConfigService.update_organization(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        payload=payload,
    )


# ----------------------------------------------------------------------
# Categories
# ----------------------------------------------------------------------
@router.get("/categories", response_model=list[ExpenseCategoryOut])
def list_categories(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ExpenseCategory]:
    return OrgConfigService.list_categories(
        db,
        tenant_id=current_user.tenant_id,
        include_inactive=include_inactive,
    )


@router.post("/categories", response_model=ExpenseCategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: ExpenseCategoryCreateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ExpenseCategory:
    return OrgConfigService.create_category(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        payload=payload,
    )


@router.patch("/categories/{category_id}", response_model=ExpenseCategoryOut)
def update_category(
    category_id: UUID,
    payload: ExpenseCategoryUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ExpenseCategory:
    return OrgConfigService.update_category(
        db,
        tenant_id=admin_user.tenant_id,
        category_id=category_id,
        actor=admin_user,
        payload=payload,
    )


@router.delete("/categories/{category_id}", response_model=OrgDeleteOut)
def delete_category(
    category_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrgDeleteOut:
    OrgConfigService.delete_category(
        db, tenant_id=admin_user.tenant_id, category_id=category_id, actor=admin_user
    )
    return OrgDeleteOut(deleted=True, id=category_id)


# ----------------------------------------------------------------------
# Fields, Compliance Declarations & Attachments
# ----------------------------------------------------------------------
@router.get("/fields", response_model=list[FieldDefinitionOut])
def list_fields(
    category_code: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[FieldDefinition]:
    return OrgConfigService.list_fields(
        db,
        tenant_id=current_user.tenant_id,
        category_code=category_code,
        kind=kind,
        include_inactive=include_inactive,
    )


@router.post("/fields", response_model=FieldDefinitionOut, status_code=status.HTTP_201_CREATED)
def create_field(
    payload: FieldDefinitionCreateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> FieldDefinition:
    return OrgConfigService.create_field(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        payload=payload,
    )


@router.patch("/fields/{field_id}", response_model=FieldDefinitionOut)
def update_field(
    field_id: UUID,
    payload: FieldDefinitionUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> FieldDefinition:
    return OrgConfigService.update_field(
        db,
        tenant_id=admin_user.tenant_id,
        field_id=field_id,
        actor=admin_user,
        payload=payload,
    )


@router.delete("/fields/{field_id}", response_model=OrgDeleteOut)
def delete_field(
    field_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrgDeleteOut:
    OrgConfigService.delete_field(db, tenant_id=admin_user.tenant_id, field_id=field_id, actor=admin_user)
    return OrgDeleteOut(deleted=True, id=field_id)


# ----------------------------------------------------------------------
# Master Data (cost centers, project codes, city tiers, grades, vendors)
# ----------------------------------------------------------------------
@router.get("/master-data", response_model=list[MasterDataItemOut])
def list_master_data(
    data_type: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[MasterDataItem]:
    return OrgConfigService.list_master_data(
        db,
        tenant_id=current_user.tenant_id,
        data_type=data_type,
        include_inactive=include_inactive,
    )


@router.post("/master-data", response_model=MasterDataItemOut, status_code=status.HTTP_201_CREATED)
def create_master_data(
    payload: MasterDataItemCreateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> MasterDataItem:
    return OrgConfigService.create_master_data(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        payload=payload,
    )


@router.post("/master-data/bulk", response_model=list[MasterDataItemOut])
def bulk_upsert_master_data(
    payload: MasterDataBulkUpsertIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[MasterDataItem]:
    return OrgConfigService.bulk_upsert_master_data(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        items=payload.items,
    )


@router.patch("/master-data/{item_id}", response_model=MasterDataItemOut)
def update_master_data(
    item_id: UUID,
    payload: MasterDataItemUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> MasterDataItem:
    return OrgConfigService.update_master_data(
        db,
        tenant_id=admin_user.tenant_id,
        item_id=item_id,
        actor=admin_user,
        payload=payload,
    )


@router.delete("/master-data/{item_id}", response_model=OrgDeleteOut)
def delete_master_data(
    item_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrgDeleteOut:
    OrgConfigService.delete_master_data(db, tenant_id=admin_user.tenant_id, item_id=item_id, actor=admin_user)
    return OrgDeleteOut(deleted=True, id=item_id)


# ----------------------------------------------------------------------
# Approval Policies (declarative metadata)
# ----------------------------------------------------------------------
@router.get("/approval-policies", response_model=list[ApprovalPolicyOut])
def list_approval_policies(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ApprovalPolicy]:
    return OrgConfigService.list_approval_policies(
        db,
        tenant_id=current_user.tenant_id,
        include_inactive=include_inactive,
    )


@router.post("/approval-policies", response_model=ApprovalPolicyOut, status_code=status.HTTP_201_CREATED)
def create_approval_policy(
    payload: ApprovalPolicyCreateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ApprovalPolicy:
    return OrgConfigService.create_approval_policy(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        payload=payload,
    )


@router.patch("/approval-policies/{policy_id}", response_model=ApprovalPolicyOut)
def update_approval_policy(
    policy_id: UUID,
    payload: ApprovalPolicyUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ApprovalPolicy:
    return OrgConfigService.update_approval_policy(
        db,
        tenant_id=admin_user.tenant_id,
        policy_id=policy_id,
        actor=admin_user,
        payload=payload,
    )


@router.delete("/approval-policies/{policy_id}", response_model=OrgDeleteOut)
def delete_approval_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrgDeleteOut:
    OrgConfigService.delete_approval_policy(
        db, tenant_id=admin_user.tenant_id, policy_id=policy_id, actor=admin_user
    )
    return OrgDeleteOut(deleted=True, id=policy_id)


# ----------------------------------------------------------------------
# Versioned Snapshots / Publishing
# ----------------------------------------------------------------------
@router.get("/config-versions", response_model=list[OrgConfigVersionOut])
def list_config_versions(
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[OrgConfigVersion]:
    return OrgConfigService.list_config_versions(db, tenant_id=admin_user.tenant_id)


@router.post(
    "/config-versions/publish", response_model=OrgConfigVersionOut, status_code=status.HTTP_201_CREATED
)
def publish_config_version(
    payload: OrgConfigVersionPublishIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> OrgConfigVersion:
    return OrgConfigService.publish_config_version(
        db,
        tenant_id=admin_user.tenant_id,
        actor=admin_user,
        summary=payload.summary,
    )


# ----------------------------------------------------------------------
# Tenant Users & Employee Profile Attributes
# ----------------------------------------------------------------------
@router.get("/users", response_model=list[UserOut])
def list_org_users(
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[User]:
    return OrgConfigService.list_users(db, tenant_id=admin_user.tenant_id)


@router.patch("/users/{user_id}/profile", response_model=UserOut)
def update_org_user_profile(
    user_id: UUID,
    payload: OrgUserProfileUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> User:
    return OrgConfigService.update_user_profile(
        db,
        tenant_id=admin_user.tenant_id,
        user_id=user_id,
        actor=admin_user,
        payload=payload,
    )


# ----------------------------------------------------------------------
# Derived Contract Resolver / Admin Simulator
# ----------------------------------------------------------------------
@router.post("/resolve-contract", response_model=ResolvedSubmissionContractOut)
def resolve_contract(
    payload: ResolveContractIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResolvedSubmissionContractOut:
    """Resolve dynamic fields, declarations, required docs, scoped rules, and approval chain metadata."""
    return OrgConfigService.resolve_contract(db, actor=current_user, payload=payload)


# ----------------------------------------------------------------------
# Phase 3: AI Policy-to-Config Proposal Compiler (Admin Review & Publish)
# ----------------------------------------------------------------------
@router.post("/proposals/compile", response_model=ConfigProposalOut, status_code=status.HTTP_201_CREATED)
def compile_config_proposal(
    payload: ProposalCompileIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    llm: LLMProvider = Depends(get_llm),
) -> ConfigProposalOut:
    """Compile an indexed policy into a staged ConfigProposal awaiting admin review."""
    return ConfigCompilerService.compile_proposal(db, actor=admin_user, payload=payload, llm=llm)


@router.get("/proposals", response_model=list[ConfigProposalOut])
def list_config_proposals(
    status_filter: str | None = Query(default=None, alias="status"),
    policy_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[ConfigProposalOut]:
    return ConfigCompilerService.list_proposals(
        db,
        tenant_id=admin_user.tenant_id,
        status=status_filter,
        policy_id=policy_id,
    )


@router.get("/proposals/{proposal_id}", response_model=ConfigProposalOut)
def get_config_proposal(
    proposal_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ConfigProposalOut:
    return ConfigCompilerService.get_proposal(db, proposal_id=proposal_id, tenant_id=admin_user.tenant_id)


@router.patch("/proposals/{proposal_id}/items/{item_id}", response_model=ConfigProposalOut)
def review_config_proposal_item(
    proposal_id: UUID,
    item_id: UUID,
    payload: ProposalItemReviewIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ConfigProposalOut:
    return ConfigCompilerService.review_item(
        db,
        proposal_id=proposal_id,
        item_id=item_id,
        actor=admin_user,
        payload=payload,
    )


@router.post("/proposals/{proposal_id}/bulk-decide", response_model=ConfigProposalOut)
def bulk_decide_config_proposal(
    proposal_id: UUID,
    payload: ProposalBulkDecideIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ConfigProposalOut:
    return ConfigCompilerService.bulk_decide(
        db,
        proposal_id=proposal_id,
        actor=admin_user,
        payload=payload,
    )


@router.post("/proposals/{proposal_id}/publish", response_model=ProposalPublishResultOut)
def publish_config_proposal(
    proposal_id: UUID,
    payload: ProposalPublishIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ProposalPublishResultOut:
    return ConfigCompilerService.publish_proposal(
        db,
        proposal_id=proposal_id,
        actor=admin_user,
        payload=payload,
    )


@router.post("/proposals/{proposal_id}/reject", response_model=ConfigProposalOut)
def reject_config_proposal(
    proposal_id: UUID,
    payload: ProposalRejectIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> ConfigProposalOut:
    return ConfigCompilerService.reject_proposal(
        db,
        proposal_id=proposal_id,
        actor=admin_user,
        reason=payload.reason,
    )
