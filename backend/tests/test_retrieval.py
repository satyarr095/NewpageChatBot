"""Retrieval core: model parameters, fusion, lexical recall, isolation,
history, condensing, reranking, context building and citation parsing.

No network anywhere. The embedding and LLM calls are replaced; the hybrid
query runs against the real test database, because its correctness is the
SQL's and a mock would prove nothing about it.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from app.core.config import settings
from app.ingestion.models import Document, DocumentChunk
from app.models.project import Project
from app.models.user import User
from app.retrieval import condenser, context, history, reranker
from app.retrieval.llm import build_chat_model, is_reasoning_model
from app.retrieval.models import ChatMessage
from app.retrieval.repository import RetrievalRepository
from app.retrieval.schemas import Candidate, RerankItem, RerankResult
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

DIM = settings.EMBEDDING_DIM


def _vec(seed: float) -> list[float]:
    """A unit-ish vector that differs per seed, so distances are meaningful."""
    v = [0.0] * DIM
    v[0] = 1.0
    v[1] = seed
    return v


def _candidate(**kw: Any) -> Candidate:
    base: dict[str, Any] = {
        "chunk_id": uuid.uuid4(),
        "document_id": uuid.uuid4(),
        "filename": "report.pdf",
        "page_numbers": [1],
        "content": "body text",
        "embedding_text": "enriched description",
        "tables_html": [],
        "tables_markdown": [],
        "has_table": False,
        "has_image": False,
        "rrf": 0.1,
        "vec_rank": 1,
        "lex_rank": None,
    }
    base.update(kw)
    return Candidate(**base)


# ------------------------------------------------------------ llm parameters


def test_reasoning_model_gets_effort_and_no_temperature() -> None:
    model = build_chat_model("chat", streaming=False)
    assert is_reasoning_model(settings.OPENAI_CHAT_MODEL)
    assert model.reasoning_effort == settings.OPENAI_CHAT_REASONING_EFFORT
    # Sending temperature to a reasoning model is a 400, not an ignored field.
    assert model.temperature is None


def test_non_reasoning_model_gets_temperature_and_no_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "OPENAI_CHAT_MODEL", "gpt-4.1-mini")
    monkeypatch.setattr(settings, "OPENAI_UTILITY_MODEL", "gpt-4.1-mini")
    assert not is_reasoning_model("gpt-4.1-mini")

    chat = build_chat_model("chat", streaming=False)
    assert chat.temperature == settings.CHAT_TEMPERATURE
    assert chat.reasoning_effort is None

    # Utility work wants determinism, not the chat model's variation.
    utility = build_chat_model("utility", streaming=False)
    assert utility.temperature == 0.0


# ------------------------------------------------------------------ RRF math


def _rrf(vec_rank: int | None, lex_rank: int | None) -> float:
    k = settings.RETRIEVAL_RRF_K
    return (1.0 / (k + vec_rank) if vec_rank else 0.0) + (1.0 / (k + lex_rank) if lex_rank else 0.0)


def test_a_chunk_found_by_both_legs_outranks_one_found_by_either() -> None:
    both = _rrf(5, 5)
    vec_only = _rrf(1, None)
    lex_only = _rrf(None, 1)
    assert both > vec_only
    assert both > lex_only
    # Agreement between two weak signals beats one strong signal: that is the
    # whole point of reciprocal rank fusion.


# ---------------------------------------------------- hybrid SQL, real DB


async def _project(session: AsyncSession, name: str) -> uuid.UUID:
    """A real owner and project: document_chunks.project_id is a live FK."""
    user = User(email=f"{uuid.uuid4().hex[:10]}@example.com", password_hash="x" * 40)
    session.add(user)
    await session.flush()
    project = Project(user_id=user.id, name=name)
    session.add(project)
    await session.flush()
    return project.id


async def _seed(
    session: AsyncSession, project_id: uuid.UUID, rows: list[tuple[str, float]]
) -> None:
    document = Document(
        project_id=project_id,
        filename="seed.pdf",
        storage_path=f"{project_id}/seed.pdf",
        size_bytes=10,
        status="done",
    )
    session.add(document)
    await session.flush()
    for i, (body, seed) in enumerate(rows):
        session.add(
            DocumentChunk(
                document_id=document.id,
                project_id=project_id,
                chunk_index=i,
                content=body,
                embedding_text=body,
                content_types=["text"],
                page_numbers=[i + 1],
                meta={},
                embedding=_vec(seed),
            )
        )
    await session.commit()


async def test_lexical_leg_matches_on_some_terms_not_all(db_session: AsyncSession) -> None:
    """A natural question shares only a few words with the chunk that answers
    it. AND semantics would return nothing here."""
    pid = await _project(db_session, "Lexical")
    await _seed(db_session, pid, [("Quarterly revenue for the EMEA region.", 0.1)])

    repo = RetrievalRepository(db_session)
    found = await repo.hybrid_search(
        project_id=pid,
        query_text="what was the total revenue reported for EMEA last year",
        query_vector=_vec(0.9),
    )
    assert len(found) == 1
    assert found[0].lex_rank == 1


async def test_stopword_only_question_falls_back_to_vector_only(
    db_session: AsyncSession,
) -> None:
    """An empty tsquery must contribute nothing rather than break the search.

    Postgres 14 returns an empty query rather than erroring here, so what this
    pins is the fusion behaviour: the lexical leg drops out and the vector leg
    alone decides the result.
    """
    pid = await _project(db_session, "Stopwords")
    await _seed(db_session, pid, [("Quarterly revenue for EMEA.", 0.1)])

    repo = RetrievalRepository(db_session)
    found = await repo.hybrid_search(
        project_id=pid, query_text="the and of a", query_vector=_vec(0.1)
    )
    assert len(found) == 1
    assert found[0].lex_rank is None
    assert found[0].vec_rank == 1


async def test_a_chunk_in_another_project_is_never_returned(
    db_session: AsyncSession,
) -> None:
    """The tenant boundary of the whole retrieval path."""
    project_a = await _project(db_session, "Alice project")
    project_b = await _project(db_session, "Bob project")
    await _seed(db_session, project_a, [("Alice revenue secret.", 0.1)])
    await _seed(db_session, project_b, [("Bob revenue secret.", 0.1)])

    repo = RetrievalRepository(db_session)
    found = await repo.hybrid_search(
        project_id=project_a, query_text="revenue secret", query_vector=_vec(0.1)
    )
    assert len(found) == 1
    assert "Alice" in found[0].content
    assert all("Bob" not in c.content for c in found)


async def test_search_tsv_is_maintained_by_the_database(db_session: AsyncSession) -> None:
    """The column is generated, so it cannot drift from the row."""
    pid = await _project(db_session, "Tsv")
    await _seed(db_session, pid, [("Gross margin improved sharply.", 0.1)])
    tsv = await db_session.scalar(
        text("SELECT search_tsv::text FROM document_chunks WHERE project_id = :p"), {"p": pid}
    )
    assert "margin" in (tsv or "")
    # embedding_text is weighted B so generated descriptions are searchable.
    assert ":1A" in (tsv or "")


# -------------------------------------------------------------------- history


def _msg(role: str, content: str, status: str = "complete") -> ChatMessage:
    return ChatMessage(
        session_id=uuid.uuid4(), role=role, content=content, sources=[], status=status
    )


def test_history_keeps_the_turn_window_and_strips_citations() -> None:
    messages = [_msg("user", f"q{i}") for i in range(10)]
    messages.append(_msg("assistant", "Revenue rose [1] and margin fell [2]."))
    built = history.build_history(messages)

    assert len(built) <= settings.CHAT_HISTORY_TURNS
    assert built[-1][1] == "Revenue rose  and margin fell ."
    assert "[1]" not in built[-1][1]


def test_history_excludes_messages_that_are_not_complete() -> None:
    messages = [_msg("user", "kept"), _msg("assistant", "dropped", status="partial")]
    assert history.build_history(messages) == [("user", "kept")]


def test_history_drops_oldest_first_under_the_char_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CHAT_HISTORY_MAX_CHARS", 20)
    messages = [_msg("user", "A" * 15), _msg("user", "B" * 15)]
    built = history.build_history(messages)
    # The newest turn is what a follow-up refers to, so it is kept.
    assert built == [("user", "B" * 15)]


# ------------------------------------------------------------------ condenser


async def test_condenser_makes_no_call_without_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The common case must cost nothing: with no history to resolve, the
    question already stands alone."""

    def tripwire(*_a: object, **_k: object) -> object:
        raise AssertionError("must not call the model with empty history")

    monkeypatch.setattr(condenser, "build_chat_model", tripwire)
    assert await condenser.condense("what is revenue?", []) == "what is revenue?"


