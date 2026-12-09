from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Environment
    environment: Literal["development", "production", "test"] = Field(
        default="development", alias="ENVIRONMENT"
    )
    enforce_https: Optional[bool] = Field(default=None, alias="ENFORCE_HTTPS")

    # Database & Vector Store
    mongodb_uri: str = Field(default="", alias="MONGODB_URI")
    db_name: str = Field(default="policydesk", alias="DB_NAME")
    qdrant_url: str = Field(default="", alias="QDRANT_URL")
    qdrant_api_key: str = Field(default="", alias="QDRANT_API_KEY")
    qdrant_collection: str = Field(default="policy_chunks", alias="QDRANT_COLLECTION")

    # JWT & Session Security
    jwt_secret: str = Field(default="", alias="JWT_SECRET")
    jwt_issuer: str = Field(default="policydesk", alias="JWT_ISSUER")
    jwt_audience: str = Field(default="policydesk-api", alias="JWT_AUDIENCE")
    access_token_expire_minutes: int = Field(default=15, alias="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS")
    password_reset_expire_minutes: int = Field(
        default=15, alias="PASSWORD_RESET_EXPIRE_MINUTES"
    )

    # Argon2id Parameters
    argon2_time_cost: int = Field(default=3, alias="ARGON2_TIME_COST")
    argon2_memory_cost: int = Field(default=65536, alias="ARGON2_MEMORY_COST")
    argon2_parallelism: int = Field(default=4, alias="ARGON2_PARALLELISM")
    password_history_count: int = Field(default=5, alias="PASSWORD_HISTORY_COUNT")

    # Cookie & CSRF Configuration
    cookie_secure: Optional[bool] = Field(default=None, alias="COOKIE_SECURE")
    cookie_samesite: Literal["lax", "strict", "none"] = Field(
        default="lax", alias="COOKIE_SAMESITE"
    )
    cookie_domain: Optional[str] = Field(default=None, alias="COOKIE_DOMAIN")
    cookie_path: str = Field(default="/", alias="COOKIE_PATH")
    access_cookie_name: str = Field(default="pd_access_token", alias="ACCESS_COOKIE_NAME")
    refresh_cookie_name: str = Field(default="pd_refresh_token", alias="REFRESH_COOKIE_NAME")
    csrf_cookie_name: str = Field(default="pd_csrf_token", alias="CSRF_COOKIE_NAME")
    csrf_header_name: str = Field(default="X-CSRF-Token", alias="CSRF_HEADER_NAME")

    # Rate Limiting, Lockout & Proxies
    login_rate_limit: int = Field(default=10, alias="LOGIN_RATE_LIMIT")
    register_rate_limit: int = Field(default=5, alias="REGISTER_RATE_LIMIT")
    password_rate_limit: int = Field(default=5, alias="PASSWORD_RATE_LIMIT")
    chat_rate_limit: int = Field(default=20, alias="CHAT_RATE_LIMIT")
    rate_limit_window_seconds: int = Field(default=60, alias="RATE_LIMIT_WINDOW_SECONDS")
    rate_limit_use_db: bool = Field(default=True, alias="RATE_LIMIT_USE_DB")
    max_failed_login_attempts: int = Field(default=5, alias="MAX_FAILED_LOGIN_ATTEMPTS")
    lockout_duration_seconds: int = Field(default=900, alias="LOCKOUT_DURATION_SECONDS")
    trusted_proxies: str = Field(default="", alias="TRUSTED_PROXIES")

    # CORS & Request Limits
    frontend_origin: str = Field(default="http://localhost:5173", alias="FRONTEND_ORIGIN")
    cors_origins: str = Field(default="", alias="CORS_ORIGINS")
    max_request_body_bytes: int = Field(default=1048576, alias="MAX_REQUEST_BODY_BYTES")

    # LLM & Embeddings
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    primary_model: str = Field(default="gemini-3.8-flash", alias="PRIMARY_MODEL")
    fallback_model: str = Field(default="openai/gpt-oss-120b", alias="FALLBACK_MODEL")
    llm_timeout_seconds: float = Field(default=20.0, alias="LLM_TIMEOUT_SECONDS")
    llm_circuit_failures: int = Field(default=3, alias="LLM_CIRCUIT_FAILURES")
    llm_circuit_cooldown_seconds: float = Field(
        default=60.0, alias="LLM_CIRCUIT_COOLDOWN_SECONDS"
    )
    max_question_chars: int = Field(default=500, alias="MAX_QUESTION_CHARS")
    max_context_chars: int = Field(default=12000, alias="MAX_CONTEXT_CHARS")
    embed_model: str = Field(default="gemini-embedding-2", alias="EMBED_MODEL")
    embed_dim: int = Field(default=768, alias="EMBED_DIM")
    min_score: float = Field(default=0.40, alias="MIN_SCORE")
    retrieval_prefetch_limit: int = Field(default=8, alias="RETRIEVAL_PREFETCH_LIMIT")
    retrieval_top_k: int = Field(default=5, alias="RETRIEVAL_TOP_K")
    chunk_size: int = Field(default=1800, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=250, alias="CHUNK_OVERLAP")
    max_pdf_bytes: int = Field(default=10 * 1024 * 1024, alias="MAX_PDF_BYTES")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def resolved_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production

    @property
    def resolved_enforce_https(self) -> bool:
        if self.enforce_https is not None:
            return self.enforce_https
        return self.is_production

    @property
    def allowed_origins(self) -> list[str]:
        raw = self.cors_origins.strip() or self.frontend_origin
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [item.strip() for item in self.trusted_proxies.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
