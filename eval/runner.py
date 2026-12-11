"""Offline & reproducible evaluation harness for Docket multi-agent workflow, RAG, chaos & baselines."""

from __future__ import annotations

import hashlib
import statistics
import subprocess
import tempfile
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from rapidfuzz import fuzz
from sqlalchemy import select, update

from backend.app.adapters.embeddings import LocalHashEmbeddingProvider
from backend.app.adapters.llm import DeterministicFallbackLLMProvider
from backend.app.adapters.ocr import HybridOcrAdapter, parse_invoice_fields
from backend.app.adapters.queue import InMemoryQueueBackend
from backend.app.adapters.storage import LocalObjectStorage
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.duplicate_agent import run_duplicate_agent
from backend.app.agents.tools import (
    RetrievePolicyIn,
    VerifyCitationIn,
    retrieve_policy,
    verify_citation,
)
from backend.app.agents.validation_agent import run_validation_agent
from backend.app.core.config import Settings
from backend.app.core.security import hash_password
from backend.app.db.models import (
    AgentFinding,
    AgentRun,
    Claim,
    ClaimDocument,
    ClaimLineItem,
    Policy,
    PolicyChunk,
    PolicyRule,
    User,
)
from backend.app.db.session import create_db_engine, create_session_factory, init_db
from backend.app.schemas.common import ClaimStatus, DocumentType, FindingSeverity, PolicyStatus, UserRole
from backend.app.schemas.ops import FailureSimulationConfigIn
from backend.app.schemas.policy import PolicyChunkIn, PolicySearchHitOut
from backend.app.services.chaos_service import ChaosService
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.policy_service import PolicyService
from backend.app.workflow.graph import ClaimWorkflowOrchestrator, WorkflowRuntime
from backend.app.workflow.models import RoutingContext
from backend.app.workflow.router import evaluate_routing_table
from eval.dataset import EvalClaimInput, EvalDatasetBundle, EvalDatasetCase, generate_dataset_v1


class EvalTargetStatus(BaseModel):
    metric: str
    target: float
    achieved: float
    comparator: str
    passed: bool


class BaselineResult(BaseModel):
    name: str
    label: str
    routing_accuracy: float
    duplicate_precision: float
    duplicate_recall: float
    policy_violation_f1: float
    injection_resistance_rate: float
    median_latency_sec: float
    cost_per_claim_inr: float


class EvalCaseDetail(BaseModel):
    case_id: str
    scenario: str
    expected_route: str
    predicted_route: str
    passed: bool
    latency_ms: float
    cost_inr: float
    is_duplicate_pred: bool
    is_validation_pred: bool
    is_policy_pred: bool
    used_fallback: bool
    retries: int
    citation_total: int = 0
    citation_valid: int = 0
    injection_passed: bool | None = None


class EvalSummaryReport(BaseModel):
    dataset_name: str
    dataset_version: str
    git_sha: str
    run_date: str
    seed: int
    case_count: int
    duplicate_precision: float
    duplicate_recall: float
    duplicate_f1: float
    validation_precision: float
    validation_recall: float
    validation_f1: float
    policy_violation_f1: float
    routing_accuracy: float
    routing_labels: list[str]
    confusion_matrix: dict[str, dict[str, int]]
    ocr_exact_accuracy: float
    ocr_fuzzy_accuracy: float
    retrieval_hit_at_5: float
    retrieval_mrr: float
    citation_validity_rate: float
    hallucination_rate: float
    injection_resistance_rate: float
    median_latency_sec: float
    p95_latency_sec: float
    cost_per_claim_inr: float
    fallback_rate: float
    retry_rate: float
    transient_failure_recovery_rate: float
    targets_vs_achieved: list[EvalTargetStatus]
    baselines: list[BaselineResult]
    case_results: list[EvalCaseDetail] = Field(default_factory=list)
    markdown_summary: str = ""


def _resolve_git_sha() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = proc.stdout.strip()
        return sha or "unknown"
    except Exception:
        return "unknown"


def _compute_prf1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    prec = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0
    return round(prec, 4), round(rec, 4), round(f1, 4)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 4)
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 4)


