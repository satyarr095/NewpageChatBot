"""Password hashing and JWT handling.

Two independent concerns live here, both correctness-critical:

**Passwords** are *hashed*, never encrypted. Encryption is reversible, so a
leaked key would expose every password at once. The construction is

    Argon2id( base64( HMAC-SHA256(pepper, NFKC(password)) ) )

- **Salt** is per-password, 16 random bytes, generated and stored inside the
  Argon2 hash string by argon2-cffi. Nothing here hand-rolls a salt.
- **Pepper** is one application-wide secret from config, never in the database.
  It goes *inside* the irreversible step, so an attacker holding a dump of the
  ``users`` table but not the pepper cannot mount an offline attack at all.

**Tokens** are JWTs carrying a ``typ`` claim that distinguishes access from
refresh. See :func:`decode_token` for why that claim is load-bearing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import unicodedata
import uuid
from datetime import timedelta
from typing import Any, Final, Literal

import anyio
import jwt
import structlog
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.clock import utc_now
from app.core.config import settings
from app.core.errors import InvalidToken

log = structlog.get_logger(__name__)

TokenType = Literal["access", "refresh"]

#: Hard ceiling on the raw password bytes accepted before hashing. HMAC-SHA256
#: flattens any input to 32 bytes, so without this a multi-megabyte "password"
#: would be hashed happily -- a cheap denial-of-service. This is separate from
#: the UX policy limit in the schema layer, and no code path may skip it.
MAX_PASSWORD_BYTES: Final = 1024

#: Argon2id parameters. argon2-cffi's defaults (t=3, m=64MiB, p=4) already sit
#: well above the OWASP floors (m=19MiB/t=2/p=1 and m=46MiB/t=1/p=1). We keep
#: the memory and time cost and reduce parallelism to 2: `p` is lanes *per
#: hash*, so p=4 makes every login want 4 threads and tail latency collapses
#: under concurrent logins.
_ARGON2_TIME_COST: Final = 3
_ARGON2_MEMORY_COST: Final = 65536  # KiB == 64 MiB
_ARGON2_PARALLELISM: Final = 2

_hasher = PasswordHasher(
    time_cost=_ARGON2_TIME_COST,
    memory_cost=_ARGON2_MEMORY_COST,
    parallelism=_ARGON2_PARALLELISM,
    hash_len=32,
    salt_len=16,
    type=Type.ID,  # Argon2id explicitly; never rely on the library default
)

#: Bound on concurrent hashes. Argon2 holds `memory_cost` resident per hash, so
#: unbounded concurrency turns a login burst into an OOM kill rather than a
#: graceful 429. 8 x 64 MiB == 512 MiB peak, which must fit the container limit.
_hash_semaphore = anyio.Semaphore(8)


class PasswordTooLong(ValueError):
    """Raised when a password exceeds :data:`MAX_PASSWORD_BYTES`."""


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------
def _prehash(password: str) -> bytes:
    """Apply NFKC normalization, then HMAC the password with the pepper.

    Three deliberate details:

    - **NFKC** so a character typed as U+00E9 and as U+0065 U+0301 are the same
      password. Applied in exactly one place so signup and login cannot drift.
    - **The pepper is the HMAC key and the password is the message.** Reversing
      them is subtly weaker and a common mistake.
    - **The digest is base64-encoded** before reaching Argon2. A raw 32-byte
      digest can contain NUL bytes; Argon2 handles them, but base64 removes any
      chance that an intermediate layer truncates at one. 44 printable chars.
    """
    normalized = unicodedata.normalize("NFKC", password)
    raw = normalized.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise PasswordTooLong(f"password exceeds {MAX_PASSWORD_BYTES} bytes")
    digest = hmac.new(
        settings.PASSWORD_PEPPER.get_secret_value().encode("utf-8"),
        raw,
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest)


def _hash_sync(password: str) -> str:
    return _hasher.hash(_prehash(password))


def _verify_sync(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, _prehash(password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


async def hash_password(password: str) -> str:
    """Hash a password, off the event loop.

    Measured at ~20 ms on this hardware. 20 ms of pure CPU inside an
    ``async def`` blocks *every* concurrent request -- including health checks,
    which makes a load balancer declare the service dead under a login burst.
    """
    async with _hash_semaphore:
        return await anyio.to_thread.run_sync(_hash_sync, password)


async def verify_password(stored_hash: str, password: str) -> bool:
    """Verify a password against a stored Argon2 hash, off the event loop."""
    async with _hash_semaphore:
        return await anyio.to_thread.run_sync(_verify_sync, stored_hash, password)


def needs_rehash(stored_hash: str) -> bool:
    """True when the stored hash used weaker parameters than current config.

    Lets the cost parameters be raised later and upgraded transparently on the
    next successful login, since that is the only moment the plaintext exists.
    """
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


#: A real Argon2 hash of a random value, built once at import. Login verifies
#: against this when the email does not exist, so a missing account costs the
#: same ~20 ms as a wrong password and response time stops revealing which
#: emails are registered. It must use the same parameters and pepper as real
#: hashes, or the timing differs measurably.
_DUMMY_HASH: Final = _hash_sync(secrets.token_urlsafe(32))


async def verify_dummy(password: str) -> None:
    """Burn the same work as a real verification, then discard the result."""
    await verify_password(_DUMMY_HASH, password)


# ---------------------------------------------------------------------------
# Opaque refresh-token material
# ---------------------------------------------------------------------------
def generate_refresh_token() -> str:
    """Return 256 bits of URL-safe randomness."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    """Return a keyed digest of a refresh token, for storage.

    HMAC rather than bare SHA-256 so that a database dump alone does not let an
    attacker confirm a guessed token offline. Fast (not Argon2) is correct here:
    the token is already 256 bits of randomness, so it is not brute-forceable,
    and lookup happens on every refresh.
    """
    return hmac.new(
        settings.JWT_SECRET_KEY.get_secret_value().encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------
def _encode(subject: str, token_type: TokenType, lifetime: timedelta, **extra: Any) -> str:
    now = utc_now()
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "iat": now,
        "nbf": now,
        "exp": now + lifetime,
        "jti": str(uuid.uuid4()),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        **extra,
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )


def create_access_token(user_id: uuid.UUID | str) -> str:
    return _encode(
        str(user_id),
        "access",
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    """Decode and fully validate a JWT, or raise :class:`InvalidToken`.

    ``expected_type`` is not optional, and the ``typ`` check it drives is
    load-bearing. Both token types are signed with the same key, so signature
    verification alone cannot tell them apart. Without this check a 7-day
    refresh token presented as ``Authorization: Bearer ...`` would verify,
    carry a valid ``sub``, and be accepted by the access-token path -- silently
    turning a 15-minute credential into a 7-day one. The reverse confusion is
    just as bad: an access token accepted at ``/refresh`` would mint tokens
    without ever touching the revocation table, bypassing logout and reuse
    detection entirely.
    """
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.JWT_SECRET_KEY.get_secret_value(),
            # Hardcoded allowlist, never the token header's own `alg`. This is
            # the `alg: none` / RS256-to-HS256 confusion defense.
            algorithms=[settings.JWT_ALGORITHM],
            audience=settings.JWT_AUDIENCE,
            issuer=settings.JWT_ISSUER,
            leeway=settings.JWT_LEEWAY_SECONDS,
            # PyJWT accepts a token with no `exp` unless told to require it.
            options={"require": ["exp", "iat", "nbf", "sub", "jti", "typ"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken from exc

    # PyJWT does not validate custom claims; `typ` must be checked explicitly.
    if payload.get("typ") != expected_type:
        log.warning("token_type_mismatch", expected=expected_type, got=payload.get("typ"))
        raise InvalidToken
    return payload
