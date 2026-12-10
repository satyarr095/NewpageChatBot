"""WebSocket handshake and frame contract, plus the chat REST endpoints.

Synchronous on purpose: Starlette's TestClient is the only client here that
speaks WebSocket, and it drives the app through its own portal. No network --
embeddings and every model call are replaced.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.config import settings
from app.main import create_app
from app.retrieval import ws as ws_module
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

PW = "correct-horse-battery-staple"
ORIGIN = "http://localhost:5173"
ANSWER = "EMEA led revenue [1]. Margin held steady."


class _FakeEmbeddings:
    async def aembed_query(self, _text: str) -> list[float]:
        vector = [0.0] * settings.EMBEDDING_DIM
        vector[0] = 1.0
        return vector


class _FakeChunk:
    def __init__(self, text_: str) -> None:
        self.text = text_


class _FakeChatModel:
    """Streams a fixed answer, slowly enough that a cancel can land."""

    def __init__(self, *, delay: float = 0.0) -> None:
        self._delay = delay

    def with_structured_output(self, _schema: object) -> _FakeChatModel:
        return self

    async def ainvoke(self, _messages: object) -> Any:
        from app.retrieval.schemas import RerankResult

        return RerankResult(items=[])

    async def astream(self, _messages: object) -> AsyncIterator[_FakeChunk]:
        import asyncio

        for word in ANSWER.split(" "):
            if self._delay:
                await asyncio.sleep(self._delay)
            yield _FakeChunk(word + " ")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace every outbound call the pipeline would make."""
    monkeypatch.setattr(settings, "OPENAI_API_KEY", SecretStr("test-key"))
    # Reranking is exercised in test_retrieval; here it would only add a mock.
    monkeypatch.setattr(settings, "RERANKER", "none")
    monkeypatch.setattr("app.ingestion.embedder.build_embeddings", lambda: _FakeEmbeddings())
    monkeypatch.setattr(
        "app.retrieval.condenser.build_chat_model", lambda *a, **k: _FakeChatModel()
    )
    monkeypatch.setattr(
        "app.retrieval.generator.build_chat_model", lambda *a, **k: _FakeChatModel()
    )


@pytest.fixture
def _truncate() -> None:
    """The async clean_db fixture cannot be used from these sync tests.

    Runs the same truncation on a throwaway loop rather than pulling in a
    synchronous driver just for this.
    """
    import asyncio

    from app.db.session import build_engine

    async def go() -> None:
        engine = build_engine(settings)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE user_sessions, users CASCADE"))
        await engine.dispose()

    asyncio.run(go())


@pytest.fixture
def tc(_truncate: None) -> Iterator[TestClient]:
    """TestClient reports its host as the literal "testclient", which is not
    an IP. That is left as-is deliberately: `_client_ip` now drops a host it
    cannot parse, so the default exercises the same path a Unix-socket
    upstream would."""
    with TestClient(create_app(settings)) as client:
        yield client


