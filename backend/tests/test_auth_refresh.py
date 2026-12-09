"""Refresh rotation, reuse detection, and logout.

This is the highest-value group in the suite: rotation bugs are intermittent,
security-relevant, and very hard to reproduce by hand.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from app.core.config import settings
from app.main import create_app
from app.models.session import UserSession
from app.services import auth as auth_service
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PW = "correct-horse-battery-staple"
EMAIL = "rotate@example.com"
COOKIE = settings.REFRESH_COOKIE_NAME


async def _register_and_login(client: AsyncClient, api: str) -> str:
    r = await client.post(f"{api}/auth/signup", json={"email": EMAIL, "password": PW})
    assert r.status_code == 201, r.text
    r = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    assert r.status_code == 200, r.text
    return client.cookies[COOKIE]


async def test_refresh_rotates_the_token(client: AsyncClient, api: str) -> None:
    first = await _register_and_login(client, api)
    r = await client.post(f"{api}/auth/refresh")
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]
    assert client.cookies[COOKIE] != first


async def test_refresh_without_cookie_is_401(client: AsyncClient, api: str) -> None:
    r = await client.post(f"{api}/auth/refresh")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_refresh_token"


async def test_access_token_rejected_at_refresh(client: AsyncClient, api: str) -> None:
    """An access token must not mint new tokens.

    If it could, it would bypass the revocation table entirely -- so logout and
    reuse detection would both be defeated.
    """
    await client.post(f"{api}/auth/signup", json={"email": EMAIL, "password": PW})
    login = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    access = login.json()["access_token"]
    client.cookies.set(COOKIE, access)
    r = await client.post(f"{api}/auth/refresh")
    assert r.status_code == 401


async def test_replaying_a_rotated_token_revokes_the_whole_family(
    client: AsyncClient, api: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse detection.

    The grace window is disabled here so the strict path is what gets tested.
    """
    monkeypatch.setattr(auth_service, "REFRESH_REUSE_GRACE", timedelta(0))

    old = await _register_and_login(client, api)
    await client.post(f"{api}/auth/refresh")
    newest = client.cookies[COOKIE]
    assert newest != old

    # Replay the superseded token.
    client.cookies.set(COOKIE, old)
    replay = await client.post(f"{api}/auth/refresh")
    assert replay.status_code == 401

    # The whole chain must now be dead -- including the token that was valid.
    client.cookies.set(COOKIE, newest)
    assert (await client.post(f"{api}/auth/refresh")).status_code == 401

    rows = (await db_session.execute(select(UserSession))).scalars().all()
    assert rows
    assert all(row.revoked_at is not None for row in rows)
    assert any(row.revoked_reason == "reuse_detected" for row in rows)


async def test_replay_within_grace_window_is_tolerated(client: AsyncClient, api: str) -> None:
    """A double-submitted refresh must not nuke the session.

    Two tabs, a mashed reload, or React StrictMode's double-invoked mount
    effect all replay the same cookie within milliseconds. Treating that as
    theft would log users out constantly in development.
    """
    old = await _register_and_login(client, api)
    assert (await client.post(f"{api}/auth/refresh")).status_code == 200

    client.cookies.set(COOKIE, old)
    replay = await client.post(f"{api}/auth/refresh")
    assert replay.status_code == 200, "replay inside the grace window must succeed"

    client.cookies.set(
        COOKIE, replay.cookies[COOKIE] if COOKIE in replay.cookies else client.cookies[COOKIE]
    )
    assert (await client.post(f"{api}/auth/refresh")).status_code == 200


async def test_concurrent_refresh_with_same_cookie_does_not_kill_session(
    client: AsyncClient, api: str
) -> None:
    """Row locking plus the grace window must survive a genuine race."""
    token = await _register_and_login(client, api)

    app = create_app(settings)
    async with app.router.lifespan_context(app):

        async def one() -> int:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                cookies={COOKIE: token},
            ) as c:
                return (await c.post(f"{api}/auth/refresh")).status_code

        results = await asyncio.gather(one(), one(), one())

    assert 200 in results, f"at least one refresh should succeed, got {results}"
    assert all(code in (200, 401) for code in results)


async def test_logout_revokes_and_clears_cookie(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    token = await _register_and_login(client, api)
    r = await client.post(f"{api}/auth/logout")
    assert r.status_code == 204
    # The Set-Cookie must actually be present, or the browser keeps replaying
    # a dead token on every page load.
    assert "set-cookie" in {k.lower() for k in r.headers}
    assert "Max-Age=0" in r.headers["set-cookie"]

    client.cookies.set(COOKIE, token)
    assert (await client.post(f"{api}/auth/refresh")).status_code == 401

    rows = (await db_session.execute(select(UserSession))).scalars().all()
    assert all(row.revoked_reason == "logout" for row in rows)


async def test_logout_without_cookie_is_still_204(client: AsyncClient, api: str) -> None:
    """Logout must never reveal whether a session existed."""
    assert (await client.post(f"{api}/auth/logout")).status_code == 204


async def test_logout_all_revokes_every_session(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    await client.post(f"{api}/auth/signup", json={"email": EMAIL, "password": PW})
    # Two independent logins == two separate session families.
    first = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    second = await client.post(f"{api}/auth/login", json={"email": EMAIL, "password": PW})
    access = second.json()["access_token"]
    assert first.json()["access_token"]

    r = await client.post(f"{api}/auth/logout-all", headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 204

    rows = (await db_session.execute(select(UserSession))).scalars().all()
    assert len(rows) >= 2
    assert all(row.revoked_at is not None for row in rows)


async def test_refresh_fails_for_deactivated_user(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    from app.models.user import User

    await _register_and_login(client, api)
    user = (await db_session.execute(select(User).where(User.email == EMAIL))).scalar_one()
    user.is_active = False
    await db_session.commit()

    assert (await client.post(f"{api}/auth/refresh")).status_code == 401
