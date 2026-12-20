"""Application settings loaded from environment variables and `.env`."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRET_DEFAULTS = frozenset(
    {
        "change-this-in-production-use-at-least-32-bytes",
        "docket-dev-secret-key-change-me-in-production",
        "changeme",
        "secret",
    }
)


class Settings(BaseSettings):
    """Central configuration for Docket API and adapters."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Docket API"
    app_env: Literal["development", "test", "production"] = "development"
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
    access_token_expire_minutes: int = Field(default=60, ge=1)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    refresh_cookie_name: str = "docket_refresh_token"
    csrf_cookie_name: str = "docket_csrf_token"
    cookie_secure: bool | None = None
    cookie_samesite: Literal["strict", "lax", "none"] | None = None
    allow_public_registration: bool | None = None
    login_rate_limit: str = "10/minute"
    login_lockout_threshold: int = Field(default=5, ge=1, le=50)
    login_lockout_seconds: int = Field(default=300, ge=10, le=86400)

    # Database
    database_url: str = "sqlite:///./data/docket.db"
    db_statement_timeout_ms: int = Field(default=10000, ge=100, le=300000)

    # Object Storage (S3 / local fallback)
    storage_backend: Literal["local", "s3"] = "local"
    local_storage_dir: Path = Path("./data/s3")
    s3_bucket_name: str = "docket-documents"
    aws_region: str = "us-east-1"
    max_upload_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1)  # 10 MB

    # Queue & Cache (Redis / in-memory fallback)
    queue_backend: Literal["memory", "redis"] = "memory"
    redis_url: str = "redis://localhost:6379/0"
    claim_processing_queue: str = "docket:claims:processing"
    policy_ingestion_queue: str = "docket:policies:ingestion"
    dead_letter_queue: str = "docket:dlq"
    max_job_retries: int = Field(default=3, ge=1)

    # Vector Store (FAISS)
    faiss_index_path: Path = Path("./data/faiss/policies.index")
    embedding_backend: Literal["local_hash", "fastembed"] = "local_hash"
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = Field(default=384, ge=1)
    faiss_overfetch_multiplier: int = Field(default=4, ge=1, le=20)
    rag_min_similarity_score: float = Field(default=0.015, ge=-1.0, le=1.0)

    # Validation & Duplicate Detection
    allowed_categories: list[str] = Field(
        default_factory=lambda: [
            "meals",
            "lodging",
            "travel",
            "airfare",
            "ground_transport",
            "office_supplies",
            "software",
            "training",
            "client_entertainment",
            "telecom",
            "other",
        ]
    )
    supported_currencies: list[str] = Field(
        default_factory=lambda: ["INR", "USD", "EUR", "GBP", "SGD", "AED", "CAD", "AUD"]
    )
    stale_invoice_days: int = Field(default=90, ge=1, le=3650)
    duplicate_history_days: int = Field(default=365, ge=7, le=3650)
    skip_known_bills: bool = True
    duplicate_image_max_distance: int = Field(default=12, ge=0, le=64)
    validation_amount_tolerance_inr: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0"))
    gstin_required_above_inr: Decimal = Field(default=Decimal("2500.00"), ge=Decimal("0"))

    # OCR & LLM Adapters
    ocr_backend: Literal["auto", "hybrid", "tesseract", "text_only"] = "auto"
    ocr_max_pdf_pages: int = Field(default=5, ge=1, le=20)
    min_ocr_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    llama_cloud_api_key: str | None = None
    llamaparse_base_url: str = "https://api.cloud.llamaindex.ai"
    llamaparse_tier: str = "agentic"
    llamaparse_timeout_seconds: float = Field(default=30.0, gt=0.0)
    llm_provider: Literal["fallback", "openai", "gemini", "groq"] = "fallback"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_fallback_provider: Literal["fallback", "openai", "gemini", "groq"] = "fallback"
    llm_fallback_model: str = "gpt-4o-mini"
    llm_fallback_api_key: str | None = None
    llm_tertiary_provider: Literal["fallback", "openai", "gemini", "groq"] = "fallback"
    llm_tertiary_model: str = "gpt-4o-mini"
    llm_tertiary_api_key: str | None = None
    llm_tertiary_base_url: str = "https://api.openai.com/v1"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = Field(default=30.0, gt=0.0)
    llm_max_concurrent: int = Field(default=4, ge=1, le=64)
    llm_rate_limit_rpm: int = Field(default=30, ge=1, le=6000)
    llm_consecutive_failure_threshold: int = Field(default=3, ge=1, le=50)
    llm_failure_cooldown_seconds: int = Field(default=60, ge=5, le=3600)
    llm_cache_ttl_seconds: int = Field(default=86400, ge=60, le=2592000)
    llm_daily_cost_cap_inr: float = Field(default=500.0, ge=0.0)
    llm_price_inr_per_1k_input: dict[str, float] = Field(
        default_factory=lambda: {
            "gpt-4o-mini": 0.013,
            "gpt-4o": 0.21,
            "openai/gpt-oss-120b": 0.0128,
            "openai/gpt-oss-20b": 0.0064,
            "qwen/qwen3.8-27b": 0.01,
            "gemini-2.5-flash": 0.008,
            "gemini-flash-latest": 0.008,
            "gemini-2.5-pro": 0.11,
            "fallback": 0.0,
        }
    )
    llm_price_inr_per_1k_output: dict[str, float] = Field(
        default_factory=lambda: {
            "gpt-4o-mini": 0.051,
            "gpt-4o": 0.85,
            "openai/gpt-oss-120b": 0.051,
            "openai/gpt-oss-20b": 0.0255,
            "qwen/qwen3.8-27b": 0.03,
            "gemini-2.5-flash": 0.034,
            "gemini-flash-latest": 0.034,
            "gemini-2.5-pro": 0.85,
            "fallback": 0.0,
        }
    )

    # Observability & Readiness
    log_redact_sensitive: bool = True
    readyz_llm_cache_ttl_seconds: int = Field(default=60, ge=1, le=3600)
    allow_chaos_in_production: bool = False
    chaos_ttl_seconds: int = Field(default=300, ge=10, le=3600)

    # Workflow & Retries
    escalation_amount_threshold: Decimal = Field(default=Decimal("5000.00"), ge=Decimal("0"))
    stuck_claim_timeout_seconds: int = Field(default=300, ge=30)
    worker_step_retries: int = Field(default=2, ge=0, le=5)

    @field_validator("cookie_samesite", mode="before")
    @classmethod
    def _normalize_cookie_samesite(cls, value: object) -> object:
        if isinstance(value, str):
            lowered = value.strip().lower()
            return lowered or None
        return value

    @field_validator("app_env", mode="before")
    @classmethod
    def _normalize_app_env(cls, value: object) -> object:
        if isinstance(value, str):
            lowered = value.strip().lower()
            aliases = {"dev": "development", "prod": "production"}
            return aliases.get(lowered, lowered)
        return value

    @model_validator(mode="after")
    def _validate_runtime_constraints(self) -> Settings:
        if self.storage_backend == "s3" and (not self.s3_bucket_name.strip() or not self.aws_region.strip()):
            raise ValueError("S3_BUCKET_NAME and AWS_REGION must be non-empty when STORAGE_BACKEND='s3'.")

        if self.queue_backend == "redis" and not self.redis_url.strip():
            raise ValueError("REDIS_URL must be non-empty when QUEUE_BACKEND='redis'.")

        if (
            self.llm_provider in {"openai", "gemini", "groq"}
            and self.app_env != "test"
            and not (self.llm_api_key and self.llm_api_key.strip())
        ):
            raise ValueError(f"LLM_API_KEY must be configured when LLM_PROVIDER='{self.llm_provider}'.")

        if (
            self.llm_fallback_provider in {"openai", "gemini", "groq"}
            and self.app_env != "test"
            and not (
                (self.llm_fallback_api_key and self.llm_fallback_api_key.strip())
                or (self.llm_api_key and self.llm_api_key.strip())
            )
        ):
            raise ValueError(
                "LLM_FALLBACK_API_KEY or LLM_API_KEY must be configured when "
                f"LLM_FALLBACK_PROVIDER='{self.llm_fallback_provider}'."
            )

        if (
            self.llm_tertiary_provider in {"openai", "gemini", "groq"}
            and self.app_env != "test"
            and not (
                (self.llm_tertiary_api_key and self.llm_tertiary_api_key.strip())
                or (self.llm_api_key and self.llm_api_key.strip())
            )
        ):
            raise ValueError(
                "LLM_TERTIARY_API_KEY or LLM_API_KEY must be configured when "
                f"LLM_TERTIARY_PROVIDER='{self.llm_tertiary_provider}'."
            )

        if self.cookie_samesite == "none" and not self.resolved_cookie_secure:
            raise ValueError(
                "COOKIE_SAMESITE='none' requires secure cookies (APP_ENV='production' or COOKIE_SECURE=true)."
            )

        if self.app_env == "production":
            if len(self.secret_key) < 32 or self.secret_key in _INSECURE_SECRET_DEFAULTS:
                raise ValueError(
                    "SECRET_KEY must be at least 32 characters and not a default placeholder in production."
                )
            if self.debug:
                raise ValueError("DEBUG must be false when APP_ENV='production'.")
            if not self.cors_origins or any(origin.strip() == "*" for origin in self.cors_origins):
                raise ValueError("CORS_ORIGINS must be an explicit non-wildcard allowlist in production.")
            if self.database_url.strip().lower().startswith("sqlite"):
                raise ValueError("DATABASE_URL must use PostgreSQL (not SQLite) when APP_ENV='production'.")
            if self.cookie_secure is False:
                raise ValueError("COOKIE_SECURE cannot be false when APP_ENV='production'.")

        return self

    @property
    def resolved_cookie_secure(self) -> bool:
        """Return whether auth cookies require HTTPS (always True in production)."""
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.app_env == "production"

    @property
    def resolved_cookie_samesite(self) -> Literal["strict", "lax", "none"]:
        """Return SameSite policy for auth cookies ('none' in cross-origin HTTPS production by default)."""
        if self.cookie_samesite is not None:
            return self.cookie_samesite
        if (
            self.app_env == "production"
            and self.resolved_cookie_secure
            and any(origin.strip().lower().startswith("https://") for origin in self.cors_origins)
        ):
            return "none"
        return "strict"

    @property
    def resolved_allow_public_registration(self) -> bool:
        """Return whether public employee self-registration is enabled."""
        if self.allow_public_registration is not None:
            return self.allow_public_registration
        return self.app_env == "test"


def resolve_openai_compatible_base_url(provider_name: str, configured_url: str) -> str:
    """Resolve OpenAI-compatible API base URL for Groq or OpenAI cleanly."""
    cleaned = configured_url.rstrip("/")
    if provider_name == "groq" and ("openai.com" in cleaned or not cleaned):
        return "https://api.groq.com/openai/v1"
    if provider_name == "openai" and ("groq.com" in cleaned or not cleaned):
        return "https://api.openai.com/v1"
    return cleaned


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
