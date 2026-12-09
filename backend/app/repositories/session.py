"""Data access for refresh-token sessions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import settings
from app.core.security import generate_refresh_token, hash_refresh_token
from app.models.session import UserSession


class SessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_token_for_update(self, raw_token: str) -> UserSession | None:
        """Fetch a session by raw token, locking the row.

        ``FOR UPDATE`` is what makes concurrent refreshes safe. Without it, two
        simultaneous requests both read ``revoked_at IS NULL``, both rotate,
        and the later one looks like a replay -- which would revoke the whole
        family and log out a legitimate user. The lock serializes them instead.
        """
        stmt = (
            select(UserSession)
            .where(UserSession.token_hash == hash_refresh_token(raw_token))
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        family_id: uuid.UUID | None = None,
        parent_id: uuid.UUID | None = None,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[str, UserSession]:
        """Create a session row and return the raw token alongside it.

        The raw token is returned to the caller and never stored; only its
        keyed digest is persisted.
        """
        raw_token = generate_refresh_token()
        row = UserSession(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=hash_refresh_token(raw_token),
            family_id=family_id or uuid.uuid4(),
            parent_id=parent_id,
            expires_at=utc_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=(user_agent or None),
            ip_address=ip_address,
        )
        self._session.add(row)
        await self._session.flush()
        return raw_token, row

    async def revoke(
        self, session_id: uuid.UUID, *, reason: str, at: datetime | None = None
    ) -> None:
        await self._session.execute(
            update(UserSession)
            .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=at or utc_now(), revoked_reason=reason)
        )

    async def revoke_family(self, family_id: uuid.UUID, *, reason: str) -> int:
        """Revoke every live session in a rotation chain. Returns the count."""
        result = cast(
            "CursorResult[Any]",
            await self._session.execute(
                update(UserSession)
                .where(
                    UserSession.family_id == family_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now(), revoked_reason=reason)
            ),
        )
        return result.rowcount or 0

    async def revoke_all_for_user(self, user_id: uuid.UUID, *, reason: str) -> int:
        result = cast(
            "CursorResult[Any]",
            await self._session.execute(
                update(UserSession)
                .where(
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now(), revoked_reason=reason)
            ),
        )
        return result.rowcount or 0

    async def count_live_in_family(self, family_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(UserSession).where(
                UserSession.family_id == family_id, UserSession.revoked_at.is_(None)
            )
        )
        return len(result.scalars().all())
