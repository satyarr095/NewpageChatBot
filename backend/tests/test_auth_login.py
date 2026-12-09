"""Login endpoint behaviour, including the anti-enumeration guarantees."""

from __future__ import annotations

from app.core.config import settings
from app.models.user import User
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PW = "correct-horse-battery-staple"
EMAIL = "login@example.com"


async def _signup(client: AsyncClient, api: str, email: str = EMAIL) -> None:
    r = await client.post(f"{api}/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text


def _error_without_request_id(r: object) -> dict[str, object]:
    body = r.json()["error"]  # type: ignore[attr-defined]
    body.pop("request_id", None)
    return dict(body)


async def test_login_succeeds_and_sets_httponly_cookie(client: AsyncClient, api: str) -> None:
    await _signup(client, api)
    r = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    assert body["user"]["email"] == EMAIL
    assert "$argon2" not in r.text

    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert f"Path={settings.refresh_cookie_path}" in cookie
    assert "SameSite=lax" in cookie.replace("samesite", "SameSite")


async def test_login_is_case_insensitive(client: AsyncClient, api: str) -> None:
    await _signup(client, api)
    r = await client.post(f"{api}/auth/login", json={"email": "LOGIN@Example.COM", "password": PW})
    assert r.status_code == 200


async def test_wrong_password_and_unknown_email_are_indistinguishable(
    client: AsyncClient, api: str
) -> None:
    """The core anti-enumeration property.

    If these two responses differ in any way, login becomes an oracle for
    which email addresses are registered.
    """
    await _signup(client, api)
    wrong = await client.post(
        f"{api}/auth/login", json={"email": EMAIL, "password": "wrong-password-here"}
    )
    missing = await client.post(
        f"{api}/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password-here"},
    )
    assert wrong.status_code == missing.status_code == 401
    assert _error_without_request_id(wrong) == _error_without_request_id(missing)


async def test_inactive_user_gets_the_same_generic_error(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    await _signup(client, api)
    user = (await db_session.execute(select(User).where(User.email == EMAIL))).scalar_one()
    user.is_active = False
    await db_session.commit()

    r = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_credentials"


async def test_failed_logins_increment_then_reset(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    await _signup(client, api)
    for _ in range(2):
        await client.post(
            f"{api}/auth/login", json={"email": EMAIL, "password": "wrong-password-xx"}
        )
    user = (await db_session.execute(select(User).where(User.email == EMAIL))).scalar_one()
    assert user.failed_login_count == 2

    await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    await db_session.refresh(user)
    assert user.failed_login_count == 0
    assert user.last_login_at is not None


async def test_account_locks_after_max_failures(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    await _signup(client, api)
    for _ in range(settings.MAX_FAILED_LOGINS):
        await client.post(
            f"{api}/auth/login", json={"email": EMAIL, "password": "wrong-password-xx"}
        )
    user = (await db_session.execute(select(User).where(User.email == EMAIL))).scalar_one()
    assert user.locked_until is not None

    # Even the CORRECT password is refused while locked, with the same error.
    r = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_credentials"


async def test_me_requires_a_valid_access_token(client: AsyncClient, api: str) -> None:
    await _signup(client, api)
    login = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    token = login.json()["access_token"]

    ok = await client.get(f"{api}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json()["email"] == EMAIL

    assert (await client.get(f"{api}/auth/me")).status_code == 401
    for bad in ("Bearer", "Bearer  ", "Basic abc", f"Token {token}"):
        r = await client.get(f"{api}/auth/me", headers={"Authorization": bad})
        assert r.status_code == 401, bad


async def test_refresh_token_is_rejected_as_an_access_token(client: AsyncClient, api: str) -> None:
    """The typ guard, end to end.

    Without it, the long-lived refresh token would authenticate /me and the
    15-minute access-token window would be meaningless.
    """
    await _signup(client, api)
    await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    refresh = client.cookies[settings.REFRESH_COOKIE_NAME]
    r = await client.get(f"{api}/auth/me", headers={"Authorization": f"Bearer {refresh}"})
    assert r.status_code == 401
