"""Signup endpoint behaviour."""

from __future__ import annotations

from app.models.user import User
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PW = "correct-horse-battery-staple"


async def test_signup_creates_user(client: AsyncClient, api: str) -> None:
    r = await client.post(f"{api}/auth/signup", json={"email": "new@example.com", "password": PW})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "new@example.com"
    assert body["is_active"] is True


async def test_signup_response_exposes_no_secrets(client: AsyncClient, api: str) -> None:
    """The response must be exactly the public fields -- no hash, ever."""
    r = await client.post(
        f"{api}/auth/signup", json={"email": "nosecret@example.com", "password": PW}
    )
    assert set(r.json()) == {"id", "email", "is_active", "created_at"}
    assert "$argon2" not in r.text
    assert "password" not in r.text
    assert PW not in r.text


async def test_signup_normalizes_email(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    r = await client.post(
        f"{api}/auth/signup",
        json={"email": "  MiXeD.Case@Example.COM  ", "password": PW},
    )
    assert r.status_code == 201
    assert r.json()["email"] == "mixed.case@example.com"
    stored = (
        (await db_session.execute(select(User.email).where(User.email.isnot(None)))).scalars().all()
    )
    assert "mixed.case@example.com" in stored


async def test_duplicate_email_conflicts(client: AsyncClient, api: str) -> None:
    payload = {"email": "dupe@example.com", "password": PW}
    assert (await client.post(f"{api}/auth/signup", json=payload)).status_code == 201
    r = await client.post(f"{api}/auth/signup", json=payload)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "email_already_registered"


async def test_duplicate_differing_only_in_case_conflicts(client: AsyncClient, api: str) -> None:
    """Case-insensitive uniqueness: otherwise two accounts share an address."""
    await client.post(f"{api}/auth/signup", json={"email": "case@example.com", "password": PW})
    r = await client.post(f"{api}/auth/signup", json={"email": "CASE@Example.com", "password": PW})
    assert r.status_code == 409


async def test_weak_password_rejected_without_echoing_it(client: AsyncClient, api: str) -> None:
    """Regression guard for a real leak.

    FastAPI's default validation handler serializes Pydantic's ``input`` key,
    which holds the submitted value -- so a rejected password would be returned
    to the client and written to logs. Verified that a ``SecretStr`` field does
    NOT prevent this, so the sanitizing handler is the only protection.
    """
    secret = "shortpw"
    r = await client.post(
        f"{api}/auth/signup", json={"email": "weak@example.com", "password": secret}
    )
    assert r.status_code == 422
    assert secret not in r.text
    assert r.json()["error"]["details"][0]["field"] == "password"


async def test_invalid_email_rejected(client: AsyncClient, api: str) -> None:
    r = await client.post(f"{api}/auth/signup", json={"email": "not-an-email", "password": PW})
    assert r.status_code == 422


async def test_extra_fields_rejected(client: AsyncClient, api: str) -> None:
    """extra='forbid' stops a client smuggling e.g. is_active into signup."""
    r = await client.post(
        f"{api}/auth/signup",
        json={"email": "x@example.com", "password": PW, "is_active": True},
    )
    assert r.status_code == 422


async def test_stored_hash_is_argon2id_and_unique_per_user(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    for email in ("a@example.com", "b@example.com"):
        await client.post(f"{api}/auth/signup", json={"email": email, "password": PW})
    hashes = (await db_session.execute(select(User.password_hash))).scalars().all()
    assert len(hashes) == 2
    assert all(h.startswith("$argon2id$") for h in hashes)
    # Identical passwords, different hashes -> per-user salt is real.
    assert hashes[0] != hashes[1]


async def test_plaintext_password_not_in_database(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    await client.post(f"{api}/auth/signup", json={"email": "plain@example.com", "password": PW})
    rows = (await db_session.execute(select(User))).scalars().all()
    assert rows
    for row in rows:
        assert PW not in row.password_hash


async def test_validation_message_has_no_pydantic_prefix(client: AsyncClient, api: str) -> None:
    """Field error messages must be user-facing copy, not Pydantic internals.

    Pydantic prepends "Value error, " whenever a validator raises a plain
    ValueError, and that prefix was rendering verbatim in the UI. Stripping it
    client-side would mean the frontend rewriting server copy, so it is removed
    where the envelope is built.
    """
    r = await client.post(
        f"{api}/auth/signup",
        json={"email": "prefix@example.com", "password": "a" * 14},
    )
    assert r.status_code == 422
    message = r.json()["error"]["details"][0]["message"]
    assert not message.startswith("Value error")
    assert not message.startswith("Assertion failed")
    assert message == "Password is too repetitive. Please choose another."


async def test_min_length_message_is_clean(client: AsyncClient, api: str) -> None:
    r = await client.post(
        f"{api}/auth/signup", json={"email": "p2@example.com", "password": "shortpw"}
    )
    assert r.json()["error"]["details"][0]["message"] == (
        "Password must be at least 12 characters."
    )
