"""weight chunk descriptions above raw text for table and image chunks

Revision ID: 7c3e1b4af9d2
Revises: d0aad26dda55
Create Date: 2026-12-10

For a chunk holding a table or a figure, ``content`` is the worst text in the
row: a table arrives flattened column-major, and a chart arrives as the OCR of
its axis labels ("10 8 ) M $ ( e u n 6 e v e R" is "Revenue ($M)" read
bottom-to-top). Weighting it 'A' meant the accurate description in
``embedding_text`` sat at 'B' (0.4) while any passage that merely mentioned the
same word scored 'A' (1.0) -- so a chart lost the lexical leg to incidental
mentions of its own subject.

This swaps the two weights for those rows only. ``content`` drops to 'B' rather
than 'C': a chunk can be mostly prose and merely contain a figure, and
demoting that prose below its current weight would cost more than the swap
gains.

PostgreSQL 14 has no ``ALTER COLUMN ... SET EXPRESSION`` (added in 17), so the
column is dropped and re-added. That rewrites the table and the GIN index
under ACCESS EXCLUSIVE -- instant at this size, not an online migration at
scale. It also recomputes every existing row, which is the point: the rows
already hold good descriptions, so this improves them with no re-ingestion.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "7c3e1b4af9d2"
down_revision = "d0aad26dda55"
branch_labels = None
depends_on = None

_INDEX = "ix_document_chunks_search_tsv"

_WEIGHTED = "CASE WHEN has_table OR has_image THEN setweight(to_tsvector('english', coalesce(embedding_text, '')), 'A') || setweight(to_tsvector('english', coalesce(content, '')), 'B') ELSE setweight(to_tsvector('english', coalesce(content, '')), 'A') || setweight(to_tsvector('english', coalesce(embedding_text, '')), 'B') END"

_FLAT = "setweight(to_tsvector('english', coalesce(content, '')), 'A') || setweight(to_tsvector('english', coalesce(embedding_text, '')), 'B')"


def _rebuild(expression: str) -> None:
    op.drop_index(_INDEX, table_name="document_chunks")
    op.drop_column("document_chunks", "search_tsv")
    op.add_column(
        "document_chunks",
        sa.Column(
            "search_tsv",
            postgresql.TSVECTOR(),
            sa.Computed(expression, persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        _INDEX,
        "document_chunks",
        ["search_tsv"],
        unique=False,
        postgresql_using="gin",
    )


def upgrade() -> None:
    _rebuild(_WEIGHTED)


def downgrade() -> None:
    _rebuild(_FLAT)
