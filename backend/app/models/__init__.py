"""Model registry.

Every model module must be imported here. Alembic autogenerate compares
``Base.metadata`` against the live database, so a model that is never imported
is absent from the metadata and autogenerate will cheerfully emit a migration
that DROPS its table.
"""

from app.ingestion.models import Document, DocumentChunk
from app.models.project import Project
from app.models.session import REVOKE_REASONS, UserSession
from app.models.user import User
from app.retrieval.models import ChatMessage, ChatSession

__all__ = [
    "REVOKE_REASONS",
    "ChatMessage",
    "ChatSession",
    "Document",
    "DocumentChunk",
    "Project",
    "User",
    "UserSession",
]
