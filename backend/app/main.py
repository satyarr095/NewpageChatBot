"""Application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.router import api_router
from app.core.config import Settings, settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestIDMiddleware, SecurityHeadersMiddleware
from app.core.rate_limit import limiter
from app.db.session import build_engine, build_sessionmaker
from app.ingestion.repository import DocumentRepository

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    cfg: Settings = app.state.settings
    configure_logging(cfg)

    engine = build_engine(cfg)
    app.state.engine = engine
    app.state.sessionmaker = build_sessionmaker(engine)

    # Fail fast: prove the database is reachable before accepting traffic,
    # rather than surfacing it as a 500 on the first real request.
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    # A background task does not survive the process. Anything still marked
    # pending/processing was killed by the last shutdown, so fail it now
    # rather than leave a row claiming to be working forever.
    async with app.state.sessionmaker() as session:
        recovered = await DocumentRepository(session).mark_interrupted()
        await session.commit()
    if recovered:
        log.warning("ingestion_interrupted_documents_failed", count=recovered)

    log.info("startup_complete", environment=cfg.ENVIRONMENT, version=cfg.VERSION)

    try:
        yield
    finally:
        await engine.dispose()
        log.info("shutdown_complete")


def create_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or settings
    app = FastAPI(
        title=cfg.PROJECT_NAME,
        version=cfg.VERSION,
        lifespan=lifespan,
        # No interactive docs or schema in production.
        docs_url=None if cfg.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if cfg.is_production else "/openapi.json",
    )
    app.state.settings = cfg
    app.state.limiter = limiter

    # Middleware is applied bottom-up, so the LAST added runs outermost.
    # RequestID must be outermost so its id is available to every handler, and
    # CORS must sit outside the error handlers: a 500 without CORS headers
    # shows up in the browser as an opaque "network error" and hides the
    # actual cause.
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.CORS_ORIGINS,
        # Required so the browser sends and stores the refresh cookie. Note
        # that a wildcard origin is invalid in combination with this, which the
        # config validator enforces for production.
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=cfg.ALLOWED_HOSTS)
    app.add_middleware(RequestIDMiddleware)

    register_error_handlers(app)

    @app.exception_handler(RateLimitExceeded)
    async def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        """Route slowapi's own exception through the shared envelope."""
        return JSONResponse(
            status_code=429,
            content={
                "error": {
                    "code": "rate_limited",
                    "message": "Too many requests. Please try again shortly.",
                    "details": None,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
            headers={"Retry-After": "60"},
        )

    app.include_router(api_router, prefix=cfg.API_V1_PREFIX)
    return app


app = create_app()