def _signup(tc: TestClient, email: str) -> str:
    api = settings.API_V1_PREFIX
    assert tc.post(f"{api}/auth/signup", json={"email": email, "password": PW}).status_code == 201
    r = tc.post(f"{api}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    token: str = r.json()["access_token"]
    return token


def _project(tc: TestClient, token: str, name: str = "Chat") -> str:
    r = tc.post(
        f"{settings.API_V1_PREFIX}/projects",
        json={"name": name},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 201
    pid: str = r.json()["id"]
    return pid


def _ws_url(project_id: str) -> str:
    return f"{settings.API_V1_PREFIX}/projects/{project_id}/chat/ws"


def _close_code(tc: TestClient, project_id: str, *, origin: str | None, first: Any) -> int:
    """Open a socket, optionally send a first frame, return the close code."""
    headers = {"origin": origin} if origin is not None else {}
    try:
        with tc.websocket_connect(_ws_url(project_id), headers=headers) as ws:
            if first is not None:
                ws.send_json(first)
            ws.receive_json()
    except WebSocketDisconnect as exc:
        return int(exc.code)
    raise AssertionError("socket was not closed")


# ------------------------------------------------------------------ handshake


def test_a_foreign_origin_is_refused(tc: TestClient) -> None:
    """CORS middleware does not run for WebSockets, so this is the only guard."""
    token = _signup(tc, "ws-origin@example.com")
    pid = _project(tc, token)
    assert _close_code(tc, pid, origin="https://evil.example", first=None) == 4403


def test_a_missing_origin_header_is_refused(tc: TestClient) -> None:
    token = _signup(tc, "ws-noorigin@example.com")
    pid = _project(tc, token)
    assert _close_code(tc, pid, origin=None, first=None) == 4403


def test_a_first_frame_that_is_not_auth_is_refused(tc: TestClient) -> None:
    token = _signup(tc, "ws-noauth@example.com")
    pid = _project(tc, token)
    assert _close_code(tc, pid, origin=ORIGIN, first={"type": "ask", "content": "hi"}) == 4408


def test_silence_past_the_auth_timeout_is_refused(
    tc: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "CHAT_WS_AUTH_TIMEOUT_SECONDS", 1)
    token = _signup(tc, "ws-silent@example.com")
    pid = _project(tc, token)
    assert _close_code(tc, pid, origin=ORIGIN, first=None) == 4408


def test_a_bad_token_is_refused(tc: TestClient) -> None:
    token = _signup(tc, "ws-badtoken@example.com")
    pid = _project(tc, token)
    code = _close_code(tc, pid, origin=ORIGIN, first={"type": "auth", "token": "not-a-jwt"})
    assert code == 4401


def test_another_users_project_is_refused(tc: TestClient) -> None:
    alice = _signup(tc, "ws-alice@example.com")
    bob = _signup(tc, "ws-bob@example.com")
    bobs = _project(tc, bob, "Bob project")
    code = _close_code(tc, bobs, origin=ORIGIN, first={"type": "auth", "token": alice})
    assert code == 4404
    # A project that never existed must look identical.
    missing = _close_code(
        tc, str(uuid.uuid4()), origin=ORIGIN, first={"type": "auth", "token": alice}
    )
    assert missing == 4404


# ------------------------------------------------------------------ the ask


@contextmanager
def _authed(tc: TestClient, token: str, pid: str) -> Iterator[Any]:
    """A context manager, not a bare socket: TestClient drives the app from a
    portal thread, and leaving the websocket context unexited hangs teardown
    rather than failing."""
    with tc.websocket_connect(_ws_url(pid), headers={"origin": ORIGIN}) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json() == {"type": "ready"}
        yield ws


def _drain(ws: Any) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    while True:
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] in ("done", "error"):
            return frames


def _messages(tc: TestClient, token: str, pid: str, session_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = tc.get(
        f"{settings.API_V1_PREFIX}/projects/{pid}/chat/sessions/{session_id}/messages",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    return rows


def test_frames_arrive_in_the_contracted_order_and_rows_persist(tc: TestClient) -> None:
    token = _signup(tc, "ws-flow@example.com")
    pid = _project(tc, token)

    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "r1", "session_id": None, "content": "hi?"})
        frames = _drain(ws)

    kinds = [f["type"] for f in frames]
    assert kinds[0] == "session"
    assert kinds[-1] == "done"
    # Sources must be known before the first token, so the UI can show them.
    assert kinds.index("sources") < kinds.index("token")
    assert set(kinds[1:-1]) <= {"status", "sources", "token"}
    assert all(f.get("request_id") == "r1" for f in frames)

    stages = [f["stage"] for f in frames if f["type"] == "status"]
    assert stages == ["condensing", "searching", "reranking", "generating"]

    answer = "".join(f["delta"] for f in frames if f["type"] == "token")
    assert answer.strip() == ANSWER

    rows = _messages(tc, token, pid, frames[0]["session_id"])
    assert [r["role"] for r in rows] == ["user", "assistant"]
    assert rows[1]["status"] == "complete"
    assert rows[1]["content"].strip() == ANSWER


def test_a_second_ask_while_one_is_running_is_rejected(
    tc: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.retrieval.generator.build_chat_model", lambda *a, **k: _FakeChatModel(delay=0.2)
    )
    token = _signup(tc, "ws-busy@example.com")
    pid = _project(tc, token)

    codes: list[str] = []
    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "a", "session_id": None, "content": "one?"})
        ws.receive_json()  # session
        ws.send_json({"type": "ask", "request_id": "b", "session_id": None, "content": "two?"})
        while True:
            frame = ws.receive_json()
            if frame["type"] == "error":
                codes.append(frame["code"])
            if frame["type"] == "done":
                break
    assert "busy" in codes


def test_cancel_mid_stream_persists_a_partial_answer(
    tc: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.retrieval.generator.build_chat_model", lambda *a, **k: _FakeChatModel(delay=0.3)
    )
    token = _signup(tc, "ws-cancel@example.com")
    pid = _project(tc, token)

    session_id = ""
    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "c", "session_id": None, "content": "long?"})
        while True:
            frame = ws.receive_json()
            if frame["type"] == "session":
                session_id = frame["session_id"]
            if frame["type"] == "token":
                break
        ws.send_json({"type": "cancel", "request_id": "c"})
        while ws.receive_json()["type"] != "done":
            pass

    assistant = _messages(tc, token, pid, session_id)[1]
    assert assistant["status"] == "partial"
    # Whatever arrived before the stop is kept, not discarded.
    assert 0 < len(assistant["content"]) < len(ANSWER)


def test_an_empty_question_is_rejected_without_closing_the_socket(tc: TestClient) -> None:
    token = _signup(tc, "ws-empty@example.com")
    pid = _project(tc, token)

    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "e", "session_id": None, "content": "   "})
        frame = ws.receive_json()
        assert frame["type"] == "error"
        assert frame["code"] == "invalid_question"
        # The connection survives so the user can simply ask again.
        ws.send_json({"type": "ask", "request_id": "e2", "session_id": None, "content": "ok?"})
        assert ws.receive_json()["type"] == "session"
        _drain(ws)