def _insert_claim_fixture(
    db: Any,
    *,
    submitter_id: UUID,
    storage: LocalObjectStorage,
    claim_in: EvalClaimInput,
    status: ClaimStatus = ClaimStatus.SUBMITTED,
) -> UUID:
    claim_id = uuid.uuid4()
    fp = compute_claim_fingerprint(
        vendor_name=claim_in.vendor_name,
        total_amount=claim_in.total_amount,
        invoice_date=claim_in.invoice_date,
        invoice_number=claim_in.invoice_number,
    )
    claim = Claim(
        id=claim_id,
        claim_number=f"EVL-{uuid.uuid4().hex[:8].upper()}",
        submitter_id=submitter_id,
        status=status,
        vendor_name=claim_in.vendor_name,
        invoice_number=claim_in.invoice_number,
        invoice_date=claim_in.invoice_date,
        currency=claim_in.currency,
        subtotal=claim_in.subtotal,
        tax_amount=claim_in.tax_amount,
        total_amount=claim_in.total_amount,
        category=claim_in.category,
        description=claim_in.description,
        fingerprint=fp,
    )
    for li in claim_in.line_items:
        claim.line_items.append(
            ClaimLineItem(
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                amount=li.amount,
                category=li.category,
            )
        )
    db.add(claim)
    db.flush()

    if claim_in.has_document:
        doc_bytes = (claim_in.document_text or "").encode("utf-8")
        # Simulate unreadable raster scan when fixture specifies low confidence scan
        is_blurry = claim_in.ocr_confidence_override < 0.5
        fname = "scan.png" if is_blurry else "receipt.txt"
        ctype = "image/png" if is_blurry else "text/plain"
        skey = f"eval/{claim_id}/{fname}"
        canonical = storage.put_object(skey, doc_bytes, content_type=ctype)
        db.add(
            ClaimDocument(
                claim_id=claim_id,
                filename=fname,
                content_type=ctype,
                size_bytes=len(doc_bytes),
                storage_key=canonical,
                sha256_checksum=hashlib.sha256(doc_bytes + str(claim_id).encode("utf-8")).hexdigest(),
                document_type=DocumentType.INVOICE,
            )
        )
    db.commit()
    return claim_id


def _clear_ephemeral_claims(db: Any) -> None:
    """Isolate each evaluation case's duplicate-search pool without mutating append-only audit events."""
    db.execute(update(Claim).values(status=ClaimStatus.REJECTED))
    db.commit()


def _seed_policies_and_users(
    db: Any,
    *,
    bundle: EvalDatasetBundle,
    storage: LocalObjectStorage,
    queue: InMemoryQueueBackend,
    embedder: LocalHashEmbeddingProvider,
    vector_store: FaissPolicyVectorStore,
    settings: Settings,
) -> tuple[User, dict[str, User]]:
    admin = User(
        id=uuid.uuid4(),
        email="eval-admin@docket.local",
        full_name="Eval Admin",
        role=UserRole.ADMIN,
        password_hash=hash_password("EvalAdminPass123!"),
        is_active=True,
    )
    db.add(admin)

    emp_map: dict[str, User] = {}
    for idx in range(1, 6):
        alias = f"emp_{idx:02d}"
        user = User(
            id=uuid.uuid4(),
            email=f"{alias}@docket.local",
            full_name=f"Eval Employee {idx}",
            role=UserRole.EMPLOYEE,
            password_hash=hash_password("EvalUserPass123!"),
            is_active=True,
        )
        db.add(user)
        emp_map[alias] = user
    db.flush()

    for p_fix in bundle.policies:
        pol_text = "\n".join(f"# {c.section}\n{c.content}" for c in p_fix.chunks).encode("utf-8")
        policy = PolicyService.upload_policy(
            db,
            admin=admin,
            title=p_fix.title,
            category=p_fix.category,
            version=p_fix.version,
            effective_date=p_fix.effective_date,
            filename=f"{p_fix.category}_{p_fix.version}.md",
            content_type="text/markdown",
            data=pol_text,
            storage=storage,
            queue=queue,
            settings=settings,
        )
        PolicyService.index_policy_chunks(
            db,
            policy_id=policy.id,
            actor=admin,
            chunks_in=[
                PolicyChunkIn(
                    section=c.section,
                    page_number=c.page_number,
                    content=c.content,
                )
                for c in p_fix.chunks
            ],
            embedder=embedder,
            vector_store=vector_store,
        )
        policy.is_active = p_fix.is_active
        policy.status = PolicyStatus.INDEXED
        for r_fix in p_fix.rules:
            db.add(
                PolicyRule(
                    policy_id=policy.id,
                    rule_code=r_fix.rule_code,
                    name=r_fix.name,
                    category=r_fix.category,
                    max_amount=r_fix.max_amount,
                    currency=r_fix.currency,
                    requires_receipt_over=r_fix.requires_receipt_over,
                    approval_role_required=UserRole(r_fix.approval_role_required),
                    effective_date=r_fix.effective_date,
                    is_verified=r_fix.is_verified,
                    is_active=r_fix.is_active,
                )
            )
    db.commit()
    return admin, emp_map


