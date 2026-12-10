"""Document upload endpoints, plus unit tests for the two pure pipeline steps.

Nothing here touches the network: ``run_ingestion`` is replaced, and the
enricher tests drive its fallback paths rather than any provider.
"""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from app.core.config import settings
from app.ingestion import enricher, parser, separator, storage
from app.ingestion.models import Document
from app.ingestion.schemas import ChunkImage, ChunkParts, ChunkTable
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PW = "correct-horse-battery-staple"
PDF = b"%PDF-1.7\n% minimal but genuine magic bytes\n"


@pytest.fixture(autouse=True)
def _uploads_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep test uploads out of the real ./data directory."""
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[list[uuid.UUID]]:
    """Replace the background pipeline and record what it was asked to do.

    Without this the real pipeline would run inside the test request, reaching
    for unstructured, OpenAI and xAI.
    """
    calls: list[list[uuid.UUID]] = []

    async def fake_run_ingestion(_sessionmaker: object, ids: list[uuid.UUID]) -> None:
        calls.append(list(ids))

    monkeypatch.setattr("app.ingestion.router.run_ingestion", fake_run_ingestion)
    return calls


async def _token(client: AsyncClient, api: str, email: str) -> str:
    r = await client.post(f"{api}/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    r = await client.post(f"{api}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    token: str = r.json()["access_token"]
    return token


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _project(client: AsyncClient, api: str, token: str, name: str = "Docs") -> str:
    r = await client.post(f"{api}/projects", json={"name": name}, headers=_auth(token))
    assert r.status_code == 201, r.text
    project_id: str = r.json()["id"]
    return project_id


def _files(count: int, *, data: bytes = PDF, name: str = "report") -> list[tuple[str, Any]]:
    return [("files", (f"{name}{i}.pdf", data, "application/pdf")) for i in range(count)]


# --------------------------------------------------------------------- upload


async def test_upload_requires_authentication(client: AsyncClient, api: str) -> None:
    r = await client.post(f"{api}/projects/{uuid.uuid4()}/documents", files=_files(1))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_token"


async def test_another_users_project_is_indistinguishable_from_a_missing_one(
    client: AsyncClient, api: str, queued: list[list[uuid.UUID]]
) -> None:
    alice = await _token(client, api, "doc-alice@example.com")
    bob = await _token(client, api, "doc-bob@example.com")
    bobs_project = await _project(client, api, bob)

    foreign = await client.post(
        f"{api}/projects/{bobs_project}/documents", files=_files(1), headers=_auth(alice)
    )
    missing = await client.post(
        f"{api}/projects/{uuid.uuid4()}/documents", files=_files(1), headers=_auth(alice)
    )
    assert foreign.status_code == missing.status_code == 404

    def body(r: Any) -> dict[str, Any]:
        payload = r.json()["error"]
        payload.pop("request_id", None)
        return dict(payload)

    assert body(foreign) == body(missing)
    # Rejected before any byte was read, so nothing was queued.
    assert queued == []


async def test_too_many_files_is_rejected(
    client: AsyncClient, api: str, queued: list[list[uuid.UUID]]
) -> None:
    token = await _token(client, api, "doc-many@example.com")
    project = await _project(client, api, token)
    r = await client.post(
        f"{api}/projects/{project}/documents",
        files=_files(settings.INGEST_MAX_FILES + 1),
        headers=_auth(token),
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "too_many_files"
    assert queued == []


async def test_non_pdf_bytes_named_pdf_are_rejected(
    client: AsyncClient, api: str, queued: list[list[uuid.UUID]]
) -> None:
    """The extension and the declared content type are both client-controlled."""
    token = await _token(client, api, "doc-fake@example.com")
    project = await _project(client, api, token)
    r = await client.post(
        f"{api}/projects/{project}/documents",
        files=[("files", ("totally.pdf", b"PK\x03\x04 this is a zip", "application/pdf"))],
        headers=_auth(token),
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "not_a_pdf"
    assert "totally.pdf" in r.json()["error"]["message"]
    assert queued == []


async def test_oversized_upload_is_rejected(
    client: AsyncClient, api: str, queued: list[list[uuid.UUID]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drives the real size guard with a lowered ceiling.

    The logic under test is the running total across 1 MB reads; pushing 20 MB
    through the test client to prove it would only make the suite slower.
    """
    monkeypatch.setattr(settings, "INGEST_MAX_TOTAL_MB", 1)
    token = await _token(client, api, "doc-big@example.com")
    project = await _project(client, api, token)
    oversized = PDF + b"\x00" * (2 * 1024 * 1024)
    r = await client.post(
        f"{api}/projects/{project}/documents",
        files=_files(1, data=oversized),
        headers=_auth(token),
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "upload_too_large"
    assert queued == []


async def test_valid_upload_accepts_queues_and_persists(
    client: AsyncClient, api: str, db_session: AsyncSession, queued: list[list[uuid.UUID]]
) -> None:
    token = await _token(client, api, "doc-ok@example.com")
    project = await _project(client, api, token)

    r = await client.post(
        f"{api}/projects/{project}/documents",
        files=_files(2),
        headers=_auth(token),
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert len(body) == 2
    assert {d["status"] for d in body} == {"pending"}
    assert all(d["total_chunks"] == 0 and d["error"] is None for d in body)
    # storage_path is server-side detail and must not be exposed.
    assert "storage_path" not in body[0]

    rows = (await db_session.execute(select(Document))).scalars().all()
    assert len(rows) == 2
    for row in rows:
        assert row.status == "pending"
        assert str(row.project_id) == project
        assert (storage.upload_root() / row.storage_path).exists()
        # The path is built from ids, never from the client's filename.
        assert str(row.id) in row.storage_path

    assert len(queued) == 1
    assert sorted(queued[0]) == sorted(row.id for row in rows)


async def test_list_is_scoped_to_the_owner(
    client: AsyncClient, api: str, queued: list[list[uuid.UUID]]
) -> None:
    alice = await _token(client, api, "doc-list-a@example.com")
    bob = await _token(client, api, "doc-list-b@example.com")
    alice_project = await _project(client, api, alice, "Alice docs")
    bob_project = await _project(client, api, bob, "Bob docs")

    await client.post(
        f"{api}/projects/{alice_project}/documents", files=_files(1), headers=_auth(alice)
    )
    await client.post(
        f"{api}/projects/{bob_project}/documents", files=_files(1), headers=_auth(bob)
    )

    r = await client.get(f"{api}/projects/{alice_project}/documents", headers=_auth(alice))
    assert r.status_code == 200
    assert len(r.json()) == 1

    # Bob cannot read Alice's list, and gets the same 404 as for a missing one.
    r = await client.get(f"{api}/projects/{alice_project}/documents", headers=_auth(bob))
    assert r.status_code == 404


# ------------------------------------------------------------------ separator


@dataclass
class _Meta:
    page_number: int | None = None
    text_as_html: str | None = None
    image_base64: str | None = None
    image_mime_type: str | None = None
    orig_elements: list[Any] | None = None


@dataclass
class _Element:
    category: str
    text: str = ""
    metadata: _Meta = None  # type: ignore[assignment]


def test_separator_sorts_tables_images_and_pages() -> None:
    import base64

    png = b"\x89PNG\r\n\x1a\nfake-bytes"
    originals = [
        _Element("Title", "Q4 Report", _Meta(page_number=1)),
        _Element(
            "Table",
            "flattened",
            _Meta(page_number=1, text_as_html="<table><tr><td>1</td></tr></table>"),
        ),
        _Element(
            "Image",
            "",
            _Meta(
                page_number=2,
                image_base64=base64.b64encode(png).decode(),
                image_mime_type="image/png",
            ),
        ),
        # An Image with no payload must be skipped, not crash.
        _Element("Image", "", _Meta(page_number=2)),
    ]
    chunk = _Element("CompositeElement", "Q4 Report body", _Meta(orig_elements=originals))

    parts = separator.separate(chunk)

    assert parts.text == "Q4 Report body"
    assert parts.tables_html == ["<table><tr><td>1</td></tr></table>"]
    assert len(parts.images) == 1
    assert parts.images[0].data == png
    assert parts.images[0].mime_type == "image/png"
    assert parts.images[0].page_number == 2
    assert parts.page_numbers == [1, 2]
    assert parts.element_types == ["Title", "Table", "Image"]
    assert parts.has_table is True
    assert parts.has_image is True
    assert parts.content_types == ["text", "table", "image"]


def test_separator_handles_a_plain_text_chunk() -> None:
    chunk = _Element("CompositeElement", "just prose", _Meta(orig_elements=[]))
    parts = separator.separate(chunk)
    assert parts.has_table is False
    assert parts.has_image is False
    assert parts.content_types == ["text"]


# ------------------------------------------------------------------- enricher


def _parts_with_table() -> ChunkParts:
    return ChunkParts(
        text="Revenue summary.",
        tables=[
            ChunkTable(
                html="<table></table>",
                image=ChunkImage(data=b"t", mime_type="image/png", page_number=1),
            )
        ],
        images=[ChunkImage(data=b"x", mime_type="image/png", page_number=1)],
    )


async def test_enricher_falls_back_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENRICHMENT_ENABLED", False)
    assert enricher.build_client() is None

    parts = _parts_with_table()
    result = await enricher.enrich_all(None, [parts])
    assert [item.description for item in result] == [enricher.fallback_text(parts)]
    assert "[Contains 1 table(s)]" in result[0].description
    assert "[Contains 1 image(s)]" in result[0].description
    assert result[0].markdown_tables == []


async def test_enricher_falls_back_when_the_model_raises() -> None:
    """A provider failure must degrade one chunk, never fail the document."""

    class Boom:
        async def ainvoke(self, _messages: object) -> object:
            raise RuntimeError("provider exploded")

    parts = _parts_with_table()
    result = await enricher.enrich_all(Boom(), [parts])  # type: ignore[arg-type]
    assert [item.description for item in result] == [enricher.fallback_text(parts)]


async def test_enricher_skips_the_model_for_text_only_chunks() -> None:
    """A text-only chunk is its own best embedding input, so no call is made."""

    class Tripwire:
        async def ainvoke(self, _messages: object) -> object:
            raise AssertionError("must not be called for a text-only chunk")

    parts = ChunkParts(text="plain prose")
    result = await enricher.enrich_all(Tripwire(), [parts])  # type: ignore[arg-type]
    assert [item.description for item in result] == ["plain prose"]


def _table_element(payload: str | None) -> _Element:
    meta = _Meta(
        page_number=1,
        text_as_html="<table><thead><tr><th>Region</th></tr></thead><tbody></tbody></table>",
    )
    if payload is not None:
        meta.image_base64 = payload
        meta.image_mime_type = "image/jpeg"
    return _Element("Table", "Region Revenue EMEA 4.2 APAC 7.8", meta)


def test_separator_keeps_a_table_crop_with_its_html() -> None:
    """The crop is the only faithful record of a table's rows: structure
    inference returns a header with an empty body, and the flattened text is
    column-major. Discarding the crop is what left the model guessing."""
    import base64

    jpeg = b"\xff\xd8\xff\xe0fake-jpeg"
    chunk = _Element(
        "CompositeElement",
        "Q4 revenue",
        _Meta(orig_elements=[_table_element(base64.b64encode(jpeg).decode())]),
    )

    parts = separator.separate(chunk)

    assert len(parts.tables) == 1
    assert parts.tables[0].image is not None
    assert parts.tables[0].image.data == jpeg
    assert parts.tables[0].image.mime_type == "image/jpeg"
    assert parts.tables_html == [
        "<table><thead><tr><th>Region</th></tr></thead><tbody></tbody></table>"
    ]


def test_separator_keeps_a_table_whose_crop_is_missing() -> None:
    """Extraction can fail for one crop. The table must still register, or a
    chunk would lose both its rows and the fact that it has a table."""
    chunk = _Element("CompositeElement", "Q4 revenue", _Meta(orig_elements=[_table_element(None)]))

    parts = separator.separate(chunk)

    assert len(parts.tables) == 1
    assert parts.tables[0].image is None
    assert parts.has_table is True


def test_a_table_crop_is_not_counted_as_an_image() -> None:
    """Table crops ride on ChunkTable, never in `images`. If they leaked into
    `images`, `has_image` and `content_types` would misreport the chunk -- and
    the search_tsv CASE keys off exactly those flags."""
    import base64

    chunk = _Element(
        "CompositeElement",
        "Q4 revenue",
        _Meta(orig_elements=[_table_element(base64.b64encode(b"jpeg").decode())]),
    )

    parts = separator.separate(chunk)

    assert parts.has_image is False
    assert parts.images == []
    assert parts.content_types == ["text", "table"]


async def test_parser_asks_unstructured_for_table_crops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without "Table" in extract_image_block_types no table crop exists at
    all, and every downstream fix becomes dead code."""
    seen: dict[str, Any] = {}

    def record(**kwargs: Any) -> list[Any]:
        seen.update(kwargs)
        return []

    monkeypatch.setattr(parser, "partition_pdf", record)

    await parser.parse_pdf("whatever.pdf")

    assert seen["extract_image_block_types"] == ["Image", "Table"]
    assert seen["extract_image_block_to_payload"] is True
    assert seen["infer_table_structure"] is True
    assert seen["languages"] == ["eng"]


async def test_the_enrichment_call_shows_the_model_every_crop() -> None:
    """The vision model cannot transcribe a table it was never shown. This is
    the call that used to send only scrambled text and an empty-body table."""
    captured: list[Any] = []

    class Recorder:
        def with_structured_output(self, _schema: object) -> Any:
            return self

        async def ainvoke(self, messages: list[Any]) -> Any:
            captured.append(messages)
            return enricher.Enrichment(description="d", markdown_tables=["| a |"])

    parts = _parts_with_table()
    await enricher.enrich_all(Recorder(), [parts])  # type: ignore[arg-type]

    content = captured[0][0].content
    images = [part for part in content if part.get("type") == "image_url"]
    # One for the figure, one for the table crop.
    assert len(images) == 2
    assert any("Table (HTML, parser's guess)" in part.get("text", "") for part in content)


async def test_a_table_is_transcribed_into_markdown() -> None:
    """The transcription, not the prose, is what lets the model read a cell."""

    class Model:
        def with_structured_output(self, _schema: object) -> Any:
            return self

        async def ainvoke(self, _messages: object) -> Any:
            return enricher.Enrichment(
                description="Revenue by region.",
                markdown_tables=["| Region | Rev |\n| --- | --- |\n| APAC | 7.8 |", "  "],
            )

    result = await enricher.enrich_all(Model(), [_parts_with_table()])  # type: ignore[arg-type]

    assert result[0].description == "Revenue by region."
    # The blank entry is dropped, so an empty table never reaches the prompt.
    assert result[0].markdown_tables == ["| Region | Rev |\n| --- | --- |\n| APAC | 7.8 |"]


async def test_a_refused_schema_still_yields_a_description() -> None:
    """Structured output is the part a provider is most likely to reject. The
    description matters more than the transcription, so it must survive."""

    class RefusesSchema:
        def with_structured_output(self, _schema: object) -> Any:
            raise RuntimeError("response_format unsupported")

        async def ainvoke(self, _messages: object) -> Any:
            class Response:
                text = "Plain prose description."

            return Response()

    result = await enricher.enrich_all(RefusesSchema(), [_parts_with_table()])  # type: ignore[arg-type]

    assert result[0].description == "Plain prose description."
    assert result[0].markdown_tables == []


def test_the_fallback_recovers_words_with_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without this the fallback embeds "[Contains 1 image(s)]" and nothing
    else searchable, so a figure-only chunk becomes unreachable."""
    monkeypatch.setattr(enricher, "ocr_image", lambda image: f"ocr:{image.data.decode()}")

    text = enricher.fallback_text(_parts_with_table())

    assert "ocr:x" in text
    assert "ocr:t" in text
    assert "[Contains 1 image(s)]" in text


def test_the_fallback_survives_ocr_being_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OCR is a fallback within a fallback. It must never fail a document."""

    def explode(*_args: object, **_kwargs: object) -> None:
        raise OSError("tesseract is not installed")

    monkeypatch.setattr(subprocess, "run", explode)

    text = enricher.fallback_text(_parts_with_table())

    assert "[Contains 1 table(s)]" in text
