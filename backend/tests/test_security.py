"""Unit tests for the crypto primitives, independent of HTTP and the database."""

from __future__ import annotations

import uuid

import jwt
import pytest
from app.core import security
from app.core.config import settings
from app.core.errors import InvalidToken
from app.schemas.auth import normalize_email, validate_password_strength
from pydantic import SecretStr

PW = "correct-horse-battery-staple"


async def test_same_password_yields_different_hashes() -> None:
    """Proves Argon2 applies a unique random salt per password."""
    assert await security.hash_password(PW) != await security.hash_password(PW)


async def test_hash_is_argon2id_with_expected_cost() -> None:
    h = await security.hash_password(PW)
    assert h.startswith("$argon2id$v=19$m=65536,t=3,p=2$")


async def test_verify_roundtrip() -> None:
    h = await security.hash_password(PW)
    assert await security.verify_password(h, PW)
    assert not await security.verify_password(h, PW + "x")


async def test_malformed_hash_is_rejected_not_raised() -> None:
    assert not await security.verify_password("not-a-hash", PW)


async def test_nfkc_equivalence() -> None:
    """Composed and decomposed Unicode must be the same password."""
    composed, decomposed = "paéssword-long", "paéssword-long"
    h = await security.hash_password(composed)
    assert await security.verify_password(h, decomposed)


async def test_pepper_is_load_bearing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the pepper, a stolen hash cannot be verified at all."""
    h = await security.hash_password(PW)
    # `app.core.security` does `from app.core.config import settings`, so this
    # is the very same object the hashing code reads.
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", SecretStr("z" * 64))
    assert not await security.verify_password(h, PW)


async def test_oversized_password_rejected() -> None:
    with pytest.raises(security.PasswordTooLong):
        await security.hash_password("x" * (security.MAX_PASSWORD_BYTES + 1))


def test_refresh_token_digest_is_keyed_and_not_the_token() -> None:
    tok = security.generate_refresh_token()
    digest = security.hash_refresh_token(tok)
    assert digest == security.hash_refresh_token(tok)  # deterministic
    assert tok not in digest
    assert len(digest) == 64


# --------------------------------------------------------------------- tokens
def test_access_token_roundtrip() -> None:
    uid = uuid.uuid4()
    payload = security.decode_token(security.create_access_token(uid), expected_type="access")
    assert payload["sub"] == str(uid)
    assert payload["typ"] == "access"
    for claim in ("exp", "iat", "nbf", "jti", "iss", "aud"):
        assert claim in payload


def test_access_token_rejected_when_refresh_expected() -> None:
    """The typ guard: without it a refresh token would work as an access token."""
    token = security.create_access_token(uuid.uuid4())
    with pytest.raises(InvalidToken):
        security.decode_token(token, expected_type="refresh")


def test_tampered_signature_rejected() -> None:
    token = security.create_access_token(uuid.uuid4())
    tampered = token[:-4] + ("aaaa" if not token.endswith("aaaa") else "bbbb")
    with pytest.raises(InvalidToken):
        security.decode_token(tampered, expected_type="access")


def test_alg_none_rejected() -> None:
    """Defense against the alg:none / algorithm-confusion attack."""
    forged = jwt.encode({"sub": "x", "typ": "access"}, key="", algorithm="none")
    with pytest.raises(InvalidToken):
        security.decode_token(forged, expected_type="access")


def test_token_without_exp_rejected() -> None:
    """PyJWT accepts a missing exp unless explicitly required."""
    forged = jwt.encode(
        {
            "sub": "x",
            "typ": "access",
            "iat": 0,
            "nbf": 0,
            "jti": "j",
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(InvalidToken):
        security.decode_token(forged, expected_type="access")


def test_wrong_audience_rejected() -> None:
    forged = jwt.encode(
        {
            "sub": "x",
            "typ": "access",
            "exp": 9999999999,
            "iat": 0,
            "nbf": 0,
            "jti": "j",
            "iss": settings.JWT_ISSUER,
            "aud": "someone-else",
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(InvalidToken):
        security.decode_token(forged, expected_type="access")


# ----------------------------------------------------------------- normalizing
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  USER@Example.COM ", "user@example.com"),
        ("User+Tag@Example.com", "user+tag@example.com"),
        ("first.last@Example.COM", "first.last@example.com"),
    ],
)
def test_email_normalization(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


def test_email_plus_tag_and_dots_preserved() -> None:
    """Provider-specific stripping would surprise users; we do not do it."""
    assert normalize_email("a.b+tag@gmail.com") == "a.b+tag@gmail.com"


@pytest.mark.parametrize(
    "bad",
    ["short", "aaaaaaaaaaaaaa", "abcdefghijklmn", "password1234", "123456789012"],
)
def test_weak_passwords_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_password_strength(bad)


def test_strong_password_accepted() -> None:
    assert validate_password_strength(PW) == PW