async def test_condenser_falls_back_to_the_raw_question_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Boom:
        async def ainvoke(self, _m: object) -> object:
            raise RuntimeError("provider down")

    monkeypatch.setattr(condenser, "build_chat_model", lambda *a, **k: Boom())
    out = await condenser.condense("what about that?", [("user", "tell me about EMEA")])
    assert out == "what about that?"


# ------------------------------------------------------------------- reranker


async def test_reranker_applies_threshold_and_top_n(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RERANK_TOP_N", 2)
    monkeypatch.setattr(settings, "RERANK_MIN_SCORE", 4)
    candidates = [_candidate(content=f"c{i}") for i in range(4)]

    class Model:
        def with_structured_output(self, _schema: object) -> Model:
            return self

        async def ainvoke(self, _m: object) -> RerankResult:
            return RerankResult(
                items=[
                    RerankItem(index=0, score=9),
                    RerankItem(index=1, score=3),  # below the threshold
                    RerankItem(index=2, score=7),
                    RerankItem(index=3, score=5),
                ]
            )

    monkeypatch.setattr(reranker, "build_chat_model", lambda *a, **k: Model())
    kept = await reranker.rerank("q", candidates)
    assert [c.content for c in kept] == ["c0", "c2"]
    assert kept[0].score == 9.0


async def test_reranker_ignores_out_of_range_indexes(monkeypatch: pytest.MonkeyPatch) -> None:
    candidates = [_candidate(content="only")]

    class Model:
        def with_structured_output(self, _schema: object) -> Model:
            return self

        async def ainvoke(self, _m: object) -> RerankResult:
            return RerankResult(items=[RerankItem(index=7, score=10), RerankItem(index=0, score=8)])

    monkeypatch.setattr(reranker, "build_chat_model", lambda *a, **k: Model())
    kept = await reranker.rerank("q", candidates)
    assert [c.content for c in kept] == ["only"]


async def test_reranker_falls_back_to_rrf_order_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A reranker must never be able to fail a request."""
    candidates = [_candidate(content="low", rrf=0.1), _candidate(content="high", rrf=0.9)]

    class Boom:
        def with_structured_output(self, _schema: object) -> Boom:
            return self

        async def ainvoke(self, _m: object) -> object:
            raise RuntimeError("provider down")

    monkeypatch.setattr(reranker, "build_chat_model", lambda *a, **k: Boom())
    kept = await reranker.rerank("q", candidates)
    assert [c.content for c in kept] == ["high", "low"]


async def test_reranker_none_mode_makes_no_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RERANKER", "none")

    def tripwire(*_a: object, **_k: object) -> object:
        raise AssertionError("must not build a model in 'none' mode")

    monkeypatch.setattr(reranker, "build_chat_model", tripwire)
    kept = await reranker.rerank("q", [_candidate(rrf=0.2), _candidate(rrf=0.8)])
    assert [c.rrf for c in kept] == [0.8, 0.2]


def test_reranker_judges_the_enriched_text_for_table_and_image_chunks() -> None:
    table = _candidate(has_table=True, content="Figure 1", embedding_text="Revenue by region")
    plain = _candidate(content="plain body", embedding_text="ignored")
    assert table.rerank_text == "Revenue by region"
    assert plain.rerank_text == "plain body"


# -------------------------------------------------------------------- context


def test_html_table_becomes_a_markdown_table() -> None:
    html = (
        "<table><thead><tr><th>Region</th><th>Revenue</th></tr></thead>"
        "<tbody><tr><td>EMEA</td><td>9.1</td></tr></tbody></table>"
    )
    md = context.html_table_to_markdown(html)
    assert md.splitlines() == [
        "| Region | Revenue |",
        "| --- | --- |",
        "| EMEA | 9.1 |",
    ]


def test_table_cell_pipes_are_escaped() -> None:
    """An unescaped pipe would invent a column boundary."""
    md = context.html_table_to_markdown("<table><tr><td>a|b</td><td>c</td></tr></table>")
    assert "a\\|b" in md


def test_context_numbers_sources_and_formats_pages() -> None:
    built = context.build_context(
        [
            _candidate(content="first", page_numbers=[2]),
            _candidate(content="second", page_numbers=[3, 4]),
        ]
    )
    assert "[1] report.pdf · p.2" in built.prompt_block
    assert "[2] report.pdf · p.3-4" in built.prompt_block
    assert [s.n for s in built.sources] == [1, 2]


def test_context_truncates_each_source_and_the_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CONTEXT_MAX_CHARS_PER_SOURCE", 20)
    monkeypatch.setattr(settings, "CONTEXT_MAX_CHARS_TOTAL", 120)
    built = context.build_context([_candidate(content="x" * 500) for _ in range(10)])

    assert "x" * 21 not in built.prompt_block
    assert len(built.prompt_block) <= 200
    # Numbering stays contiguous after the cut.
    assert [s.n for s in built.sources] == list(range(1, len(built.sources) + 1))


def test_context_snippet_is_capped() -> None:
    built = context.build_context([_candidate(content="y" * 1000)])
    assert len(built.sources[0].snippet) == 300


# ------------------------------------------------------------ cited numbers


def test_cited_parsing_collects_every_marker() -> None:
    assert context.cited_numbers("A [1][3] and later [2].", max_n=6) == {1, 2, 3}


def test_cited_parsing_ignores_numbers_outside_the_source_range() -> None:
    """A model will happily emit [9] against six sources."""
    assert context.cited_numbers("see [9] and [2]", max_n=6) == {2}
    assert context.cited_numbers("see [0]", max_n=6) == set()


_MARKDOWN_TABLE = (
    "| Region | Revenue ($M) | YoY | Top Segment |\n"
    "| --- | --- | --- | --- |\n"
    "| EMEA | 4.2 | 18% | Enterprise |\n"
    "| APAC | 7.8 | 31% | Cloud |\n"
    "| LATAM | 1.9 | 6% | SMB |\n"
    "| NA | 10.8 | 22% | Enterprise |"
)
_HUSK = "<table><thead><tr><th>Revenue ($M)</th></tr></thead><tbody></tbody></table>"


def test_a_figure_description_reaches_the_prompt() -> None:
    """The bug this whole change exists for. The description was embedded,
    indexed and reranked on, then dropped when the prompt was assembled -- so
    the model saw a caption and the OCR of the chart's axis labels, and could
    not answer about the figure at all."""
    built = context.build_context(
        [
            _candidate(
                content="Figure 1: Revenue by Region\n10 8 ) M $ ( e u n 6 e v e R 4 2 0",
                embedding_text="A bar chart: EMEA 4.2M, APAC 7.8M, LATAM 1.9M, NA 10.8M.",
                has_image=True,
            )
        ]
    )

    assert "APAC 7.8M" in built.prompt_block
    # Labelled, so the model does not quote generated text as the document's.
    assert "generated from the page image" in built.prompt_block


def test_a_transcribed_table_is_preferred_over_the_parsed_husk() -> None:
    """Structure inference returns a header with an empty body, so the parsed
    table has no data rows. The transcription is the only one with cells."""
    built = context.build_context(
        [
            _candidate(
                content="Table 2 shows revenue.",
                tables_markdown=[_MARKDOWN_TABLE],
                tables_html=[_HUSK],
                has_table=True,
            )
        ]
    )

    assert "| APAC | 7.8 | 31% | Cloud |" in built.prompt_block
    assert "transcribed from the document" in built.prompt_block


def test_a_table_falls_back_to_the_parsed_html() -> None:
    """Documents ingested before this change have no transcription. They must
    still render whatever structure the parser managed to infer."""
    built = context.build_context(
        [
            _candidate(
                content="Older document.",
                tables_html=["<table><tr><td>EMEA</td><td>4.2</td></tr></table>"],
                has_table=True,
            )
        ]
    )

    assert "EMEA" in built.prompt_block
    assert "as parsed" in built.prompt_block


def test_a_long_body_does_not_starve_the_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """Evidence used to get only what content left over, so a long passage
    silently dropped the very table the question was about."""
    monkeypatch.setattr(settings, "CONTEXT_MAX_CHARS_PER_SOURCE", 400)

    built = context.build_context(
        [
            _candidate(
                content="x" * 5000,
                tables_markdown=[_MARKDOWN_TABLE],
                has_table=True,
            )
        ]
    )

    assert "| APAC | 7.8 | 31% | Cloud |" in built.prompt_block


def test_a_truncated_table_keeps_whole_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """A table cut mid-row reads as a real but wrong value."""
    monkeypatch.setattr(settings, "CONTEXT_MAX_CHARS_PER_SOURCE", 150)

    built = context.build_context(
        [_candidate(content="", tables_markdown=[_MARKDOWN_TABLE], has_table=True)]
    )

    rows = [line for line in built.prompt_block.split("\n") if line.startswith("|")]
    assert rows, "the table was dropped entirely"
    for row in rows:
        assert row.endswith("|"), f"row cut mid-cell: {row!r}"


def test_a_second_table_is_not_dropped_by_over_charged_budget() -> None:
    """The budget used to subtract the untruncated length of each table, so a
    first table could charge more than it contributed and evict the second."""
    built = context.build_context(
        [
            _candidate(
                content="short",
                tables_markdown=[_MARKDOWN_TABLE, _MARKDOWN_TABLE.replace("EMEA", "ZZZZ")],
                has_table=True,
            )
        ]
    )

    assert "ZZZZ" in built.prompt_block


def test_a_text_only_source_does_not_repeat_its_description() -> None:
    """embedding_text for a text chunk is prose about the same text. Emitting
    it would spend the budget saying everything twice."""
    built = context.build_context(
        [_candidate(content="Plain prose.", embedding_text="A description of plain prose.")]
    )

    assert "A description of plain prose." not in built.prompt_block


def test_an_enrichment_fallback_is_not_shown_as_a_description() -> None:
    """When enrichment falls back, embedding_text is the chunk's own content
    plus a marker. Showing it would print the same text twice."""
    content = "Figure 1: Revenue by Region"
    built = context.build_context(
        [
            _candidate(
                content=content,
                embedding_text=f"{content}\n[Contains 1 image(s)]",
                has_image=True,
            )
        ]
    )

    assert "generated from the page image" not in built.prompt_block


def test_the_snippet_prefers_the_description_for_a_figure() -> None:
    """The source card used to show the OCR of a chart's axis labels."""
    built = context.build_context(
        [
            _candidate(
                content="10 8 ) M $ ( e u n 6 e v e R",
                embedding_text="A bar chart of revenue by region.",
                has_image=True,
            )
        ]
    )

    assert built.sources[0].snippet == "A bar chart of revenue by region."


async def _seed_weighted(session: AsyncSession, project_id: uuid.UUID, *, has_image: bool) -> None:
    document = Document(
        project_id=project_id,
        filename="weights.pdf",
        storage_path=f"{project_id}/weights.pdf",
        size_bytes=10,
        status="done",
    )
    session.add(document)
    await session.flush()
    session.add(
        DocumentChunk(
            document_id=document.id,
            project_id=project_id,
            chunk_index=0,
            content="sprocket",
            embedding_text="flywheel",
            content_types=["text"],
            has_image=has_image,
            page_numbers=[1],
            meta={},
            embedding=_vec(0.1),
        )
    )
    await session.commit()


async def test_a_figure_chunks_description_outweighs_its_raw_text(
    db_session: AsyncSession,
) -> None:
    """For a figure chunk, content is the OCR of axis labels while
    embedding_text is the accurate description. Weighting content 'A' left the
    description at 'B', so a chart lost the lexical leg to any passage that
    merely mentioned its subject."""
    pid = await _project(db_session, "FigureWeights")
    await _seed_weighted(db_session, pid, has_image=True)

    tsv = await db_session.scalar(
        text("SELECT search_tsv::text FROM document_chunks WHERE project_id = :pid").bindparams(
            pid=pid
        )
    )

    assert "'flywheel':1A" in tsv
    assert "'sprocket':2B" in tsv


async def test_a_text_chunk_keeps_its_content_at_the_top_weight(
    db_session: AsyncSession,
) -> None:
    """The swap applies only to table and image chunks. Inverting the CASE
    would quietly demote every ordinary chunk's own text."""
    pid = await _project(db_session, "TextWeights")
    await _seed_weighted(db_session, pid, has_image=False)

    tsv = await db_session.scalar(
        text("SELECT search_tsv::text FROM document_chunks WHERE project_id = :pid").bindparams(
            pid=pid
        )
    )

    assert "'sprocket':1A" in tsv
    assert "'flywheel':2B" in tsv


def test_a_table_description_is_not_labelled_as_a_figure() -> None:
    """A table chunk has no figure in it. Mislabelling the section would tell
    the model to read a picture that is not there."""
    built = context.build_context(
        [
            _candidate(
                content="Region Revenue EMEA 4.2",
                embedding_text="A table of revenue by region.",
                tables_markdown=[_MARKDOWN_TABLE],
                has_table=True,
            )
        ]
    )

    assert "Table description (generated from the page image" in built.prompt_block
    assert "Figure description" not in built.prompt_block


async def test_the_drawer_payload_carries_the_transcribed_table(
    db_session: AsyncSession,
) -> None:
    """The drawer renders tables_markdown in preference to tables_html. If the
    service stopped reading it from meta, the drawer would silently fall back
    to the parser's husk -- a header with no rows, which is the empty table
    users were seeing."""
    from app.retrieval.service import ChatService

    pid = await _project(db_session, "DrawerPayload")
    document = Document(
        project_id=pid,
        filename="drawer.pdf",
        storage_path=f"{pid}/drawer.pdf",
        size_bytes=10,
        status="done",
    )
    db_session.add(document)
    await db_session.flush()
    chunk = DocumentChunk(
        document_id=document.id,
        project_id=pid,
        chunk_index=0,
        content="Table 2 shows revenue.",
        embedding_text="A table of revenue by region.",
        content_types=["text", "table"],
        has_table=True,
        page_numbers=[2],
        meta={
            "tables_html": [
                "<table><thead><tr><th>Revenue</th></tr></thead><tbody></tbody></table>"
            ],
            "tables_markdown": ["| Region | Revenue |\n| --- | --- |\n| APAC | 7.8 |"],
        },
        embedding=_vec(0.3),
    )
    db_session.add(chunk)
    await db_session.commit()

    payload = await ChatService(db_session).get_chunk(project_id=pid, chunk_id=chunk.id)

    assert payload.tables_markdown == ["| Region | Revenue |\n| --- | --- |\n| APAC | 7.8 |"]
    # The husk is still carried, as the fallback for older rows.
    assert payload.tables_html and "<tbody></tbody>" in payload.tables_html[0]


async def test_the_drawer_payload_tolerates_a_chunk_without_transcription(
    db_session: AsyncSession,
) -> None:
    """Rows ingested before transcription existed have no such key in meta."""
    from app.retrieval.service import ChatService

    pid = await _project(db_session, "DrawerLegacy")
    document = Document(
        project_id=pid,
        filename="legacy.pdf",
        storage_path=f"{pid}/legacy.pdf",
        size_bytes=10,
        status="done",
    )
    db_session.add(document)
    await db_session.flush()
    chunk = DocumentChunk(
        document_id=document.id,
        project_id=pid,
        chunk_index=0,
        content="Older chunk.",
        embedding_text="Older chunk.",
        content_types=["text"],
        page_numbers=[1],
        meta={"tables_html": []},
        embedding=_vec(0.4),
    )
    db_session.add(chunk)
    await db_session.commit()

    payload = await ChatService(db_session).get_chunk(project_id=pid, chunk_id=chunk.id)

    assert payload.tables_markdown == []
