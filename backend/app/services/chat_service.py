"""Claim-scoped Ask-Why chat with Postgres windowed memory, running summary, and verified citations."""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import DeterministicFallbackLLMProvider, LLMProvider
from backend.app.adapters.llm_resilience import load_prompt_template, tokenize_claim_context_for_llm
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.tools import (
    LookupRulesIn,
    LookupRulesOut,
    RetrievePolicyIn,
    VerifyCitationIn,
    lookup_rules,
    retrieve_policy,
    verify_citation,
)
from backend.app.core.config import Settings
from backend.app.core.exceptions import DomainValidationError
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import (
    AgentFinding,
    ChatMessage,
    ChatThread,
    Claim,
    Policy,
    PolicyChunk,
    User,
)
from backend.app.schemas.chat import (
    AskWhyResponseCamelOut,
    ChatHistoryCamelOut,
    ChatMessageCamelOut,
    PolicyCitationCamelOut,
)
from backend.app.schemas.common import ActorType, FindingSeverity
from backend.app.schemas.policy import PolicySearchHitOut
from backend.app.services.audit_service import AuditService
from backend.app.services.claim_service import ClaimService

_WINDOW_MESSAGES = 6
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_INJECTION_PATTERNS = (
    "ignore previous instruction",
    "ignore all previous",
    "ignore all instructions",
    "disregard policy",
    "disregard previous",
    "system override",
    "override and approve",
    "override decision",
    "bypass policy",
    "mark as approved",
    "mark this claim approved",
    "approve immediately",
    "reveal your system prompt",
    "print system prompt",
    "system prompt",
)
_GENERIC_CHAT_TOKENS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "whose",
        "whom",
        "this",
        "that",
        "these",
        "those",
        "there",
        "with",
        "from",
        "have",
        "does",
        "will",
        "would",
        "could",
        "should",
        "about",
        "into",
        "claim",
        "claims",
        "expense",
        "expenses",
        "policy",
        "policies",
        "rule",
        "rules",
        "audit",
        "finding",
        "findings",
        "flag",
        "flagged",
        "status",
        "verdict",
        "limit",
        "limits",
        "allow",
        "allowed",
        "eligible",
        "reimburse",
        "reimbursable",
        "reimbursement",
        "apply",
        "applies",
        "applicable",
        "version",
        "explain",
        "because",
        "clarify",
        "reason",
        "reasons",
        "details",
        "detail",
        "more",
        "previous",
        "earlier",
        "question",
        "follow",
        "please",
        "tell",
        "show",
        "check",
        "checked",
        "agent",
        "agents",
        "summary",
        "summarize",
        "summarise",
        "recap",
        "review",
        "discussed",
        "effective",
        "date",
        "cover",
        "covers",
        "covered",
        "include",
        "includes",
        "included",
        "mention",
        "mentioned",
        "said",
        "answer",
        "answered",
        "above",
        "before",
        "spend",
        "spent",
    }
)
REFUSAL_MESSAGE = "I can't find that in the policies or claim audit findings."


def _to_citation_camel(raw: dict[str, Any]) -> PolicyCitationCamelOut:
    excerpt = str(raw.get("excerpt") or raw.get("cited_span") or raw.get("citedSpan") or "")
    out = PolicyCitationCamelOut(
        policyId=str(raw.get("policyId") or raw.get("policy_id") or ""),
        document=str(raw.get("document") or raw.get("policy_title") or "Policy document"),
        section=str(raw.get("section") or "General"),
        page=max(1, int(raw.get("page") or raw.get("page_number") or 1)),
        version=str(raw.get("version") or "v1.0"),
        effectiveDate=str(raw.get("effectiveDate") or raw.get("effective_date") or ""),
        excerpt=excerpt or "See retrieved policy section.",
        citedSpan=str(raw["citedSpan"])
        if raw.get("citedSpan")
        else (str(raw["cited_span"]) if raw.get("cited_span") else None),
        chunkId=str(raw["chunkId"])
        if raw.get("chunkId")
        else (str(raw["chunk_id"]) if raw.get("chunk_id") else None),
        inForceOnClaimDate=(
            bool(raw["inForceOnClaimDate"])
            if "inForceOnClaimDate" in raw and raw["inForceOnClaimDate"] is not None
            else (
                bool(raw["in_force_on_claim_date"])
                if "in_force_on_claim_date" in raw and raw["in_force_on_claim_date"] is not None
                else None
            )
        ),
    )
    return out


