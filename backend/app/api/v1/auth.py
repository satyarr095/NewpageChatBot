"""Authentication endpoints. HTTP concerns only."""

from __future__ import annotations

import ipaddress
from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response, status

from app.api.deps import AuthServiceDep, CurrentUser
from app.core.config import settings
from app.core.cookies import clear_refresh_cookie, set_refresh_cookie
from app.core.errors import InvalidRefreshToken
from app.core.rate_limit import limiter
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse
from app.schemas.user import UserRead

router = APIRouter(prefix="/auth", tags=["auth"])

RefreshCookie = Annotated[str | None, Cookie(alias=settings.REFRESH_COOKIE_NAME)]


def _client_ip(request: Request) -> str | None:
    """The peer address, or None when it is not one.

    `request.client.host` is not guaranteed to be an IP. A Unix-socket
    upstream reports "unix", an ASGI test client reports "testclient", and
    some proxy setups report a hostname. That value lands in an INET column,
    where anything else is rejected and takes the whole request down with it.

    This field exists for an audit trail, so an unparseable value is worth
    dropping, never worth failing a login over.
    """
    if request.client is None:
        return None
    try:
        return str(ipaddress.ip_address(request.client.host))
    except ValueError:
        return None


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post(
    "/signup",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
)
@limiter.limit(settings.RATE_LIMIT_SIGNUP)
async def signup(request: Request, body: SignupRequest, service: AuthServiceDep) -> UserRead:
    """Create a user. Does not issue tokens -- the client then calls /login.

    Keeping session creation to exactly one code path means there is only one
    place that sets cookies and only one place to audit.
    """
    user = await service.signup(email=body.email, password=body.password)
    return UserRead.model_validate(user)


@router.post("/login", response_model=TokenResponse, summary="Sign in")
@limiter.limit(settings.RATE_LIMIT_LOGIN)
async def login(
    request: Request, response: Response, body: LoginRequest, service: AuthServiceDep
) -> TokenResponse:
    access, refresh, user = await service.login(
        email=body.email,
        password=body.password,
        user_agent=_user_agent(request),
        ip_address=_client_ip(request),
    )
    set_refresh_cookie(response, refresh)
    return TokenResponse(
        access_token=access,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse, summary="Rotate the session")
@limiter.limit(settings.RATE_LIMIT_REFRESH)
async def refresh_tokens(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    refresh_token: RefreshCookie = None,
) -> TokenResponse:
    if not refresh_token:
        raise InvalidRefreshToken
    try:
        access, new_refresh, user = await service.refresh(
            raw_token=refresh_token,
            user_agent=_user_agent(request),
            ip_address=_client_ip(request),
        )
    except InvalidRefreshToken:
        # Clear the dead cookie so the browser stops replaying it, which would
        # otherwise keep tripping reuse detection on every page load.
        clear_refresh_cookie(response)
        raise
    set_refresh_cookie(response, new_refresh)
    return TokenResponse(
        access_token=access,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out")
async def logout(
    service: AuthServiceDep,
    refresh_token: RefreshCookie = None,
) -> Response:
    """Always 204, even with no cookie: logout reveals nothing."""
    await service.logout(raw_token=refresh_token)
    # The cookie must be cleared on the response actually returned. Setting it
    # on an injected Response and then returning a new one silently discards
    # the Set-Cookie header, leaving the browser replaying a dead token.
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(response)
    return response


@router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out of every device",
)
async def logout_all(user: CurrentUser, service: AuthServiceDep) -> Response:
    await service.logout_all(user_id=user.id)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(response)
    return response


@router.get("/me", response_model=UserRead, summary="The signed-in user")
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
