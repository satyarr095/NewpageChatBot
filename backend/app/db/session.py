"""Async engine, session factory, and the request-scoped session dependency."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def build_engine(settings: Settings, url: str | None = None) -> AsyncEngine:
    return create_async_engine(
        url or settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_recycle=settings.DB_POOL_RECYCLE,
        pool_pre_ping=True,
        connect_args={
            "server_settings": {"application_name": "newpage-auth", "jit": "off"},
            "timeout": 10,
        },
    )


def build_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        # expire_on_commit=False is important, not a style choice. The default
        # (True) expires every attribute on commit, so the router's next read
        # of `user.id` to serialize the response triggers a lazy refresh -- and
        # in async context that raises `MissingGreenlet: greenlet_spawn has not
        # been called`, from deep inside response serialization, with an error
        # message that points nowhere near the cause.
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db(
    request_app_state_sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with request_app_state_sessionmaker() as session:
        yield session