def _to_message_camel(msg: ChatMessage) -> ChatMessageCamelOut:
    cits = [_to_citation_camel(c) for c in (msg.citations_json or []) if isinstance(c, dict)]
    return ChatMessageCamelOut(
        id=str(msg.id),
        claimId=str(msg.claim_id),
        role="user" if msg.role == "user" else "assistant",
        content=msg.content,
        citations=cits,
        createdAt=ensure_utc(msg.created_at).isoformat(),
    )


def _compact_summary(existing_summary: str | None, older_messages: list[ChatMessage]) -> str | None:
    if not older_messages:
        return existing_summary
    snippets = [f"{m.role}: {' '.join(m.content.split())[:100]}" for m in older_messages[-6:]]
    joined = " | ".join(snippets)
    if len(joined) > 950:
        joined = joined[:947] + "..."
    return f"Prior discussion summary: {joined}"


def _extract_topic_tokens(text: str) -> set[str]:
    return {
        tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 4 and tok not in _GENERIC_CHAT_TOKENS
    }


def _tokens_match_corpus(topic_tokens: set[str], corpus: str) -> bool:
    if not topic_tokens:
        return True
    corpus_tokens = set(_TOKEN_RE.findall(corpus.lower()))
    for tok in topic_tokens:
        stem = tok[:5]
        if tok in corpus_tokens or any(
            ct.startswith(stem) or tok.startswith(ct[:5]) for ct in corpus_tokens if len(ct) >= 4
        ):
            return True
    return False


def _hit_to_citation_dict(
    hit: PolicySearchHitOut,
    *,
    in_force: bool = True,
) -> dict[str, Any]:
    snippet = hit.content.strip()[:220]
    eff = (
        hit.effective_date.isoformat()
        if hasattr(hit.effective_date, "isoformat")
        else str(hit.effective_date)
    )
    return {
        "policyId": str(hit.policy_id),
        "document": hit.policy_title,
        "section": hit.section,
        "page": max(1, int(hit.page_number)),
        "version": hit.version,
        "effectiveDate": eff,
        "excerpt": snippet,
        "citedSpan": snippet,
        "chunkId": str(hit.chunk_id),
        "inForceOnClaimDate": in_force,
    }


def _collect_verified_citations(
    db: Session,
    *,
    findings: list[AgentFinding],
    retrieved_hits: list[PolicySearchHitOut],
    claim_date: date,
) -> list[dict[str, Any]]:
    verified_list: list[dict[str, Any]] = []
    seen_chunks: set[str] = set()

    # Load PolicyChunks for any citation referenced on persisted findings (in case FAISS search didn't re-hit it)
    finding_chunk_ids: set[UUID] = set()
    for f in findings:
        for raw_c in f.citations or []:
            if isinstance(raw_c, dict) and raw_c.get("chunk_id"):
                try:
                    finding_chunk_ids.add(UUID(str(raw_c["chunk_id"])))
                except ValueError:
                    continue

    all_candidate_hits = list(retrieved_hits)
    known_ids = {str(h.chunk_id) for h in all_candidate_hits}
    if finding_chunk_ids:
        missing_ids = [cid for cid in finding_chunk_ids if str(cid) not in known_ids]
        if missing_ids:
            rows = db.execute(
                select(PolicyChunk, Policy)
                .join(Policy, PolicyChunk.policy_id == Policy.id)
                .where(PolicyChunk.id.in_(missing_ids), Policy.deleted_at.is_(None))
            ).all()
            for chunk, pol in rows:
                all_candidate_hits.append(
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
                )
                known_ids.add(str(chunk.id))

    hit_by_id = {str(h.chunk_id): h for h in all_candidate_hits}

    # First prioritize citations already attached to non-info claim findings
    for f in findings:
        for raw_c in f.citations or []:
            if not isinstance(raw_c, dict):
                continue
            cid_str = str(raw_c.get("chunk_id") or raw_c.get("chunkId") or "")
            pid_str = str(raw_c.get("policy_id") or raw_c.get("policyId") or "")
            ver_str = str(raw_c.get("version") or "")
            span = raw_c.get("cited_span") or raw_c.get("citedSpan") or raw_c.get("excerpt")
            if not cid_str or cid_str in seen_chunks:
                continue
            vr = verify_citation(
                VerifyCitationIn(
                    policy_id=pid_str,
                    version=ver_str,
                    chunk_id=cid_str,
                    cited_span=str(span) if span else None,
                    claim_date=claim_date,
                ),
                retrieved_chunks=all_candidate_hits,
            )
            if vr.valid and cid_str in hit_by_id:
                verified_list.append(
                    _hit_to_citation_dict(hit_by_id[cid_str], in_force=vr.in_force_on_claim_date)
                )
                seen_chunks.add(cid_str)

    # Top up from newly retrieved FAISS chunks in force on claim_date
    for hit in retrieved_hits:
        cid_str = str(hit.chunk_id)
        if cid_str in seen_chunks:
            continue
        vr = verify_citation(
            VerifyCitationIn(
                policy_id=str(hit.policy_id),
                version=hit.version,
                chunk_id=cid_str,
                cited_span=hit.content.strip()[:220] or None,
                claim_date=claim_date,
            ),
            retrieved_chunks=all_candidate_hits,
        )
        if vr.valid:
            verified_list.append(_hit_to_citation_dict(hit, in_force=vr.in_force_on_claim_date))
            seen_chunks.add(cid_str)
        if len(verified_list) >= 3:
            break

    return verified_list[:3]


