"""Application settings loaded from environment variables and `.env`."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for Docket API and adapters."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Docket API"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        ]
    )

    # Auth & RBAC
    secret_key: str = Field(
        default="docket-dev-secret-key-change-me-in-production",
        min_length=16,
    )
    access_token_expire_minutes: int = 60

    # Database
    database_url: str = "sqlite:///./data/docket.db"

    # Object Storage (S3 / local fallback)
    storage_backend: Literal["local", "s3"] = "local"
    local_storage_dir: Path = Path("./data/s3")
    s3_bucket_name: str = "docket-documents"
    aws_region: str = "us-east-1"
    max_upload_size_bytes: int = 10 * 1024 * 1024  # 10 MB

    # Queue & Cache (Redis / in-memory fallback)
    queue_backend: Literal["memory", "redis"] = "memory"
    redis_url: str = "redis://localhost:6379/0"
    claim_processing_queue: str = "docket:claims:processing"
    policy_ingestion_queue: str = "docket:policies:ingestion"
    dead_letter_queue: str = "docket:dlq"
    max_job_retries: int = 3

    # Vector Store (FAISS)
    faiss_index_path: Path = Path("./data/faiss/policies.index")
    embedding_backend: Literal["local_hash"] = "local_hash"
    embedding_dimension: int = 384

    # OCR & LLM Adapters (Part 2)
    ocr_backend: Literal["auto", "tesseract", "text_only"] = "auto"
    min_ocr_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    llm_provider: Literal["fallback", "openai", "gemini"] = "fallback"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = Field(default=30.0, gt=0.0)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
