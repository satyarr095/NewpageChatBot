"""Health probes, error envelope shape, and configuration hardening."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from httpx import AsyncClient
from pydantic import ValidationError

GOOD_SECRET = "Kq7mZ2xR9vTnB4wL6yPdS8jHcF3aQ1eU5gNzXoMrVbY0iJkT"


async def test_health_is_ok(client: AsyncClient, api: str) -> None:
    r = await client.get(f"{api}/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_readiness_checks_the_database(client: AsyncClient, api: str) -> None:
    r = await client.get(f"{api}/health/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


async def test_security_headers_present(client: AsyncClient, api: str) -> None:
    r = await client.get(f"{api}/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-request-id"]


async def test_request_id_is_echoed(client: AsyncClient, api: str) -> None:
    r = await client.get(f"{api}/health", headers={"X-Request-ID": "my-trace-id"})
    assert r.headers["x-request-id"] == "my-trace-id"


async def test_error_envelope_shape(client: AsyncClient, api: str) -> None:
    r = await client.get(f"{api}/auth/me")
    assert r.status_code == 401
    err = r.json()["error"]
    assert set(err) == {"code", "message", "details", "request_id"}
    assert err["request_id"]


# ------------------------------------------------------------------ config
def _settings(**kw: object) -> Settings:
    base: dict[str, object] = {
        "DATABASE_URL": "postgresql+asyncpg://u:p@h/d",
        "JWT_SECRET_KEY": GOOD_SECRET,
        "PASSWORD_PEPPER": GOOD_SECRET,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def test_short_secret_refused() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        _settings(JWT_SECRET_KEY="tooshort")


@pytest.mark.parametrize(
    "placeholder",
    ["changeme", "CHANGEME", "changeme-changeme-changeme-changeme", "secret"],
)
def test_placeholder_secret_refused(placeholder: str) -> None:
    """Padding a placeholder out to the length minimum must not get through."""
    with pytest.raises(ValidationError, match="placeholder"):
        _settings(PASSWORD_PEPPER=placeholder)


def test_low_entropy_secret_refused() -> None:
    with pytest.raises(ValidationError, match="variety"):
        _settings(JWT_SECRET_KEY="a" * 48)


def test_sync_database_url_refused() -> None:
    with pytest.raises(ValidationError, match="asyncpg"):
        _settings(DATABASE_URL="postgresql://u:p@h/d")


def test_production_refuses_insecure_cookie() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        _settings(
            ENVIRONMENT="production",
            COOKIE_SECURE=False,
            CORS_ORIGINS=["https://app.example.com"],
            ALLOWED_HOSTS=["app.example.com"],
        )


def test_production_refuses_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        _settings(
            ENVIRONMENT="production",
            COOKIE_SECURE=True,
            CORS_ORIGINS=["*"],
            ALLOWED_HOSTS=["app.example.com"],
        )


def test_valid_production_config_accepted() -> None:
    cfg = _settings(
        ENVIRONMENT="production",
        COOKIE_SECURE=True,
        CORS_ORIGINS=["https://app.example.com"],
        ALLOWED_HOSTS=["app.example.com"],
    )
    assert cfg.is_production


def test_secrets_are_masked_in_repr() -> None:
    """A settings dump must never print the signing key or the pepper."""
    cfg = _settings()
    assert GOOD_SECRET not in repr(cfg)
    assert GOOD_SECRET not in str(cfg.JWT_SECRET_KEY)