def test_chat_unavailable_when_no_api_key(tc: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    token = _signup(tc, "ws-nokey@example.com")
    pid = _project(tc, token)

    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "k", "session_id": None, "content": "hi?"})
        frame = ws.receive_json()
        assert frame["type"] == "error"
        assert frame["code"] == "chat_unavailable"


# ---------------------------------------------------------------------- REST


def _one_session(tc: TestClient, token: str, pid: str) -> str:
    with _authed(tc, token, pid) as ws:
        ws.send_json({"type": "ask", "request_id": "s", "session_id": None, "content": "hi?"})
        session_id: str = ws.receive_json()["session_id"]
        _drain(ws)
    return session_id


def test_a_foreign_session_is_not_readable_or_deletable(tc: TestClient) -> None:
    alice = _signup(tc, "rest-alice@example.com")
    bob = _signup(tc, "rest-bob@example.com")
    alice_project = _project(tc, alice, "Alice")
    session_id = _one_session(tc, alice, alice_project)

    api = settings.API_V1_PREFIX
    bob_project = _project(tc, bob, "Bob")
    bob_auth = {"Authorization": f"Bearer {bob}"}

    # Not through Bob's own project...
    assert (
        tc.get(
            f"{api}/projects/{bob_project}/chat/sessions/{session_id}/messages", headers=bob_auth
        ).status_code
        == 404
    )
    assert (
        tc.delete(
            f"{api}/projects/{bob_project}/chat/sessions/{session_id}", headers=bob_auth
        ).status_code
        == 404
    )
    # ...nor by naming Alice's project directly.
    assert (
        tc.get(f"{api}/projects/{alice_project}/chat/sessions", headers=bob_auth).status_code == 404
    )


def test_deleting_a_session_removes_its_messages(tc: TestClient) -> None:
    token = _signup(tc, "rest-delete@example.com")
    pid = _project(tc, token)
    api = settings.API_V1_PREFIX
    auth = {"Authorization": f"Bearer {token}"}
    session_id = _one_session(tc, token, pid)

    assert len(tc.get(f"{api}/projects/{pid}/chat/sessions", headers=auth).json()) == 1
    deleted = tc.delete(f"{api}/projects/{pid}/chat/sessions/{session_id}", headers=auth)
    assert deleted.status_code == 204
    assert tc.get(f"{api}/projects/{pid}/chat/sessions", headers=auth).json() == []
    # The cascade is the database's job, not the service's.
    assert (
        tc.get(
            f"{api}/projects/{pid}/chat/sessions/{session_id}/messages", headers=auth
        ).status_code
        == 404
    )


def test_the_chunk_endpoint_never_returns_storage_locations(tc: TestClient) -> None:
    from app.retrieval.schemas import ChunkRead

    token = _signup(tc, "rest-chunk@example.com")
    pid = _project(tc, token)

    missing = tc.get(
        f"{settings.API_V1_PREFIX}/projects/{pid}/chunks/{uuid.uuid4()}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing.status_code == 404

    exposed = set(ChunkRead.model_fields)
    assert exposed == {
        "chunk_id",
        "filename",
        "page_numbers",
        "content",
        "tables_html",
        # Generated table text, not a server-side location: safe to show.
        "tables_markdown",
    }
    assert "storage_path" not in exposed
    assert "image_paths" not in exposed


def test_a_burst_of_questions_is_rate_limited(tc: TestClient) -> None:
    """The limit is checked before the question is validated, so this costs no
    model calls -- and that ordering is the point: a flood of junk frames must
    be cut off just as a flood of real ones is."""
    token = _signup(tc, "ws-rate@example.com")
    pid = _project(tc, token)

    codes: list[str] = []
    with _authed(tc, token, pid) as ws:
        for i in range(settings.CHAT_RATE_LIMIT_PER_MINUTE + 2):
            ws.send_json(
                {"type": "ask", "request_id": f"q{i}", "session_id": None, "content": "   "}
            )
            codes.append(ws.receive_json()["code"])

    assert (
        codes[: settings.CHAT_RATE_LIMIT_PER_MINUTE]
        == ["invalid_question"] * settings.CHAT_RATE_LIMIT_PER_MINUTE
    )
    assert codes[settings.CHAT_RATE_LIMIT_PER_MINUTE] == "rate_limited"


def test_a_socket_cannot_outlive_its_token(tc: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A WebSocket can stay open for hours. Re-checking `exp` on every ask is
    what stops a 15-minute credential from becoming an all-day one."""
    token = _signup(tc, "ws-expiry@example.com")
    pid = _project(tc, token)

    with _authed(tc, token, pid) as ws:
        # Jump past the token's expiry without waiting for it. The real clock
        # is captured first: a lambda calling time.time() would be calling the
        # very function being replaced.
        now = time.time()
        monkeypatch.setattr(
            ws_module, "time", SimpleNamespace(time=lambda: now + 3600), raising=True
        )
        ws.send_json({"type": "ask", "request_id": "x", "session_id": None, "content": "hi?"})
        with pytest.raises(WebSocketDisconnect) as caught:
            ws.receive_json()
    assert caught.value.code == ws_module.CLOSE_UNAUTHORIZED
