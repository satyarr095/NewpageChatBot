"""Project request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.models.project import DESCRIPTION_MAX_LENGTH, NAME_MAX_LENGTH


def _clean_name(value: str) -> str:
    """Trim, then validate.

    The length and emptiness checks live here rather than in ``Field`` because
    ``Field`` constraints run *before* an ``AfterValidator``: with
    ``Field(min_length=1)`` a name of ``"   "`` would pass validation and only
    fail later at the database CHECK constraint, surfacing as a 500 instead of
    a 422 with a usable message.
    """
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("Enter a project name.")
    if len(trimmed) > NAME_MAX_LENGTH:
        raise ValueError(f"Project name must be {NAME_MAX_LENGTH} characters or fewer.")
    return trimmed


def _clean_description(value: str | None) -> str | None:
    """Same ordering reason as above; blank collapses to NULL.

    Without the collapse the column holds both ``''`` and ``NULL`` for "no
    description", so every reader has to handle two spellings of one state.
    """
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > DESCRIPTION_MAX_LENGTH:
        raise ValueError(f"Description must be {DESCRIPTION_MAX_LENGTH} characters or fewer.")
    return trimmed


class ProjectCreate(BaseModel):
    """What a client may send. Note there is no ``user_id`` field.

    Ownership is taken from the access token, never from the request body, so
    there is no representable request in which a client names a different
    owner. ``extra="forbid"`` means an attempt to smuggle one in is a loud 422
    rather than a silently ignored field.
    """

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, AfterValidator(_clean_name)]
    description: Annotated[str | None, AfterValidator(_clean_description)] = None


class ProjectRead(BaseModel):
    """The only project representation sent to a client.

    ``user_id`` is deliberately absent: the client already knows who it is, and
    echoing the owner back adds nothing while making it easier to start
    trusting a client-supplied owner somewhere down the line.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
