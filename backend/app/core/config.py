"""Application configuration.

Settings are loaded from environment variables (and a local ``.env`` file in
development) and validated at import time, so a misconfigured deployment fails
to boot rather than running in an insecure state.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "staging", "production"]

#: Values that commonly survive from a template into a real deployment. Any of
#: these in a secret field is treated as "unset" rather than a valid secret.
_PLACEHOLDER_SECRETS = frozenset(
    {
        "changeme",
        "change-me",
        "secret",
        "password",
        "test",
        "dev",
        "development",
        "replace-me",
        "your-secret-key",
        "string",
    }
)

#: Minimum secret length. 32 characters of ``token_urlsafe`` output is ~192
#: bits of entropy, far beyond brute-force reach for an HMAC signing key.
_MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Validated application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # -- Meta ---------------------------------------------------------------
    PROJECT_NAME: str = "NewpageChatBot API"
    VERSION: str = "0.1.0"
    ENVIRONMENT: Environment = "local"
    API_V1_PREFIX: str = "/api/v1"

    # -- Database -----------------------------------------------------------
    DATABASE_URL: str
    TEST_DATABASE_URL: str | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_ECHO: bool = False

    # -- Secrets ------------------------------------------------------------
    JWT_SECRET_KEY: SecretStr
    PASSWORD_PEPPER: SecretStr
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    #: Pinned so a token minted by another service sharing the secret, or for a
    #: future second audience, cannot be replayed against this API.
    JWT_ISSUER: str = "newpage-auth"
    JWT_AUDIENCE: str = "newpage-api"
    #: Clock-skew tolerance. Kept small: leeway extends every token's life.
    JWT_LEEWAY_SECONDS: Annotated[int, Field(ge=0, le=60)] = 5

    # -- Token lifetimes ----------------------------------------------------
    ACCESS_TOKEN_EXPIRE_MINUTES: Annotated[int, Field(gt=0, le=60)] = 15
    REFRESH_TOKEN_EXPIRE_DAYS: Annotated[int, Field(gt=0, le=90)] = 7

    # -- Password policy ----------------------------------------------------
    #: NIST SP 800-63B favours length over composition rules.
    PASSWORD_MIN_LENGTH: Annotated[int, Field(ge=8)] = 12
    PASSWORD_MAX_LENGTH: int = 1024

    # -- Account lockout ----------------------------------------------------
    MAX_FAILED_LOGINS: Annotated[int, Field(gt=0)] = 5
    LOCKOUT_MINUTES: Annotated[int, Field(gt=0)] = 15

    # -- HTTP ---------------------------------------------------------------
    CORS_ORIGINS: list[str] = ["http://localhost:5173"]
    ALLOWED_HOSTS: list[str] = ["*"]
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    REFRESH_COOKIE_NAME: str = "newpage_refresh_token"

    # -- Rate limits (slowapi syntax) ---------------------------------------
    #: Disabled in tests, where a shared in-memory limiter would make
    #: unrelated tests fail with 429 depending on execution order.
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LOGIN: str = "5/minute"
    RATE_LIMIT_SIGNUP: str = "3/minute"
    RATE_LIMIT_REFRESH: str = "10/minute"
    RATE_LIMIT_PROJECT_CREATE: str = "30/minute"
    RATE_LIMIT_DOCUMENT_UPLOAD: str = "10/minute"

    # -- Ingestion ----------------------------------------------------------
    #: Optional on purpose, and deliberately NOT covered by
    #: _secret_must_be_strong: the app must boot without it so the rest of the
    #: product keeps working. Ingestion then fails per-document with a clear
    #: `error` on the row rather than taking the whole service down.
    #: Enrichment (multimodal description) runs on xAI/Grok.
    XAI_API_KEY: SecretStr | None = None
    XAI_BASE_URL: str = "https://api.x.ai/v1"

    #: Embeddings run on OpenAI, deliberately a different provider: xAI
    #: exposes no embedding model at all (/embedding-models is empty and
    #: /embeddings 404s for every candidate), verified against the live API.
    OPENAI_API_KEY: SecretStr | None = None

    #: OpenAI, not xAI -- see OPENAI_API_KEY above. 1536 was confirmed against
    #: the live endpoint, and EMBEDDING_DIM is duplicated as a literal in the
    #: ingestion migration, so changing the model means a new revision.
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIM: int = 1536

    ENRICHMENT_ENABLED: bool = True
    #: Cheapest image-capable Grok model (12500/tok image and text, vs 20000
    #: for grok-4.5+). The non-reasoning variant is the right one here:
    #: same price as the reasoning build, but describing a table or chart
    #: is a captioning task, so reasoning tokens would be paid for nothing.
    ENRICHMENT_MODEL: str = "grok-4.20-0309-non-reasoning"
    ENRICHMENT_CONCURRENCY: Annotated[int, Field(ge=1, le=16)] = 4

    UPLOAD_DIR: str = "./data/uploads"
    INGEST_MAX_FILES: Annotated[int, Field(ge=1)] = 5
    INGEST_MAX_TOTAL_MB: Annotated[int, Field(ge=1)] = 20

    #: hi_res runs the layout model and OCR, which is what produces Table and
    #: Image elements at all; "fast" is text-only and would make the whole
    #: enrichment path dead code.
    UNSTRUCTURED_STRATEGY: Literal["hi_res", "fast"] = "hi_res"
    #: Tesseract language codes for OCR, in preference order. Stated here
    #: rather than left to the library default so a scanned page reads the
    #: same on every machine. Each code needs the matching tesseract language
    #: pack installed, so adding one is an operator decision.
    OCR_LANGUAGES: list[str] = ["eng"]
    CHUNK_MAX_CHARACTERS: int = 3000
    CHUNK_NEW_AFTER_N_CHARS: int = 2400
    CHUNK_COMBINE_TEXT_UNDER_N_CHARS: int = 500

    # -- Retrieval & chat ---------------------------------------------------
    #: Answer generation. Utility work (condensing a follow-up into a
    #: standalone query, reranking candidates) runs on the cheaper model:
    #: both are short, mechanical transforms where the large model buys
    #: nothing but latency and cost.
    OPENAI_CHAT_MODEL: str = "gpt-5.4-mini"
    OPENAI_UTILITY_MODEL: str = "gpt-5.4-nano"

    #: Reasoning models take an effort level instead of a temperature; see
    #: retrieval.llm.build_chat_model, which is the single place that decides.
    OPENAI_CHAT_REASONING_EFFORT: str = "low"
    #: "none", not "minimal": gpt-5.4-nano rejects "minimal" outright with a
    #: 400 (verified against the live API, which lists none/low/medium/high/
    #: xhigh). "none" is the lowest it accepts and the right choice for
    #: condensing and reranking, which are mechanical transforms.
    OPENAI_UTILITY_REASONING_EFFORT: str = "none"

    #: Applied ONLY to non-reasoning models. Sending it to a reasoning model
    #: is an API error, not a no-op.
    CHAT_TEMPERATURE: float = 0.2

    CHAT_MAX_ANSWER_TOKENS: Annotated[int, Field(ge=64, le=4096)] = 1200
    CHAT_MAX_QUESTION_CHARS: int = 4000

    #: Messages, not exchanges: 6 means three user/assistant pairs.
    CHAT_HISTORY_TURNS: Annotated[int, Field(ge=0, le=20)] = 6
    CHAT_HISTORY_MAX_CHARS: int = 6000

    #: Each leg of the hybrid search retrieves its own top-K; RRF then fuses
    #: the two ranked lists into one.
    RETRIEVAL_VECTOR_TOP_K: int = 30
    RETRIEVAL_LEXICAL_TOP_K: int = 30
    #: The RRF damping constant. Larger flattens the weight of top ranks.
    RETRIEVAL_RRF_K: int = 60
    RETRIEVAL_FUSION_TOP_K: int = 20

    RERANKER: Literal["llm", "none"] = "llm"
    RERANK_TOP_N: int = 6
    RERANK_MIN_SCORE: Annotated[int, Field(ge=0, le=10)] = 4

    CONTEXT_MAX_CHARS_PER_SOURCE: int = 4000
    CONTEXT_MAX_CHARS_TOTAL: int = 20000

    CHAT_RATE_LIMIT_PER_MINUTE: int = 20
    CHAT_WS_AUTH_TIMEOUT_SECONDS: int = 5

    # -- Logging ------------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = False

    # ---------------------------------------------------------------- checks
    @field_validator("JWT_SECRET_KEY", "PASSWORD_PEPPER")
    @classmethod
    def _secret_must_be_strong(cls, v: SecretStr) -> SecretStr:
        raw = v.get_secret_value()
        normalized = raw.strip().lower()

        # Placeholder check runs FIRST and matches prefixes. Checking length
        # first would mask it, since every known placeholder is shorter than
        # the minimum -- and padding a placeholder out to length (e.g.
        # "changeme-changeme-changeme-changeme") must still be rejected.
        if normalized in _PLACEHOLDER_SECRETS or any(
            normalized.startswith(p) for p in _PLACEHOLDER_SECRETS
        ):
            msg = (
                "secret looks like a placeholder from .env.example; generate a real "
                'one with: python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
            raise ValueError(msg)

        if len(raw) < _MIN_SECRET_LENGTH:
            msg = (
                f"secret must be at least {_MIN_SECRET_LENGTH} characters "
                f"(got {len(raw)}). Generate one with: "
                'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
            raise ValueError(msg)

        # A single repeated character reaches the length bar with ~no entropy.
        if len(set(raw)) < 8:
            msg = (
                f"secret has too little variety ({len(set(raw))} distinct "
                "chars); use a randomly generated value"
            )
            raise ValueError(msg)
        return v

    @field_validator("DATABASE_URL", "TEST_DATABASE_URL")
    @classmethod
    def _must_be_async_driver(cls, v: str | None) -> str | None:
        """Guard against a sync URL, which fails confusingly deep in the stack."""
        if v is not None and not v.startswith("postgresql+asyncpg://"):
            msg = "must be a postgresql+asyncpg:// URL (this app uses async SQLAlchemy)"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def _production_hardening(self) -> Settings:
        if self.ENVIRONMENT != "production":
            return self

        problems: list[str] = []
        if not self.COOKIE_SECURE:
            problems.append("COOKIE_SECURE must be true in production (HTTPS only)")
        if self.COOKIE_SAMESITE == "none" and not self.COOKIE_SECURE:
            problems.append("COOKIE_SAMESITE=none requires COOKIE_SECURE=true")
        if "*" in self.CORS_ORIGINS:
            problems.append("CORS_ORIGINS must not be '*' when credentials are allowed")
        if self.ALLOWED_HOSTS == ["*"]:
            problems.append("ALLOWED_HOSTS must be an explicit list in production")
        if any(o.startswith("http://") for o in self.CORS_ORIGINS):
            problems.append("CORS_ORIGINS must use https:// in production")
        if self.DB_ECHO:
            problems.append("DB_ECHO must be false in production (leaks query data to logs)")
        if problems:
            raise ValueError("insecure production configuration: " + "; ".join(problems))
        return self

    # ------------------------------------------------------------- helpers
    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def refresh_cookie_path(self) -> str:
        """Scope the cookie so it is only ever sent to the auth endpoints."""
        return f"{self.API_V1_PREFIX}/auth"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the singleton settings instance.

    Cached so the ``.env`` file is parsed once per process.
    """
    try:
        return Settings()
    except Exception as exc:  # pragma: no cover - startup failure path
        print(f"FATAL: invalid configuration:\n{exc}", file=sys.stderr)
        raise


settings = get_settings()
