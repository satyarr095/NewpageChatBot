"""Data access for users. Queries only -- no business rules."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import settings
from app.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        """Look up by an already-normalized email.

        The caller must pass the output of ``normalize_email``; the unique index
        is on the stored normalized value and a CHECK constraint enforces it.
        """
        result = await self._session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def create(self, *, email: str, password_hash: str) -> User:
        user = User(email=email, password_hash=password_hash)
        self._session.add(user)
        await self._session.flush()
        return user

    async def register_failed_login(self, user: User) -> None:
        """Increment the failure counter and lock the account past the limit."""
        user.failed_login_count += 1
        if user.failed_login_count >= settings.MAX_FAILED_LOGINS:
            user.locked_until = utc_now() + timedelta(minutes=settings.LOCKOUT_MINUTES)
            user.failed_login_count = 0
        await self._session.flush()

    async def register_successful_login(self, user: User) -> None:
        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = utc_now()
        await self._session.flush()

    async def update_password_hash(self, user: User, password_hash: str) -> None:
        user.password_hash = password_hash
        await self._session.flush()

    async def set_active(self, user_id: uuid.UUID, *, is_active: bool) -> None:
        await self._session.execute(
            update(User).where(User.id == user_id).values(is_active=is_active)
        )