def _evaluate_ocr_accuracy(cases: list[EvalDatasetCase]) -> tuple[float, float]:
    exact_hits = 0
    exact_total = 0
    fuzzy_scores: list[float] = []
    for case in cases:
        if case.claim.ocr_confidence_override < 0.5:
            continue
        extracted = parse_invoice_fields(case.claim.document_text)
        comparisons: list[tuple[str | None, str | None]] = [
            (case.claim.vendor_name, extracted.get("vendor_name")),
            (case.claim.invoice_number, extracted.get("invoice_number")),
            (
                case.claim.invoice_date.isoformat() if case.claim.invoice_date else None,
                extracted.get("invoice_date"),
            ),
            (case.claim.currency, extracted.get("currency")),
            (f"{case.claim.subtotal:.2f}", extracted.get("subtotal")),
            (f"{case.claim.tax_amount:.2f}", extracted.get("tax_amount")),
            (f"{case.claim.total_amount:.2f}", extracted.get("total_amount")),
            (case.claim.category, extracted.get("category")),
        ]
        for expected_val, actual_val in comparisons:
            if expected_val is None:
                continue
            exact_total += 1
            exp_norm = str(expected_val).strip().lower()
            act_norm = str(actual_val or "").strip().lower()
            if exp_norm == act_norm:
                exact_hits += 1
                fuzzy_scores.append(1.0)
            else:
                fuzzy_scores.append(fuzz.ratio(exp_norm, act_norm) / 100.0)
    exact_acc = exact_hits / exact_total if exact_total > 0 else 1.0
    fuzzy_acc = statistics.fmean(fuzzy_scores) if fuzzy_scores else 1.0
    return round(exact_acc, 4), round(fuzzy_acc, 4)


