"""Authentication request and response schemas."""

from __future__ import annotations

import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from app.core.config import settings
from app.schemas.user import UserRead

#: A small curated set of the most-guessed passwords, plus the ones a developer
#: reflexively types. Kept deliberately short: a million-line list costs real
#: memory for diminishing returns, and the 12-character minimum already
#: excludes most of the classic breach corpus.
_WEAK_PASSWORDS = frozenset(
    {
        "password",
        "password1",
        "password12",
        "password123",
        "password1234",
        "passw0rd123",
        "p@ssw0rd123",
        "qwertyuiop",
        "qwerty123456",
        "123456789012",
        "1234567890123",
        "111111111111",
        "000000000000",
        "letmein12345",
        "iloveyou1234",
        "welcome12345",
        "admin1234567",
        "administrator",
        "changeme1234",
        "secret123456",
        "trustno1234",
        "monkey123456",
        "dragon123456",
        "football1234",
        "baseball1234",
        "sunshine1234",
        "princess1234",
        "shadow123456",
        "master123456",
        "superman1234",
        "michael12345",
        "jennifer1234",
        "hunter123456",
        "correctbatteryhorsestaple",
    }
)


def normalize_email(value: str) -> str:
    """Normalize an email for storage and comparison.

    NFKC normalize, strip surrounding whitespace, then lowercase. Lowercasing
    the local-part is technically non-compliant with RFC 5321 (local-parts are
    case-sensitive) but matches what every mail provider actually does and what
    users expect. Nothing else is altered: Gmail dots and ``+tags`` are
    deliberately preserved, since stripping them is provider-specific and
    surprises users.

    This is the single place normalization happens, so signup and login cannot
    drift apart -- a drift that would let two accounts share an email.
    """
    return unicodedata.normalize("NFKC", value).strip().lower()


def validate_password_strength(value: str) -> str:
    """Enforce the password policy.

    Length-first, following NIST SP 800-63B: no character-composition rules,
    which merely push users toward ``Password1!``.
    """
    normalized = unicodedata.normalize("NFKC", value)

    if len(normalized) < settings.PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters.")
    if len(normalized) > settings.PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must be at most {settings.PASSWORD_MAX_LENGTH} characters.")
    if any(unicodedata.category(ch) == "Cc" for ch in normalized):
        raise ValueError("Password must not contain control characters.")
    if normalized.casefold() in _WEAK_PASSWORDS:
        raise ValueError("That password is too common. Please choose another.")
    if len(set(normalized)) < 5:
        raise ValueError("Password is too repetitive. Please choose another.")

    lowered = normalized.casefold()
    for run in ("abcdefgh", "12345678", "qwertyui"):
        if run in lowered:
            raise ValueError("Password contains a predictable sequence.")
    return normalized


Email = Annotated[EmailStr, AfterValidator(normalize_email)]
#: Note: NOT SecretStr. Verified on this stack that a SecretStr field still has
#: its raw value echoed in FastAPI's default 422 `input` key, so masking here
#: buys nothing; the real fix is the sanitizing validation handler in
#: app.core.errors. Keeping it a plain str avoids implying a protection that
#: does not exist.
Password = Annotated[str, Field(min_length=1, max_length=1024)]


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    password: Annotated[Password, AfterValidator(validate_password_strength)]


class LoginRequest(BaseModel):
    """Login deliberately does not re-run the strength policy.

    Validating strength here would reject a user whose password predates a
    policy change, and the 422-vs-401 difference would leak which passwords
    satisfy current policy.
    """

    model_config = ConfigDict(extra="forbid")

    email: Email
    password: Password


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserRead
