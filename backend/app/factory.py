"""Docket FastAPI application factory and shared runtime wiring."""

from __future__ import annotations

import re
import time
import traceback
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.adapters.embeddings import (
    EmbeddingProvider,
    FastEmbedEmbeddingProvider,
    LocalHashEmbeddingProvider,
)
from backend.app.adapters.llm import (
    DeterministicFallbackLLMProvider,
    GeminiLLMProvider,
    LLMProvider,
    OpenAICompatibleLLMProvider,
)
from backend.app.adapters.llm_resilience import ResilientLLMProvider
from backend.app.adapters.ocr import HybridOcrAdapter, OcrAdapter
from backend.app.adapters.queue import InMemoryQueueBackend, QueueBackend, RedisQueueBackend
from backend.app.adapters.storage import (
    LocalObjectStorage,
    ObjectStorageBackend,
    S3ObjectStorage,
)
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import Settings, get_settings, resolve_openai_compatible_base_url
from backend.app.core.diagnostics import DiagnosticsBuffer
from backend.app.core.exceptions import DocketError, RateLimitExceededError
from backend.app.core.logging import (
    bind_log_context,
    clear_log_context,
    configure_logging,
    get_logger,
)
from backend.app.core.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL
from backend.app.core.rate_limit import RateLimiterService
from backend.app.core.security import decode_access_token
from backend.app.db.session import create_db_engine, create_session_factory, init_db
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.worker.runner import ClaimWorker
from backend.app.workflow.graph import ClaimWorkflowOrchestrator, WorkflowRuntime

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
logger = get_logger("docket.http")


@dataclass
class AppContainer:
    """Shared infrastructure container used by both API server and CLI worker."""

    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    storage: ObjectStorageBackend
    queue: QueueBackend
    embedder: EmbeddingProvider
    vector_store: FaissPolicyVectorStore
    ocr: OcrAdapter
    llm: LLMProvider
    orchestrator: ClaimWorkflowOrchestrator
    ingestion_pipeline: PolicyIngestionPipeline
    worker: ClaimWorker


def _build_storage(settings: Settings) -> ObjectStorageBackend:
    if settings.storage_backend == "s3":
        return S3ObjectStorage(
            bucket_name=settings.s3_bucket_name,
            region_name=settings.aws_region,
        )
    return LocalObjectStorage(base_dir=settings.local_storage_dir)


def _build_queue(settings: Settings) -> QueueBackend:
    if settings.queue_backend == "redis":
        return RedisQueueBackend(redis_url=settings.redis_url)
    return InMemoryQueueBackend()


def _build_embedder(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_backend == "fastembed":
        return FastEmbedEmbeddingProvider(
            model_name=settings.embedding_model_name,
            dimension=settings.embedding_dimension,
        )
    return LocalHashEmbeddingProvider(dimension=settings.embedding_dimension)


def _build_single_llm(
    provider_name: str,
    model_name: str,
    settings: Settings,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> LLMProvider:
    resolved_key = (api_key if api_key is not None else settings.llm_api_key or "").strip()
    if provider_name in {"openai", "groq"} and resolved_key:
        return OpenAICompatibleLLMProvider(
            api_key=resolved_key,
            model=model_name,
            base_url=resolve_openai_compatible_base_url(
                provider_name,
                base_url if base_url is not None else settings.llm_base_url,
            ),
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if provider_name == "gemini" and resolved_key:
        return GeminiLLMProvider(
            api_key=resolved_key,
            model=model_name,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return DeterministicFallbackLLMProvider()


def _build_llm(settings: Settings, *, cache_backend: QueueBackend | None = None) -> LLMProvider:
    primary = _build_single_llm(
        settings.llm_provider,
        settings.llm_model,
        settings,
        api_key=settings.llm_api_key,
    )
    primary_model = (
        settings.llm_model
        if settings.llm_provider in {"openai", "gemini", "groq"} and settings.llm_api_key
        else "fallback"
    )
    fallback_provider: LLMProvider | None = None
    fallback_model = "fallback"
    fallback_key = (settings.llm_fallback_api_key or settings.llm_api_key or "").strip()
    if (
        settings.llm_fallback_provider in {"openai", "gemini", "groq"}
        and fallback_key
        and (
            settings.llm_fallback_provider != settings.llm_provider
            or settings.llm_fallback_model != settings.llm_model
        )
    ):
        fallback_provider = _build_single_llm(
            settings.llm_fallback_provider,
            settings.llm_fallback_model,
            settings,
            api_key=fallback_key,
        )
        fallback_model = settings.llm_fallback_model

    tertiary_provider: LLMProvider | None = None
    tertiary_model = "fallback"
    tertiary_key = (settings.llm_tertiary_api_key or settings.llm_api_key or "").strip()
    if (
        settings.llm_tertiary_provider in {"openai", "gemini", "groq"}
        and tertiary_key
        and (settings.llm_tertiary_provider, settings.llm_tertiary_model)
        not in {
            (settings.llm_provider, settings.llm_model),
            (settings.llm_fallback_provider, settings.llm_fallback_model),
        }
    ):
        tertiary_provider = _build_single_llm(
            settings.llm_tertiary_provider,
            settings.llm_tertiary_model,
            settings,
            api_key=tertiary_key,
            base_url=settings.llm_tertiary_base_url,
        )
        tertiary_model = settings.llm_tertiary_model

    return ResilientLLMProvider(
        primary=primary,
        primary_model=primary_model,
        fallback=fallback_provider,
        fallback_model=fallback_model,
        tertiary=tertiary_provider,
        tertiary_model=tertiary_model,
        settings=settings,
        cache_backend=cache_backend,
    )


def build_runtime_container(settings: Settings | None = None) -> AppContainer:
    """Construct all shared database, storage, queue, FAISS, OCR, LLM, and worker components."""
    resolved = Settings.model_validate(settings) if settings is not None else get_settings()
    engine = create_db_engine(
        resolved.database_url,
        statement_timeout_ms=resolved.db_statement_timeout_ms,
    )
    init_db(engine)
    session_factory = create_session_factory(engine)
    storage = _build_storage(resolved)
    queue = _build_queue(resolved)
    embedder = _build_embedder(resolved)
    vector_store = FaissPolicyVectorStore(
        index_path=resolved.faiss_index_path,
        dimension=resolved.embedding_dimension,
    )
    llm = _build_llm(resolved, cache_backend=queue)
    ocr = HybridOcrAdapter(
        mode=resolved.ocr_backend,
        max_pdf_pages=resolved.ocr_max_pdf_pages,
        min_confidence=resolved.min_ocr_confidence,
        vision_provider=llm,
        llamaparse_api_key=resolved.llama_cloud_api_key,
        llamaparse_base_url=resolved.llamaparse_base_url,
        llamaparse_tier=resolved.llamaparse_tier,
        llamaparse_timeout_seconds=resolved.llamaparse_timeout_seconds,
    )

    runtime = WorkflowRuntime(
        settings=resolved,
        session_factory=session_factory,
        storage=storage,
        embedder=embedder,
        vector_store=vector_store,
        ocr=ocr,
        llm=llm,
        queue=queue,
    )
    orchestrator = ClaimWorkflowOrchestrator(runtime)
    ingestion_pipeline = PolicyIngestionPipeline(
        session_factory=session_factory,
        storage=storage,
        embedder=embedder,
        vector_store=vector_store,
    )
    worker = ClaimWorker(
        settings=resolved,
        session_factory=session_factory,
        queue=queue,
        orchestrator=orchestrator,
        ingestion_pipeline=ingestion_pipeline,
    )
    return AppContainer(
        settings=resolved,
        engine=engine,
        session_factory=session_factory,
        storage=storage,
        queue=queue,
        embedder=embedder,
        vector_store=vector_store,
        ocr=ocr,
        llm=llm,
        orchestrator=orchestrator,
        ingestion_pipeline=ingestion_pipeline,
        worker=worker,
    )


def build_worker_components(settings: Settings | None = None) -> ClaimWorker:
    """Build a standalone ClaimWorker instance for the worker CLI."""
    return build_runtime_container(settings).worker


def _resolve_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    incoming = (request.headers.get("X-Request-ID") or "").strip()
    if incoming and _REQUEST_ID_RE.match(incoming):
        return incoming
    return uuid.uuid4().hex


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: object = None,
    extra_headers: dict[str, str] | None = None,
) -> JSONResponse:
    error_body: dict[str, object] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if details is not None:
        error_body["details"] = details
    headers = {"X-Request-ID": request_id}
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse(
        status_code=status_code,
        content={"error": error_body},
        headers=headers,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure an isolated Docket FastAPI application."""
    resolved_settings = Settings.model_validate(settings) if settings is not None else get_settings()
    configure_logging(
        debug=resolved_settings.debug,
        redact_sensitive=resolved_settings.log_redact_sensitive,
    )

    docs_url = None if resolved_settings.app_env == "production" else "/docs"
    redoc_url = None if resolved_settings.app_env == "production" else "/redoc"
    openapi_url = None if resolved_settings.app_env == "production" else "/openapi.json"

    container = build_runtime_container(resolved_settings)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            container.orchestrator.close()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.2.0",
        description="Docket Backend API, LangGraph Audit Pipeline, and FAISS Policy Vector Store",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=_lifespan,
    )

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-CSRF-Token",
                "Idempotency-Key",
                "X-Request-ID",
                "Last-Event-ID",
            ],
            expose_headers=[
                "X-CSRF-Token",
                "X-Request-ID",
                "X-Next-Cursor",
            ],
        )

    app.state.settings = container.settings
    app.state.engine = container.engine
    app.state.session_factory = container.session_factory
    app.state.storage = container.storage
    app.state.queue = container.queue
    app.state.embedder = container.embedder
    app.state.vector_store = container.vector_store
    app.state.ocr = container.ocr
    app.state.llm = container.llm
    app.state.orchestrator = container.orchestrator
    app.state.ingestion_pipeline = container.ingestion_pipeline
    app.state.worker = container.worker
    app.state.rate_limiter = RateLimiterService(resolved_settings)
    app.state.diagnostics = DiagnosticsBuffer(maxlen=500)
    app.state.llm_health_cache = {}
    app.state.llm_health_probe = None

    def _safe_request_identity(req: Request) -> tuple[str | None, str | None]:
        auth_header = req.headers.get("Authorization") or ""
        if not auth_header.lower().startswith("bearer "):
            return None, None
        token = auth_header.split(" ", 1)[1].strip()
        if not token:
            return None, None
        try:
            claims = decode_access_token(token, secret_key=resolved_settings.secret_key)
        except Exception:
            return None, None
        tid = claims.get("tenant_id")
        uid = claims.get("sub")
        return (str(tid) if tid else None, str(uid) if uid else None)

    @app.middleware("http")
    async def _request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _resolve_request_id(request)
        request.state.request_id = request_id
        clear_log_context()
        bind_log_context(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        t0 = time.perf_counter()
        status_code = 500
        exc_trace: str | None = None
        exc_msg: str | None = None
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception as exc:
            duration_s = time.perf_counter() - t0
            exc_trace = traceback.format_exc()
            exc_msg = f"{type(exc).__name__}: {exc}"
            logger.exception("http.request.unhandled_exception", duration_ms=round(duration_s * 1000, 2))
            response = _error_response(
                status_code=500,
                code="internal_error",
                message="An internal server error occurred.",
                request_id=request_id,
            )
        else:
            duration_s = time.perf_counter() - t0
            response.headers["X-Request-ID"] = request_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            if request.url.path.startswith(f"{resolved_settings.api_v1_prefix}/auth"):
                response.headers.setdefault("Cache-Control", "no-store")
            if resolved_settings.app_env == "production":
                response.headers.setdefault(
                    "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                )
        finally:
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                path=route_path,
                status_code=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                path=route_path,
            ).observe(time.perf_counter() - t0)
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            diag: DiagnosticsBuffer | None = getattr(request.app.state, "diagnostics", None)
            if diag is not None and not diag.should_skip_path(request.url.path):
                if exc_trace is not None:
                    tid, uid = _safe_request_identity(request)
                    diag.record(
                        source="backend",
                        level="error",
                        event_type="http.exception",
                        message=exc_msg or "Unhandled server exception",
                        request_id=request_id,
                        method=request.method,
                        path=request.url.path,
                        status_code=500,
                        duration_ms=duration_ms,
                        error_code="internal_error",
                        stack=exc_trace,
                        tenant_id=tid,
                        user_id=uid,
                    )
                elif status_code >= 500:
                    tid, uid = _safe_request_identity(request)
                    diag.record(
                        source="backend",
                        level="error",
                        event_type="http.5xx",
                        message=f"{request.method} {request.url.path} returned HTTP {status_code}",
                        request_id=request_id,
                        method=request.method,
                        path=request.url.path,
                        status_code=status_code,
                        duration_ms=duration_ms,
                        tenant_id=tid,
                        user_id=uid,
                    )
                elif status_code >= 400:
                    tid, uid = _safe_request_identity(request)
                    diag.record(
                        source="backend",
                        level="warn",
                        event_type="http.4xx",
                        message=f"{request.method} {request.url.path} returned HTTP {status_code}",
                        request_id=request_id,
                        method=request.method,
                        path=request.url.path,
                        status_code=status_code,
                        duration_ms=duration_ms,
                        tenant_id=tid,
                        user_id=uid,
                    )
                elif duration_ms >= 1500.0:
                    tid, uid = _safe_request_identity(request)
                    diag.record(
                        source="backend",
                        level="warn",
                        event_type="http.slow",
                        message=f"Slow request: {request.method} {request.url.path} took {duration_ms:.0f} ms",
                        request_id=request_id,
                        method=request.method,
                        path=request.url.path,
                        status_code=status_code,
                        duration_ms=duration_ms,
                        tenant_id=tid,
                        user_id=uid,
                    )
            logger.info(
                "http.request.completed",
                status_code=status_code,
                duration_ms=duration_ms,
            )
            clear_log_context()
        return response

    @app.exception_handler(DocketError)
    async def _domain_error_handler(request: Request, exc: DocketError) -> JSONResponse:
        request_id = _resolve_request_id(request)
        extra_headers: dict[str, str] | None = None
        if isinstance(exc, RateLimitExceededError) and exc.retry_after is not None:
            extra_headers = {"Retry-After": str(exc.retry_after)}
        return _error_response(
            status_code=exc.status_code,
            code=exc.error_code,
            message=exc.message,
            details=exc.details,
            request_id=request_id,
            extra_headers=extra_headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = _resolve_request_id(request)
        return _error_response(
            status_code=exc.status_code,
            code=f"http_{exc.status_code}",
            message=str(exc.detail),
            request_id=request_id,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = _resolve_request_id(request)
        return _error_response(
            status_code=422,
            code="validation_error",
            message="Request validation failed.",
            details={"errors": exc.errors()},
            request_id=request_id,
        )

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app