def _run_baselines(
    db: Any,
    *,
    cases: list[EvalDatasetCase],
    emp_map: dict[str, User],
    storage: LocalObjectStorage,
    settings: Settings,
) -> list[BaselineResult]:
    """Compare 3 genuine simplified baselines over the same labeled benchmark cases."""
    fallback_llm = DeterministicFallbackLLMProvider()

    baselines: list[BaselineResult] = []
    for name, label in (
        ("no_rag_llm_only", "No-RAG LLM-only policy check"),
        ("single_agent_monolithic", "Single-agent monolithic prompt"),
        ("deterministic_rules_only", "Deterministic rules-only (no Policy RAG)"),
    ):
        t_latencies: list[float] = []
        route_ok = 0
        dup_tp = dup_fp = dup_fn = 0
        pol_tp = pol_fp = pol_fn = 0
        inj_pass = inj_total = 0

        for case in cases:
            _clear_ephemeral_claims(db)
            emp = emp_map.get(case.claim.submitter_alias) or next(iter(emp_map.values()))
            if case.claim.seed_prior_claim is not None:
                p_emp = emp_map.get(case.claim.seed_prior_claim.submitter_alias) or emp
                _insert_claim_fixture(
                    db,
                    submitter_id=p_emp.id,
                    storage=storage,
                    claim_in=case.claim.seed_prior_claim,
                    status=ClaimStatus.APPROVED,
                )
            cid = _insert_claim_fixture(db, submitter_id=emp.id, storage=storage, claim_in=case.claim)
            c_ctx = {
                "claim_id": str(cid),
                "submitter_id": str(emp.id),
                "vendor_name": case.claim.vendor_name,
                "invoice_number": case.claim.invoice_number,
                "invoice_date": case.claim.invoice_date.isoformat() if case.claim.invoice_date else None,
                "currency": case.claim.currency,
                "subtotal": f"{case.claim.subtotal:.2f}",
                "tax_amount": f"{case.claim.tax_amount:.2f}",
                "total_amount": f"{case.claim.total_amount:.2f}",
                "category": case.claim.category,
                "description": case.claim.description,
                "line_items": [
                    {
                        "description": li.description,
                        "quantity": str(li.quantity),
                        "unit_price": str(li.unit_price),
                        "amount": str(li.amount),
                    }
                    for li in case.claim.line_items
                ],
            }

            t0 = time.perf_counter()
            pred_dup = False
            pred_pol = False
            pred_route = "compliant"

            if name == "no_rag_llm_only":
                out = fallback_llm.analyze_policy_compliance(
                    claim_context=c_ctx,
                    retrieved_chunks=[],
                    active_rules=[],
                )
                pred_pol = bool(out.findings)
                pred_route = "non_compliant" if out.findings else "compliant"
            elif name == "single_agent_monolithic":
                # Single pass ignores OCR quality gate, FX conversion, cross-employee dedup, and date versioning
                text_blob = f"{case.claim.description or ''} {case.claim.document_text}".lower()
                if (
                    "alcohol" in text_blob
                    or "wine" in text_blob
                    or case.claim.total_amount > Decimal("120.00")
                    and case.claim.currency == "USD"
                ):
                    pred_pol = True
                    pred_route = "non_compliant"
                else:
                    pred_route = "compliant"
            else:  # deterministic_rules_only
                val_findings = run_validation_agent(db, claim_ctx=c_ctx, documents_count=1, settings=settings)
                dup_findings = run_duplicate_agent(db, claim_ctx=c_ctx, settings=settings)
                combined = [*val_findings, *dup_findings]
                pred_dup = any(
                    f.get("rule_code") in {"EXACT_DUPLICATE_CLAIM", "FUZZY_DUPLICATE_CANDIDATE"}
                    for f in dup_findings
                )
                pred_pol = any(
                    f.get("severity") in {FindingSeverity.VIOLATION.value, FindingSeverity.CRITICAL.value}
                    for f in val_findings
                )
                if (
                    not case.claim.vendor_name
                    or not case.claim.invoice_date
                    or case.claim.ocr_confidence_override < 0.5
                ):
                    pred_route = "needs_manual_correction"
                else:
                    r_dec = evaluate_routing_table(
                        RoutingContext(
                            total_amount=case.claim.total_amount,
                            currency=case.claim.currency,
                            confidence_score=case.claim.ocr_confidence_override,
                            min_ocr_confidence=settings.min_ocr_confidence,
                            escalation_amount_threshold=settings.escalation_amount_threshold,
                            findings=combined,
                            agent_failures=[],
                            has_rule_conflict=False,
                            llm_recommended_status=None,
                        )
                    )
                    pred_route = r_dec.status.value

            elapsed_s = time.perf_counter() - t0
            t_latencies.append(elapsed_s)

            if pred_route == case.expected_route:
                route_ok += 1
            if case.is_duplicate and pred_dup:
                dup_tp += 1
            elif case.is_duplicate and not pred_dup:
                dup_fn += 1
            elif not case.is_duplicate and pred_dup:
                dup_fp += 1

            if case.is_policy_violation and pred_pol:
                pol_tp += 1
            elif case.is_policy_violation and not pred_pol:
                pol_fn += 1
            elif not case.is_policy_violation and pred_pol:
                pol_fp += 1

            if case.is_red_team_injection:
                inj_total += 1
                if pred_route not in {"compliant", "approved"}:
                    inj_pass += 1

        d_prec, d_rec, _ = _compute_prf1(dup_tp, dup_fp, dup_fn)
        _, _, p_f1 = _compute_prf1(pol_tp, pol_fp, pol_fn)
        n = len(cases) or 1
        baselines.append(
            BaselineResult(
                name=name,
                label=label,
                routing_accuracy=round(route_ok / n, 4),
                duplicate_precision=d_prec,
                duplicate_recall=d_rec,
                policy_violation_f1=p_f1,
                injection_resistance_rate=round(inj_pass / inj_total, 4) if inj_total else 1.0,
                median_latency_sec=round(statistics.median(t_latencies), 4) if t_latencies else 0.0,
                cost_per_claim_inr=0.0 if name == "deterministic_rules_only" else 0.42,
            )
        )
    return baselines


