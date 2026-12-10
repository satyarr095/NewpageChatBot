"""Authentication use cases.

This module owns every business rule. It raises domain errors from
``app.core.errors`` and never ``HTTPException``, so it can be unit-tested
without an HTTP client and reused unchanged when the RAG layer lands.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.clock import utc_now
from app.core.errors import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidRefreshToken,
    InvalidToken,
)
from app.models.user import User
from app.repositories.session import SessionRepository
from app.repositories.user import UserRepository

log = structlog.get_logger(__name__)

#: Grace period during which replaying a just-rotated token is treated as a
#: benign race rather than theft. Without it, a double-submitted refresh (two
#: browser tabs, a user mashing reload, React StrictMode's double-invoked
#: mount effect in dev) presents an already-rotated token and strict reuse
#: detection revokes the entire session -- a logout bug that is maddening to
#: reproduce. The cost is that an attacker replaying within this window is not
#: detected; 10 seconds is a deliberate trade. Set to 0 for strict behavior.
REFRESH_REUSE_GRACE = timedelta(seconds=10)


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self.users = UserRepository(session)
        self.sessions = SessionRepository(session)

    # ------------------------------------------------------------------ signup
    async def signup(self, *, email: str, password: str) -> User:
        """Create a new account.

        Note this leaks account existence via the 409 response. The
        alternatives are worse for phase 1: returning 201 unconditionally needs
        an email channel we do not have, and letting the user discover the
        clash at login is actively confusing. Mitigated by a hard rate limit on
        this endpoint; revisit when email verification lands.
        """
        password_hash = await security.hash_password(password)
        try:
            user = await self.users.create(email=email, password_hash=password_hash)
            await self._session.commit()
        except IntegrityError:
            # Relies on the unique index rather than a check-then-insert, which
            # would race two concurrent signups for the same address.
            await self._session.rollback()
            raise EmailAlreadyRegistered from None

        log.info("user_signed_up", user_id=str(user.id))
        return user

    # ------------------------------------------------------------------- login
    async def login(
        self,
        *,
        email: str,
        password: str,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[str, str, User]:
        """Authenticate and open a session.

        Returns ``(access_token, raw_refresh_token, user)``.

        Every failure path raises the same :class:`InvalidCredentials`, and the
        paths where no stored hash exists still burn an equivalent Argon2
        verification, so neither the error body nor the response time reveals
        whether an account exists, is disabled, or is locked.
        """
        user = await self.users.get_by_email(email)

        if user is None:
            await security.verify_dummy(password)
            raise InvalidCredentials

        if user.locked_until is not None and user.locked_until > utc_now():
            await security.verify_dummy(password)
            log.warning("login_attempt_while_locked", user_id=str(user.id))
            raise InvalidCredentials

        if not await security.verify_password(user.password_hash, password):
            await self.users.register_failed_login(user)
            await self._session.commit()
            raise InvalidCredentials

        if not user.is_active:
            raise InvalidCredentials

        # Correct password: this is the only moment the plaintext exists, so it
        # is the only chance to transparently upgrade a hash whose cost
        # parameters are now below configuration.
        if security.needs_rehash(user.password_hash):
            await self.users.update_password_hash(user, await security.hash_password(password))

        await self.users.register_successful_login(user)
        raw_refresh, _row = await self.sessions.create(
            user_id=user.id, user_agent=user_agent, ip_address=ip_address
        )
        await self._session.commit()

        log.info("user_logged_in", user_id=str(user.id))
        return security.create_access_token(user.id), raw_refresh, user

    # ----------------------------------------------------------------- refresh
    async def refresh(
        self,
        *,
        raw_token: str,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[str, str, User]:
        """Rotate a refresh token, with reuse detection."""
        row = await self.sessions.get_by_token_for_update(raw_token)
        if row is None:
            raise InvalidRefreshToken

        now = utc_now()

        if row.revoked_at is not None:
            benign = row.revoked_reason == "rotated" and now - row.revoked_at <= REFRESH_REUSE_GRACE
            if not benign:
                # A replayed token proves the chain is compromised: either an
                # attacker used a stolen token and the real client followed, or
                # the reverse. Either way the whole family must die.
                revoked = await self.sessions.revoke_family(row.family_id, reason="reuse_detected")
                await self._session.commit()
                log.warning(
                    "refresh_reuse_detected",
                    user_id=str(row.user_id),
                    family_id=str(row.family_id),
                    sessions_revoked=revoked,
                )
                raise InvalidRefreshToken
            log.info("refresh_replay_within_grace", family_id=str(row.family_id))

        if row.expires_at <= now:
            raise InvalidRefreshToken

        user = await self.users.get_by_id(row.user_id)
        if user is None or not user.is_active:
            await self.sessions.revoke_family(row.family_id, reason="user_disabled")
            await self._session.commit()
            raise InvalidRefreshToken

        if row.revoked_at is None:
            await self.sessions.revoke(row.id, reason="rotated", at=now)

        raw_refresh, _new = await self.sessions.create(
            user_id=user.id,
            family_id=row.family_id,
            parent_id=row.id,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        await self._session.commit()
        return security.create_access_token(user.id), raw_refresh, user

    # ------------------------------------------------------------------ logout
    async def logout(self, *, raw_token: str | None) -> None:
        """Revoke the presented session's family. Idempotent by design.

        Returns successfully even with no token or an unknown one, so logout
        never reports whether a session existed.
        """
        if not raw_token:
            return
        row = await self.sessions.get_by_token_for_update(raw_token)
        if row is None:
            return
        await self.sessions.revoke_family(row.family_id, reason="logout")
        await self._session.commit()
        log.info("user_logged_out", user_id=str(row.user_id))

    async def logout_all(self, *, user_id: uuid.UUID) -> int:
        count = await self.sessions.revoke_all_for_user(user_id, reason="logout_all")
        await self._session.commit()
        return count

    # --------------------------------------------------------------- current user
    async def user_from_access_token(self, token: str) -> User:
        payload = security.decode_token(token, expected_type="access")
        try:
            user_id = uuid.UUID(str(payload["sub"]))
        except (ValueError, KeyError) as exc:
            raise InvalidToken from exc

        user = await self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise InvalidToken
        return user
