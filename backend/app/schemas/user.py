"""User response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class UserRead(BaseModel):
    """The only user representation ever sent to a client.

    There is deliberately no ``password_hash`` field and ``extra`` is not
    permitted, so Pydantic cannot serialize the hash even when this model is
    built straight from an ORM object. Combined with ``response_model=UserRead``
    on every route, leaking the hash is structurally impossible rather than
    something a reviewer has to remember to check.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    is_active: bool
    created_at: datetime
