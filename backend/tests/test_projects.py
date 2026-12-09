"""Project endpoints, focused on tenant isolation.

Scope is deliberately narrow (user-directed): these cover the security
property -- one user's projects must be invisible and unreachable to another --
plus the handful of core behaviours. Exhaustive per-branch validation coverage
is not attempted here.
"""

from __future__ import annotations

import uuid

from app.models.project import Project
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PW = "correct-horse-battery-staple"


async def _user(client: AsyncClient, api: str, email: str) -> str:
    """Register, log in, and return the access token."""
    r = await client.post(f"{api}/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    r = await client.post(f"{api}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    token: str = r.json()["access_token"]
    return token


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create(client: AsyncClient, api: str, token: str, name: str) -> dict[str, object]:
    r = await client.post(f"{api}/projects", json={"name": name}, headers=_auth(token))
    assert r.status_code == 201, r.text
    body: dict[str, object] = r.json()
    return body


async def test_create_requires_authentication(client: AsyncClient, api: str) -> None:
    r = await client.post(f"{api}/projects", json={"name": "No token"})
    assert r.status_code == 401
    # The owner can only come from a token, so there is no anonymous create.
    assert r.json()["error"]["code"] == "invalid_token"


async def test_create_persists_against_the_calling_user(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    token = await _user(client, api, "owner@example.com")
    r = await client.post(
        f"{api}/projects",
        json={"name": "  Contract review  ", "description": "  Q4 vendor contracts  "},
        headers=_auth(token),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    # Trimmed on the way in, and the owner is never echoed back.
    assert body["name"] == "Contract review"
    assert body["description"] == "Q4 vendor contracts"
    assert "user_id" not in body

    me = await client.get(f"{api}/auth/me", headers=_auth(token))
    row = (await db_session.execute(select(Project))).scalar_one()
    assert str(row.user_id) == me.json()["id"]


async def test_list_returns_only_your_own_projects(client: AsyncClient, api: str) -> None:
    alice = await _user(client, api, "alice@example.com")
    bob = await _user(client, api, "bob@example.com")

    await _create(client, api, alice, "Alice first")
    await _create(client, api, alice, "Alice second")
    await _create(client, api, bob, "Bob only")

    r = await client.get(f"{api}/projects", headers=_auth(alice))
    assert r.status_code == 200
    names = [p["name"] for p in r.json()]
    # Newest first, and Bob's project is absent entirely.
    assert names == ["Alice second", "Alice first"]

    r = await client.get(f"{api}/projects", headers=_auth(bob))
    assert [p["name"] for p in r.json()] == ["Bob only"]


async def test_another_users_project_is_indistinguishable_from_a_missing_one(
    client: AsyncClient, api: str
) -> None:
    """The anti-oracle guarantee: 404 for both, with identical bodies.

    A 403 for "exists but not yours" would confirm that an id is a real
    project, letting an attacker enumerate other users' projects by id.
    """
    alice = await _user(client, api, "alice2@example.com")
    bob = await _user(client, api, "bob2@example.com")
    bobs_project = await _create(client, api, bob, "Bob private")

    real_but_foreign = await client.get(
        f"{api}/projects/{bobs_project['id']}", headers=_auth(alice)
    )
    never_existed = await client.get(f"{api}/projects/{uuid.uuid4()}", headers=_auth(alice))

    assert real_but_foreign.status_code == never_existed.status_code == 404

    def _body(r: object) -> dict[str, object]:
        body = r.json()["error"]  # type: ignore[attr-defined]
        body.pop("request_id", None)  # differs per request by design
        return dict(body)

    assert _body(real_but_foreign) == _body(never_existed)

    # And the owner can still reach it, so the 404 is about the caller.
    assert (
        await client.get(f"{api}/projects/{bobs_project['id']}", headers=_auth(bob))
    ).status_code == 200


async def test_blank_name_is_rejected(client: AsyncClient, api: str) -> None:
    token = await _user(client, api, "blank@example.com")
    r = await client.post(f"{api}/projects", json={"name": "   "}, headers=_auth(token))
    assert r.status_code == 422
    detail = r.json()["error"]["details"][0]
    assert detail["field"] == "name"
    # The handler strips Pydantic's "Value error, " prefix, so this is the
    # message as a user would read it.
    assert detail["message"] == "Enter a project name."


async def test_overlong_name_is_rejected(client: AsyncClient, api: str) -> None:
    token = await _user(client, api, "long@example.com")
    r = await client.post(f"{api}/projects", json={"name": "a" * 121}, headers=_auth(token))
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["field"] == "name"


async def test_client_cannot_name_a_different_owner(client: AsyncClient, api: str) -> None:
    """``extra="forbid"`` makes a smuggled user_id a loud failure."""
    alice = await _user(client, api, "alice3@example.com")
    r = await client.post(
        f"{api}/projects",
        json={"name": "Spoofed", "user_id": str(uuid.uuid4())},
        headers=_auth(alice),
    )
    assert r.status_code == 422