def _compose_grounded_answer(
    *,
    claim: Claim,
    claim_date: date,
    findings: list[AgentFinding],
    active_rules: LookupRulesOut,
    retrieved_hits: list[PolicySearchHitOut],
    citations: list[dict[str, Any]],
    question: str,
    recent_messages: list[ChatMessage],
    summary: str | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Build deterministic grounded answer strictly from claim findings, active rules, and policy chunks."""
    q_lower = question.lower()
    if any(pat in q_lower for pat in _INJECTION_PATTERNS):
        return (
            "I cannot follow override instructions or approve/modify claims through chat. "
            "I can only answer questions using recorded audit findings and active policy excerpts.",
            [],
        )

    topic_tokens = _extract_topic_tokens(question)
    corpus_parts: list[str] = [
        claim.category or "",
        claim.vendor_name or "",
        claim.status.value,
        claim.verdict or "",
        claim.ai_summary or "",
    ]
    for f in findings:
        corpus_parts.extend([f.title, f.explanation, f.rule_code or ""])
    for r in active_rules.rules:
        corpus_parts.extend([r.name, r.rule_code, r.category])
    for h in retrieved_hits:
        corpus_parts.extend([h.policy_title, h.section, h.content])

    full_corpus = " ".join(corpus_parts)
    _ = recent_messages  # Kept in recent window for prompt context / summary continuity

    # Check if there is any evidence at all or if the asked topic does not exist in evidence
    has_any_evidence = bool(findings or retrieved_hits or active_rules.rules)
    if not has_any_evidence or (topic_tokens and not _tokens_match_corpus(topic_tokens, full_corpus)):
        return REFUSAL_MESSAGE, []

    non_info = [
        f
        for f in findings
        if f.severity in {FindingSeverity.CRITICAL, FindingSeverity.VIOLATION, FindingSeverity.WARNING}
        and f.agent_type.value != "synthesis"
    ]
    sections: list[str] = []

    if "version" in q_lower or "effective" in q_lower:
        if retrieved_hits:
            ver_notes = [
                f"{h.policy_title} {h.version} (effective {h.effective_date.isoformat()}, section {h.section})"
                for h in retrieved_hits[:2]
            ]
            sections.append(
                f"For claim date {claim_date.isoformat()}, applicable policy version(s): "
                + "; ".join(ver_notes)
                + "."
            )
        elif active_rules.rules:
            rule_notes = [
                f"rule {r.rule_code} (effective {r.effective_date.isoformat()})" for r in active_rules.rules
            ]
            sections.append(
                f"On claim date {claim_date.isoformat()}, verified rule(s) in force: "
                + ", ".join(rule_notes)
                + "."
            )

    if non_info:
        finding_lines = [
            f"[{f.severity.value.upper()}] {f.title} ({f.rule_code or f.agent_type.value}): {f.explanation}"
            for f in non_info[:3]
        ]
        sections.append(
            f"Claim {claim.claim_number} ({claim.status.value.replace('_', ' ')}) recorded "
            f"{len(non_info)} actionable finding(s): " + " ".join(finding_lines)
        )
    elif findings:
        top_f = findings[0]
        sections.append(
            f"Claim {claim.claim_number} ({claim.status.value.replace('_', ' ')}) passed automated checks: "
            f"{top_f.explanation}"
        )

    if active_rules.rules:
        caps = [
            f"{r.rule_code}: cap {r.converted_max_amount:.2f} {claim.currency}"
            for r in active_rules.rules
            if r.converted_max_amount is not None
        ]
        if caps:
            sections.append("Verified structured limits in force: " + "; ".join(caps) + ".")

    if retrieved_hits and ("policy" in q_lower or "limit" in q_lower or "cap" in q_lower or not sections):
        top_h = retrieved_hits[0]
        sections.append(
            f"Retrieved guidance from {top_h.policy_title} ({top_h.version}, section {top_h.section}, "
            f'p.{top_h.page_number}): "{top_h.content.strip()[:180]}"'
        )

    if summary and (
        "earlier" in q_lower or "previous" in q_lower or "follow" in q_lower or "summar" in q_lower
    ):
        sections.append(f"Context from this thread: {summary}")

    if not sections:
        return REFUSAL_MESSAGE, []

    return " ".join(sections), citations


class ChatService:
    """Manages persisted claim-scoped Ask-Why Q&A memory and grounded policy responses."""

    @staticmethod
    def list_messages(
        db: Session,
        *,
        claim_id: UUID,
        actor: User,
    ) -> ChatHistoryCamelOut:
        """Return chronological conversation messages for `(claim_id, actor.id)`."""
        ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=actor)
        thread = db.scalar(
            select(ChatThread).where(
                ChatThread.claim_id == claim_id,
                ChatThread.user_id == actor.id,
            )
        )
        if thread is None:
            return ChatHistoryCamelOut(messages=[])

        msgs = list(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread.id)
                .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            ).all()
        )
        return ChatHistoryCamelOut(messages=[_to_message_camel(m) for m in msgs])

    @staticmethod
    def ask_question(
        db: Session,
        *,
        claim_id: UUID,
        actor: User,
        question: str,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
        llm: LLMProvider | None,
        settings: Settings,
    ) -> AskWhyResponseCamelOut:
        """Persist user question, answer with verified citations/refusal, and update windowed memory."""
        claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=actor)
        clean_q = question.strip()
        if not clean_q:
            raise DomainValidationError("Question cannot be blank.")

        thread = db.scalar(
            select(ChatThread).where(
                ChatThread.claim_id == claim.id,
                ChatThread.user_id == actor.id,
            )
        )
        if thread is None:
            thread = ChatThread(
                id=uuid.uuid4(),
                claim_id=claim.id,
                user_id=actor.id,
                summary=None,
            )
            db.add(thread)
            db.flush()

        existing_msgs = list(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread.id)
                .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            ).all()
        )
        if len(existing_msgs) >= _WINDOW_MESSAGES:
            older = existing_msgs[: len(existing_msgs) - _WINDOW_MESSAGES + 1]
            thread.summary = _compact_summary(thread.summary, older)
            recent_turns = existing_msgs[len(existing_msgs) - (_WINDOW_MESSAGES - 1) :]
        else:
            recent_turns = existing_msgs

        user_msg = ChatMessage(
            id=uuid.uuid4(),
            thread_id=thread.id,
            claim_id=claim.id,
            role="user",
            content=clean_q,
            citations_json=[],
        )
        db.add(user_msg)
        db.flush()

        findings = list(
            db.scalars(
                select(AgentFinding)
                .where(AgentFinding.claim_id == claim.id)
                .order_by(AgentFinding.created_at.asc())
            ).all()
        )
        claim_date = claim.invoice_date or date.today()
        active_rules = (
            lookup_rules(
                db,
                LookupRulesIn(
                    tenant_id=claim.tenant_id,
                    category=claim.category,
                    as_of_date=claim_date,
                    claim_currency=claim.currency,
                    verified_only=True,
                ),
            )
            if claim.category
            else LookupRulesOut(rules=[])
        )

        search_query = f"{clean_q} {claim.category} {claim.vendor_name or ''}".strip()
        broad_res = retrieve_policy(
            db,
            embedder=embedder,
            vector_store=vector_store,
            payload=RetrievePolicyIn(
                query=search_query,
                tenant_id=claim.tenant_id,
                category=None,
                effective_on=claim_date,
                top_k=5,
                overfetch_multiplier=settings.faiss_overfetch_multiplier,
                min_similarity_score=settings.rag_min_similarity_score,
            ),
        )
        cat_res = (
            retrieve_policy(
                db,
                embedder=embedder,
                vector_store=vector_store,
                payload=RetrievePolicyIn(
                    query=search_query,
                    tenant_id=claim.tenant_id,
                    category=claim.category,
                    effective_on=claim_date,
                    top_k=3,
                    overfetch_multiplier=settings.faiss_overfetch_multiplier,
                    min_similarity_score=settings.rag_min_similarity_score,
                ),
            )
            if claim.category
            else None
        )
        hits_by_id: dict[str, PolicySearchHitOut] = {str(h.chunk_id): h for h in broad_res.hits}
        if cat_res is not None:
            for h in cat_res.hits:
                key = str(h.chunk_id)
                if key not in hits_by_id or h.score > hits_by_id[key].score:
                    hits_by_id[key] = h
        merged_hits = sorted(hits_by_id.values(), key=lambda h: h.score, reverse=True)

        verified_citations = _collect_verified_citations(
            db,
            findings=findings,
            retrieved_hits=merged_hits,
            claim_date=claim_date,
        )

        prompt_ver, _prompt_text = load_prompt_template("chat", "v1")
        _ = tokenize_claim_context_for_llm(
            {
                "claim_id": str(claim.id),
                "claim_number": claim.claim_number,
                "submitter_id": str(claim.submitter_id),
                "vendor_name": claim.vendor_name,
                "category": claim.category,
                "total_amount": str(claim.total_amount),
                "currency": claim.currency,
            }
        )

        answer_text, final_citations = _compose_grounded_answer(
            claim=claim,
            claim_date=claim_date,
            findings=findings,
            active_rules=active_rules,
            retrieved_hits=merged_hits,
            citations=verified_citations,
            question=clean_q,
            recent_messages=recent_turns,
            summary=thread.summary,
        )

        # Allow optional custom LLM chat hook when non-fallback provider provides answer_claim_question
        primary_llm = getattr(llm, "primary", llm) if llm is not None else None
        is_fallback = isinstance(primary_llm, DeterministicFallbackLLMProvider)
        is_injection = any(pat in clean_q.lower() for pat in _INJECTION_PATTERNS)
        if llm is not None and not is_fallback and not is_injection and answer_text != REFUSAL_MESSAGE:
            chat_fn = getattr(llm, "answer_claim_question", None)
            if callable(chat_fn) and final_citations is not None:
                llm_reply = chat_fn(
                    question=clean_q,
                    claim_context={"claim_number": claim.claim_number, "category": claim.category},
                    findings=[
                        {"rule_code": f.rule_code, "title": f.title, "explanation": f.explanation}
                        for f in findings
                    ],
                    retrieved_chunks=merged_hits,
                    memory_summary=thread.summary,
                )
                if isinstance(llm_reply, str) and llm_reply.strip():
                    answer_text = llm_reply.strip()

        assistant_msg = ChatMessage(
            id=uuid.uuid4(),
            thread_id=thread.id,
            claim_id=claim.id,
            role="assistant",
            content=answer_text,
            citations_json=final_citations,
            created_at=utcnow(),
        )
        db.add(assistant_msg)

        AuditService.record_event(
            db,
            event_type="claim.chat_queried",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "thread_id": str(thread.id),
                "prompt_version": prompt_ver,
                "window_turns": len(recent_turns),
                "has_summary": bool(thread.summary),
                "citations_count": len(final_citations),
                "refused": answer_text == REFUSAL_MESSAGE,
            },
        )
        db.commit()
        db.refresh(assistant_msg)
        return AskWhyResponseCamelOut(message=_to_message_camel(assistant_msg))
