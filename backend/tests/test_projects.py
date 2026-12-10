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


async def test_deleting_a_project_removes_it(client: AsyncClient, api: str) -> None:
    token = await _user(client, api, "del-owner@example.com")
    project = await _create(client, api, token, "Doomed")
    pid = project["id"]

    r = await client.delete(f"{api}/projects/{pid}", headers=_auth(token))
    assert r.status_code == 204, r.text

    gone = await client.get(f"{api}/projects/{pid}", headers=_auth(token))
    assert gone.status_code == 404
    listed = await client.get(f"{api}/projects", headers=_auth(token))
    assert listed.json() == []


async def test_a_delete_cannot_reach_another_users_project(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    """The security property. A delete that ignored ownership would be far
    worse than a read that did: it destroys data instead of leaking it."""
    owner = await _user(client, api, "del-keep@example.com")
    intruder = await _user(client, api, "del-intruder@example.com")
    project = await _create(client, api, owner, "Not yours")
    pid = project["id"]

    r = await client.delete(f"{api}/projects/{pid}", headers=_auth(intruder))
    # 404, not 403: a 403 would confirm the project exists.
    assert r.status_code == 404

    still_there = await db_session.get(Project, uuid.UUID(str(pid)))
    assert still_there is not None


async def test_deleting_a_project_requires_authentication(client: AsyncClient, api: str) -> None:
    token = await _user(client, api, "del-anon@example.com")
    project = await _create(client, api, token, "Guarded")

    r = await client.delete(f"{api}/projects/{project['id']}")
    assert r.status_code == 401


async def test_deleting_an_absent_project_is_a_404(client: AsyncClient, api: str) -> None:
    token = await _user(client, api, "del-missing@example.com")

    r = await client.delete(f"{api}/projects/{uuid.uuid4()}", headers=_auth(token))
    assert r.status_code == 404


async def test_deleting_a_project_takes_its_documents_chats_and_files(
    client: AsyncClient, api: str, db_session: AsyncSession
) -> None:
    """ "Everything related" is the whole point of the feature.

    Rows go by foreign-key cascade and files go by an explicit call, so this
    asserts both: a cascade that silently stopped working, or a storage path
    that stopped matching, would each leave a deleted project's data behind.
    """
    from app.core.config import settings as app_settings
    from app.ingestion import storage
    from app.ingestion.models import Document, DocumentChunk
    from app.retrieval.models import ChatMessage, ChatSession

    token = await _user(client, api, "del-cascade@example.com")
    project = await _create(client, api, token, "Full project")
    pid = uuid.UUID(str(project["id"]))
    owner = (await db_session.execute(select(Project).where(Project.id == pid))).scalar_one()

    document = Document(
        project_id=pid,
        filename="doc.pdf",
        storage_path=f"{pid}/doc.pdf",
        size_bytes=10,
        status="done",
    )
    db_session.add(document)
    await db_session.flush()
    db_session.add(
        DocumentChunk(
            document_id=document.id,
            project_id=pid,
            chunk_index=0,
            content="body",
            embedding_text="body",
            content_types=["text"],
            page_numbers=[1],
            meta={},
            embedding=[0.0] * app_settings.EMBEDDING_DIM,
        )
    )
    chat = ChatSession(project_id=pid, user_id=owner.user_id, title="A chat")
    db_session.add(chat)
    await db_session.flush()
    db_session.add(ChatMessage(session_id=chat.id, role="user", content="hello"))
    await db_session.commit()
    # Captured before the delete: afterwards these objects are expired, and
    # reading an attribute would try to refresh a row that no longer exists.
    chat_id = chat.id
    document_id = document.id

    # Real bytes on disk, written through the same helper ingestion uses.
    storage.write_document(pid, document_id, b"%PDF-1.4 fake")
    project_dir = storage.upload_root() / str(pid)
    assert project_dir.is_dir()

    r = await client.delete(f"{api}/projects/{pid}", headers=_auth(token))
    assert r.status_code == 204, r.text

    db_session.expire_all()
    assert (
        await db_session.execute(select(Document).where(Document.project_id == pid))
    ).first() is None
    assert (
        await db_session.execute(select(DocumentChunk).where(DocumentChunk.project_id == pid))
    ).first() is None
    assert (
        await db_session.execute(select(ChatSession).where(ChatSession.project_id == pid))
    ).first() is None
    assert (
        await db_session.execute(select(ChatMessage).where(ChatMessage.session_id == chat_id))
    ).first() is None
    assert not project_dir.exists(), "the project's uploaded files were left on disk"
