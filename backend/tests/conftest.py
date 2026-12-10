"""Test fixtures.

Environment setup happens BEFORE any ``app`` import, because
``app.core.config`` builds its ``settings`` singleton at import time. Setting
these afterwards would have no effect and the suite would silently run against
the development database.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

# ---- must run before importing anything from `app` -------------------------
_env_path = Path(__file__).resolve().parent.parent / ".env"
_values: dict[str, str] = {}
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            _values[k.strip()] = v.strip()

_test_url = os.environ.get("TEST_DATABASE_URL") or _values.get("TEST_DATABASE_URL")
if not _test_url:
    raise RuntimeError("TEST_DATABASE_URL must be set (see backend/.env.example)")

# Point the whole application at the test database.
os.environ["DATABASE_URL"] = _test_url
os.environ["ENVIRONMENT"] = "local"
# The in-memory limiter is process-global, so leaving it on would let one test
# exhaust the budget and make unrelated tests fail with 429 depending on order.
# The two tests that assert limiting re-enable it explicitly.
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ.setdefault("JWT_SECRET_KEY", _values.get("JWT_SECRET_KEY", "t" * 48))
os.environ.setdefault("PASSWORD_PEPPER", _values.get("PASSWORD_PEPPER", "p" * 48))
# ---------------------------------------------------------------------------

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import build_engine, build_sessionmaker  # noqa: E402
from app.main import create_app  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_PASSWORD = "correct-horse-battery-staple"


@pytest.fixture(scope="session", autouse=True)
def _migrate() -> None:
    """Build the test schema by running the real migrations.

    Running Alembic rather than ``create_all()`` means the migration itself is
    exercised by every test run -- it is the artifact most likely to be broken
    in production, and ``create_all()`` would never catch it.
    """
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture
async def engine() -> AsyncIterator[object]:
    # NullPool: each test gets its own event loop, and a pooled connection
    # created in one loop then reused in another raises "attached to a
    # different loop" -- the most common async-test failure mode.
    eng = build_engine(settings)
    eng.sync_engine.pool._dialect  # noqa: B018  touch to fail early if misconfigured
    yield eng
    await eng.dispose()


@pytest.fixture
async def clean_db() -> AsyncIterator[None]:
    """Truncate between tests so each one starts from an empty database.

    Chosen over a rollback-everything transaction because the service layer
    issues real ``commit()`` calls; truncation exercises that real commit path
    instead of neutralizing it.
    """
    eng = build_engine(settings)
    async with eng.begin() as conn:
        await conn.execute(text("TRUNCATE TABLE user_sessions, users CASCADE"))
    await eng.dispose()
    yield


@pytest.fixture
async def db_session(clean_db: None) -> AsyncIterator[AsyncSession]:
    eng = build_engine(settings)
    maker: async_sessionmaker[AsyncSession] = build_sessionmaker(eng)
    async with maker() as session:
        yield session
    await eng.dispose()


@pytest.fixture
async def client(clean_db: None) -> AsyncIterator[AsyncClient]:
    """An HTTP client bound to the real app, with lifespan executed.

    ``ASGITransport`` alone does not run startup/shutdown, so the engine and
    sessionmaker would never be attached to ``app.state``.
    """
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.fixture
def api() -> str:
    return settings.API_V1_PREFIX