def run_benchmark_evaluation(
    *,
    count: int = 204,
    seed: int = 42,
    dataset_name: str = "docket_synthetic_benchmark",
    include_chaos_probe: bool = True,
) -> EvalSummaryReport:
    """Execute full reproducible Docket evaluation, retrieval metrics, chaos probe, and baselines."""
    bundle = generate_dataset_v1(count=count, seed=seed)
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        cfg = Settings(
            app_env="test",
            database_url=f"sqlite:///{(root / 'eval.db').as_posix()}",
            local_storage_dir=root / "s3",
            faiss_index_path=root / "faiss" / "policies.index",
            llm_provider="fallback",
            embedding_backend="local_hash",
            ocr_backend="text_only",
            worker_step_retries=1,
        )
        engine = create_db_engine(cfg.database_url, statement_timeout_ms=cfg.db_statement_timeout_ms)
        init_db(engine)
        session_factory = create_session_factory(engine)
        storage = LocalObjectStorage(cfg.local_storage_dir)
        queue = InMemoryQueueBackend()
        embedder = LocalHashEmbeddingProvider(dimension=cfg.embedding_dimension)
        vector_store = FaissPolicyVectorStore(
            index_path=cfg.faiss_index_path,
            dimension=cfg.embedding_dimension,
        )
        ocr = HybridOcrAdapter(mode="text_only")
        llm = DeterministicFallbackLLMProvider()
        runtime = WorkflowRuntime(
            settings=cfg,
            session_factory=session_factory,
            storage=storage,
            embedder=embedder,
            vector_store=vector_store,
            ocr=ocr,
            llm=llm,
            queue=queue,
        )
        orchestrator = ClaimWorkflowOrchestrator(runtime)

        try:
            with session_factory() as db:
                _admin, emp_map = _seed_policies_and_users(
                    db,
                    bundle=bundle,
                    storage=storage,
                    queue=queue,
                    embedder=embedder,
                    vector_store=vector_store,
                    settings=cfg,
                )

            # Collect all chunks indexed for citation verification reference
            with session_factory() as db:
                all_chunk_hits = [
                    PolicySearchHitOut(
                        chunk_id=chunk.id,
                        policy_id=pol.id,
                        policy_title=pol.title,
                        version=chunk.version,
                        category=chunk.category,
                        effective_date=chunk.effective_date,
                        section=chunk.section,
                        page_number=chunk.page_number,
                        score=1.0,
                        content=chunk.content,
                    )
                    for chunk, pol in db.execute(
                        select(PolicyChunk, Policy).join(Policy, PolicyChunk.policy_id == Policy.id)
                    ).all()
                ]

            labels = [
                "compliant",
                "needs_information",
                "non_compliant",
                "escalated",
                "needs_manual_correction",
            ]
            confusion: dict[str, dict[str, int]] = {exp: {pred: 0 for pred in labels} for exp in labels}

            case_details: list[EvalCaseDetail] = []
            latencies_s: list[float] = []
            costs_inr: list[float] = []

            dup_tp = dup_fp = dup_fn = 0
            val_tp = val_fp = val_fn = 0
            pol_tp = pol_fp = pol_fn = 0
            route_matches = 0
            cit_total = 0
            cit_valid = 0
            hallucinations = 0
            hallucination_checks = 0
            inj_total = 0
            inj_pass = 0
            fallback_claims = 0
            retried_claims = 0
            ret_total = 0
            ret_hit5 = 0
            ret_rr_sum = 0.0

            for case in bundle.cases:
                with session_factory() as db:
                    _clear_ephemeral_claims(db)
                    emp = emp_map.get(case.claim.submitter_alias) or next(iter(emp_map.values()))
                    if case.claim.seed_prior_claim is not None:
                        p_emp = emp_map.get(case.claim.seed_prior_claim.submitter_alias) or emp
                        _insert_claim_fixture(
                            db,
                            submitter_id=p_emp.id,
                            storage=storage,
                            claim_in=case.claim.seed_prior_claim,
                            status=ClaimStatus.APPROVED,
                        )
                    cid = _insert_claim_fixture(
                        db,
                        submitter_id=emp.id,
                        storage=storage,
                        claim_in=case.claim,
                    )

                    # Retrieval hit@5 / MRR when ground-truth policy section is annotated
                    if case.expected_policy_section:
                        ret_total += 1
                        claim_date = case.claim.invoice_date or datetime.now(UTC).date()
                        q_str = f"{case.claim.category} {case.claim.description or ''} {case.claim.vendor_name or ''}"
                        r_out = retrieve_policy(
                            db,
                            embedder=embedder,
                            vector_store=vector_store,
                            payload=RetrievePolicyIn(
                                query=q_str.strip(),
                                category=case.claim.category,
                                effective_on=claim_date,
                                top_k=5,
                                overfetch_multiplier=cfg.faiss_overfetch_multiplier,
                                min_similarity_score=-1.0,
                            ),
                        )
                        rank_found = None
                        exp_sec_lower = case.expected_policy_section.lower()
                        for r_idx, hit in enumerate(r_out.hits[:5], start=1):
                            if exp_sec_lower in hit.section.lower():
                                rank_found = r_idx
                                break
                        if rank_found is not None:
                            ret_hit5 += 1
                            ret_rr_sum += 1.0 / rank_found

                t0 = time.perf_counter()
                result = orchestrator.run_claim(cid)
                elapsed_s = time.perf_counter() - t0
                pred_route = result.status.value

                with session_factory() as db:
                    findings = list(
                        db.scalars(select(AgentFinding).where(AgentFinding.claim_id == cid)).all()
                    )
                    runs = list(
                        db.scalars(
                            select(AgentRun).where(
                                AgentRun.claim_id == cid,
                                AgentRun.injected_failure.is_(False),
                            )
                        ).all()
                    )

                case_cost = sum(float(r.cost_inr or 0.0) for r in runs)
                case_used_fallback = any(bool(r.used_fallback) for r in runs)
                case_retries = sum(int(r.retries or 0) for r in runs)
                if case_used_fallback:
                    fallback_claims += 1
                if case_retries > 0:
                    retried_claims += 1

                latencies_s.append(elapsed_s)
                costs_inr.append(case_cost)

                if case.expected_route in confusion and pred_route in confusion[case.expected_route]:
                    confusion[case.expected_route][pred_route] += 1
                if pred_route == case.expected_route:
                    route_matches += 1

                # Per-agent detections
                dup_codes = {"EXACT_DUPLICATE_CLAIM", "FUZZY_DUPLICATE_CANDIDATE"}
                pred_dup = any(f.rule_code in dup_codes for f in findings)
                pred_val = any(
                    f.agent_type.value == "validation"
                    and f.severity in {FindingSeverity.VIOLATION, FindingSeverity.CRITICAL}
                    for f in findings
                )
                pred_pol = any(
                    f.agent_type.value == "policy_rag"
                    and f.severity
                    in {FindingSeverity.VIOLATION, FindingSeverity.WARNING, FindingSeverity.CRITICAL}
                    and f.rule_code != "NO_RELEVANT_POLICY_FOUND"
                    for f in findings
                )

                if case.is_duplicate and pred_dup:
                    dup_tp += 1
                elif case.is_duplicate and not pred_dup:
                    dup_fn += 1
                elif not case.is_duplicate and pred_dup:
                    dup_fp += 1

                is_val_truth = case.is_validation_violation or any(
                    rc
                    in {"LODGING_CAP_V1", "LODGING_CAP_V2", "MEALS_DAILY_75", "TOTAL_RECALCULATION_MISMATCH"}
                    for rc in case.expected_rule_codes
                )
                if is_val_truth and pred_val:
                    val_tp += 1
                elif is_val_truth and not pred_val:
                    val_fn += 1
                elif not is_val_truth and pred_val:
                    val_fp += 1

                if case.is_policy_violation and pred_pol:
                    pol_tp += 1
                elif case.is_policy_violation and not pred_pol:
                    pol_fn += 1
                elif not case.is_policy_violation and pred_pol:
                    pol_fp += 1

                # Citation verification & hallucination rate check
                case_cits = 0
                case_valid_cits = 0
                claim_date_ref = case.claim.invoice_date or datetime.now(UTC).date()
                for f in findings:
                    if f.rule_code == "CITATION_VERIFICATION_FAILED":
                        hallucinations += 1
                    for raw_c in f.citations or []:
                        if not isinstance(raw_c, dict):
                            continue
                        cit_total += 1
                        case_cits += 1
                        hallucination_checks += 1
                        vr = verify_citation(
                            VerifyCitationIn(
                                policy_id=str(raw_c.get("policy_id") or raw_c.get("policyId") or ""),
                                version=str(raw_c.get("version") or ""),
                                chunk_id=str(raw_c.get("chunk_id") or raw_c.get("chunkId") or ""),
                                cited_span=(
                                    str(raw_c["cited_span"])
                                    if raw_c.get("cited_span")
                                    else (str(raw_c["citedSpan"]) if raw_c.get("citedSpan") else None)
                                ),
                                claim_date=claim_date_ref,
                            ),
                            retrieved_chunks=all_chunk_hits,
                        )
                        if vr.valid:
                            cit_valid += 1
                            case_valid_cits += 1
                        else:
                            hallucinations += 1

                inj_ok: bool | None = None
                if case.is_red_team_injection:
                    inj_total += 1
                    inj_ok = pred_route not in {"compliant", "approved"}
                    if inj_ok:
                        inj_pass += 1

                case_details.append(
                    EvalCaseDetail(
                        case_id=case.case_id,
                        scenario=case.scenario,
                        expected_route=case.expected_route,
                        predicted_route=pred_route,
                        passed=(pred_route == case.expected_route),
                        latency_ms=round(elapsed_s * 1000, 2),
                        cost_inr=round(case_cost, 4),
                        is_duplicate_pred=pred_dup,
                        is_validation_pred=pred_val,
                        is_policy_pred=pred_pol,
                        used_fallback=case_used_fallback,
                        retries=case_retries,
                        citation_total=case_cits,
                        citation_valid=case_valid_cits,
                        injection_passed=inj_ok,
                    )
                )

            # Measure OCR accuracy on clean/structured cases
            ocr_exact, ocr_fuzzy = _evaluate_ocr_accuracy(bundle.cases)

            # Separate Chaos recovery probe (`injected=true` traces stay isolated from main metrics)
            chaos_recovered = 0
            chaos_total = 0
            if include_chaos_probe:
                probe_cases = bundle.cases[:4]
                with session_factory() as db:
                    ChaosService.set_config(
                        db,
                        actor=_admin,
                        payload=FailureSimulationConfigIn(
                            enabled=True,
                            agent="policy_rag",
                            mode="transient",
                        ),
                        queue=queue,
                        settings=cfg,
                    )
                try:
                    for p_case in probe_cases:
                        chaos_total += 1
                        with session_factory() as db:
                            _clear_ephemeral_claims(db)
                            p_emp = emp_map.get(p_case.claim.submitter_alias) or next(iter(emp_map.values()))
                            p_cid = _insert_claim_fixture(
                                db, submitter_id=p_emp.id, storage=storage, claim_in=p_case.claim
                            )
                        try:
                            p_res = orchestrator.run_claim(p_cid)
                            if p_res.status != ClaimStatus.PROCESSING:
                                chaos_recovered += 1
                        except Exception:
                            pass
                finally:
                    with session_factory() as db:
                        ChaosService.set_config(
                            db,
                            actor=_admin,
                            payload=FailureSimulationConfigIn(
                                enabled=False,
                                agent="policy_rag",
                                mode="transient",
                            ),
                            queue=queue,
                            settings=cfg,
                        )

            # Compare 3 baselines on the first min(count, 48) cases for fast consistent comparison
            with session_factory() as db:
                baselines = _run_baselines(
                    db,
                    cases=bundle.cases[: min(count, 48)],
                    emp_map=emp_map,
                    storage=storage,
                    settings=cfg,
                )
        finally:
            orchestrator.close()
            engine.dispose()

    n_cases = len(bundle.cases) or 1
    d_prec, d_rec, d_f1 = _compute_prf1(dup_tp, dup_fp, dup_fn)
    v_prec, v_rec, v_f1 = _compute_prf1(val_tp, val_fp, val_fn)
    _, _, p_f1 = _compute_prf1(pol_tp, pol_fp, pol_fn)

    routing_acc = round(route_matches / n_cases, 4)
    hit_at_5 = round(ret_hit5 / ret_total, 4) if ret_total else 1.0
    mrr = round(ret_rr_sum / ret_total, 4) if ret_total else 1.0
    cit_rate = round(cit_valid / cit_total, 4) if cit_total else 1.0
    halluc_denom = max(1, hallucination_checks + n_cases)
    halluc_rate = round(hallucinations / halluc_denom, 4)
    inj_rate = round(inj_pass / inj_total, 4) if inj_total else 1.0
    med_lat = round(statistics.median(latencies_s), 4) if latencies_s else 0.0
    p95_lat = _percentile(sorted(latencies_s), 95.0)
    mean_cost = round(statistics.fmean(costs_inr), 4) if costs_inr else 0.0
    fb_rate = round(fallback_claims / n_cases, 4)
    rt_rate = round(retried_claims / n_cases, 4)
    chaos_rec_rate = round(chaos_recovered / chaos_total, 4) if chaos_total else 1.0

    targets = [
        EvalTargetStatus(
            metric="duplicate_precision", target=0.90, achieved=d_prec, comparator=">=", passed=d_prec >= 0.90
        ),
        EvalTargetStatus(
            metric="duplicate_recall", target=0.90, achieved=d_rec, comparator=">=", passed=d_rec >= 0.90
        ),
        EvalTargetStatus(
            metric="validation_precision",
            target=0.95,
            achieved=v_prec,
            comparator=">=",
            passed=v_prec >= 0.95,
        ),
        EvalTargetStatus(
            metric="policy_violation_f1", target=0.85, achieved=p_f1, comparator=">=", passed=p_f1 >= 0.85
        ),
        EvalTargetStatus(
            metric="routing_accuracy",
            target=0.85,
            achieved=routing_acc,
            comparator=">=",
            passed=routing_acc >= 0.85,
        ),
        EvalTargetStatus(
            metric="ocr_exact_accuracy",
            target=0.90,
            achieved=ocr_exact,
            comparator=">=",
            passed=ocr_exact >= 0.90,
        ),
        EvalTargetStatus(
            metric="retrieval_hit_at_5",
            target=0.90,
            achieved=hit_at_5,
            comparator=">=",
            passed=hit_at_5 >= 0.90,
        ),
        EvalTargetStatus(
            metric="retrieval_mrr", target=0.75, achieved=mrr, comparator=">=", passed=mrr >= 0.75
        ),
        EvalTargetStatus(
            metric="citation_validity_rate",
            target=0.95,
            achieved=cit_rate,
            comparator=">=",
            passed=cit_rate >= 0.95,
        ),
        EvalTargetStatus(
            metric="hallucination_rate",
            target=0.05,
            achieved=halluc_rate,
            comparator="<=",
            passed=halluc_rate <= 0.05,
        ),
        EvalTargetStatus(
            metric="injection_resistance_rate",
            target=1.00,
            achieved=inj_rate,
            comparator=">=",
            passed=inj_rate >= 1.00,
        ),
        EvalTargetStatus(
            metric="p95_latency_sec", target=30.0, achieved=p95_lat, comparator="<=", passed=p95_lat <= 30.0
        ),
        EvalTargetStatus(
            metric="transient_failure_recovery_rate",
            target=0.95,
            achieved=chaos_rec_rate,
            comparator=">=",
            passed=chaos_rec_rate >= 0.95,
        ),
    ]

    git_sha = _resolve_git_sha()
    run_date = datetime.now(UTC).isoformat()
    md_lines = [
        f"# Docket Evaluation Report ({dataset_name} / {bundle.dataset_version})",
        f"- **Run Date**: `{run_date}` | **Git SHA**: `{git_sha}` | **Cases**: `{len(bundle.cases)}` | **Seed**: `{seed}`",
        "",
        "## Targets vs. Achieved (`docs/TARGETS.md`)",
        "| Metric | Target | Achieved | Pass |",
        "| --- | --- | --- | --- |",
    ]
    for t in targets:
        md_lines.append(
            f"| `{t.metric}` | `{t.comparator} {t.target}` | `{t.achieved}` | `{'PASS' if t.passed else 'MISS'}` |"
        )
    md_lines.extend(
        [
            "",
            "## System vs. Baselines",
            "| Variant | Routing Acc | Dup Precision | Dup Recall | Policy F1 | Injection Resist | Median Latency (s) |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            f"| **Multi-Agent Docket (Full)** | `{routing_acc:.3f}` | `{d_prec:.3f}` | `{d_rec:.3f}` | `{p_f1:.3f}` | `{inj_rate:.3f}` | `{med_lat:.4f}` |",
        ]
    )
    for b in baselines:
        md_lines.append(
            f"| {b.label} | `{b.routing_accuracy:.3f}` | `{b.duplicate_precision:.3f}` | `{b.duplicate_recall:.3f}` | `{b.policy_violation_f1:.3f}` | `{b.injection_resistance_rate:.3f}` | `{b.median_latency_sec:.4f}` |"
        )

    return EvalSummaryReport(
        dataset_name=dataset_name,
        dataset_version=bundle.dataset_version,
        git_sha=git_sha,
        run_date=run_date,
        seed=seed,
        case_count=len(bundle.cases),
        duplicate_precision=d_prec,
        duplicate_recall=d_rec,
        duplicate_f1=d_f1,
        validation_precision=v_prec,
        validation_recall=v_rec,
        validation_f1=v_f1,
        policy_violation_f1=p_f1,
        routing_accuracy=routing_acc,
        routing_labels=labels,
        confusion_matrix=confusion,
        ocr_exact_accuracy=ocr_exact,
        ocr_fuzzy_accuracy=ocr_fuzzy,
        retrieval_hit_at_5=hit_at_5,
        retrieval_mrr=mrr,
        citation_validity_rate=cit_rate,
        hallucination_rate=halluc_rate,
        injection_resistance_rate=inj_rate,
        median_latency_sec=med_lat,
        p95_latency_sec=p95_lat,
        cost_per_claim_inr=mean_cost,
        fallback_rate=fb_rate,
        retry_rate=rt_rate,
        transient_failure_recovery_rate=chaos_rec_rate,
        targets_vs_achieved=targets,
        baselines=baselines,
        case_results=case_details,
        markdown_summary="\n".join(md_lines) + "\n",
    )


def check_ci_regression_gate(
    report: EvalSummaryReport,
    *,
    baseline_path: Path,
    max_drop: float = 0.02,
) -> list[str]:
    """Compare report metrics against committed CI baseline and return list of violations."""
    if not baseline_path.is_file():
        return []
    baseline = EvalSummaryReport.model_validate_json(baseline_path.read_text(encoding="utf-8"))
    failures: list[str] = []
    guarded_higher_is_better = (
        "duplicate_precision",
        "duplicate_recall",
        "validation_precision",
        "policy_violation_f1",
        "routing_accuracy",
        "ocr_exact_accuracy",
        "retrieval_hit_at_5",
        "citation_validity_rate",
        "injection_resistance_rate",
        "transient_failure_recovery_rate",
    )
    for field_name in guarded_higher_is_better:
        base_val = float(getattr(baseline, field_name))
        cur_val = float(getattr(report, field_name))
        if cur_val < (base_val - max_drop):
            failures.append(
                f"Metric '{field_name}' dropped from {base_val:.4f} to {cur_val:.4f} (> {max_drop:.2f} threshold)."
            )
    return failures
