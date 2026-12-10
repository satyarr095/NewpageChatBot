"""Domain errors and the single HTTP error envelope.

Services raise :class:`AppError` subclasses and never ``HTTPException``, which
keeps business logic independent of FastAPI and unit-testable without a client.
The handlers registered by :func:`register_error_handlers` translate them.
"""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = structlog.get_logger(__name__)


class AppError(Exception):
    """Base class for expected, mapped application errors."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(self, message: str | None = None, *, details: Any = None) -> None:
        self.message = message or self.message
        self.details = details
        super().__init__(self.message)


class ValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "validation_error"
    message = "The submitted data is invalid."


class EmailAlreadyRegistered(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "email_already_registered"
    message = "An account with this email already exists."


class InvalidCredentials(AppError):
    """Deliberately identical for every failure mode.

    Wrong password, unknown email, disabled account and locked account all
    raise this one error with this one message. Distinguishing them -- even
    with a friendlier "account locked" message -- turns the login endpoint into
    a user-enumeration oracle, which is the most common leak in otherwise
    careful auth code.
    """

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_credentials"
    message = "Incorrect email or password."


class InvalidToken(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_token"
    message = "Could not validate credentials."


class InvalidRefreshToken(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_refresh_token"
    message = "Your session has expired. Please sign in again."


class ProjectNotFound(AppError):
    """Raised for a project that is missing *or* owned by someone else.

    The two cases are deliberately indistinguishable. Returning 403 for
    "exists but not yours" would confirm that a given id is a real project,
    turning the endpoint into an existence oracle for other users' data. Same
    reasoning as the byte-identical 401s on login.
    """

    status_code = status.HTTP_404_NOT_FOUND
    code = "project_not_found"
    message = "Project not found."


class RateLimited(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"
    message = "Too many requests. Please try again shortly."


class ServiceUnavailable(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "service_unavailable"
    message = "Service temporarily unavailable."


def _envelope(
    code: str, message: str, *, details: Any = None, request_id: str | None = None
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id,
        }
    }


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


#: Pydantic error keys that may contain the user's submitted value.
_LEAKY_KEYS = frozenset({"input", "ctx", "url"})

#: Pydantic prepends these to the message when a validator raises a plain
#: ``ValueError`` / ``AssertionError``. The remainder is our own copy, written
#: to be shown to a user, so the internal prefix has to come off here. Doing it
#: client-side instead would mean the frontend rewriting server message text --
#: coupling worth avoiding.
_PYDANTIC_MESSAGE_PREFIXES = ("Value error, ", "Assertion failed, ")


def _clean_message(msg: str) -> str:
    for prefix in _PYDANTIC_MESSAGE_PREFIXES:
        if msg.startswith(prefix):
            return msg[len(prefix) :]
    return msg


def _sanitize_validation_errors(raw: list[Any]) -> list[dict[str, str]]:
    """Strip submitted values out of Pydantic validation errors.

    This is a security requirement, not cosmetic. FastAPI's default handler
    serializes ``RequestValidationError.errors()`` verbatim, and each entry
    carries an ``input`` key holding the offending value. For a rejected weak
    password that means the **plaintext password** is returned in the HTTP
    response and written to any log that records response bodies.

    Verified against this stack: a ``SecretStr`` field does NOT prevent it --
    the raw string still appears in ``input`` -- so masking at the schema level
    is not a substitute for stripping it here.
    """
    cleaned: list[dict[str, str]] = []
    for err in raw:
        if not isinstance(err, dict):
            continue
        loc = [str(p) for p in err.get("loc", ()) if p != "body"]
        # Allowlist, not denylist: only these three keys are ever copied, so a
        # future Pydantic version adding another value-bearing key cannot leak
        # through. _LEAKY_KEYS documents what we are deliberately dropping.
        cleaned.append(
            {
                "field": ".".join(loc) or "body",
                "code": str(err.get("type", "invalid")),
                "message": _clean_message(str(err.get("msg", "Invalid value."))),
            }
        )
    return cleaned


def register_error_handlers(app: FastAPI) -> None:
    """Attach handlers so every error response shares one envelope."""

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope(
                exc.code, exc.message, details=exc.details, request_id=_request_id(request)
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_envelope(
                "validation_error",
                "The submitted data is invalid.",
                details=_sanitize_validation_errors(list(exc.errors())),
                request_id=_request_id(request),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope("http_error", str(exc.detail), request_id=_request_id(request)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Log the traceback server-side; never return it to the client.
        log.exception(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            request_id=_request_id(request),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_envelope(
                "internal_error",
                "An unexpected error occurred.",
                request_id=_request_id(request),
            ),
        )
