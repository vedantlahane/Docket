"""Docket FastAPI application factory and shared runtime wiring."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.embeddings import EmbeddingProvider, LocalHashEmbeddingProvider
from backend.app.adapters.llm import (
    DeterministicFallbackLLMProvider,
    GeminiLLMProvider,
    LLMProvider,
    OpenAICompatibleLLMProvider,
)
from backend.app.adapters.ocr import HybridOcrAdapter, OcrAdapter
from backend.app.adapters.queue import InMemoryQueueBackend, QueueBackend, RedisQueueBackend
from backend.app.adapters.storage import (
    LocalObjectStorage,
    ObjectStorageBackend,
    S3ObjectStorage,
)
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import DocketError
from backend.app.core.logging import configure_logging
from backend.app.db.session import create_db_engine, create_session_factory, init_db
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.worker.runner import ClaimWorker
from backend.app.workflow.graph import ClaimWorkflowOrchestrator, WorkflowRuntime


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
    return LocalHashEmbeddingProvider(dimension=settings.embedding_dimension)


def _build_llm(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "openai" and settings.llm_api_key:
        return OpenAICompatibleLLMProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            base_url=settings.llm_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if settings.llm_provider == "gemini" and settings.llm_api_key:
        return GeminiLLMProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return DeterministicFallbackLLMProvider()


def build_runtime_container(settings: Settings | None = None) -> AppContainer:
    """Construct all shared database, storage, queue, FAISS, OCR, LLM, and worker components."""
    resolved = settings or get_settings()
    engine = create_db_engine(resolved.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    storage = _build_storage(resolved)
    queue = _build_queue(resolved)
    embedder = _build_embedder(resolved)
    vector_store = FaissPolicyVectorStore(
        index_path=resolved.faiss_index_path,
        dimension=resolved.embedding_dimension,
    )
    ocr = HybridOcrAdapter(mode=resolved.ocr_backend)
    llm = _build_llm(resolved)

    runtime = WorkflowRuntime(
        settings=resolved,
        session_factory=session_factory,
        storage=storage,
        embedder=embedder,
        vector_store=vector_store,
        ocr=ocr,
        llm=llm,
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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure an isolated Docket FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(debug=resolved_settings.debug)

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.2.0",
        description="Docket Backend API, LangGraph Audit Pipeline, and FAISS Policy Vector Store",
    )

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    container = build_runtime_container(resolved_settings)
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

    @app.exception_handler(DocketError)
    async def _domain_error_handler(_request: Request, exc: DocketError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.error_code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app
