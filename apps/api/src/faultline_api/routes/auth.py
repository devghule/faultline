"""GitHub OAuth login flow (ADR 0007)."""

import secrets
from typing import Annotated
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse, Response

from faultline_api.auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE_S,
    STATE_COOKIE,
    STATE_MAX_AGE_S,
    CurrentUser,
    User,
    encode_session,
    login_allowed,
    serializer,
)
from faultline_api.settings import Settings, get_settings

router = APIRouter(prefix="/auth", tags=["auth"])
AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105 - a URL, not a secret
USER_URL = "https://api.github.com/user"

SettingsDep = Annotated[Settings, Depends(get_settings)]


def _secure(settings: Settings) -> bool:
    return settings.api_base_url.startswith("https://")


def _callback_url(settings: Settings) -> str:
    return f"{settings.api_base_url.rstrip('/')}/auth/github/callback"


@router.get("/github/login")
def github_login(settings: SettingsDep) -> RedirectResponse:
    if settings.faultline_auth_mode == "disabled":
        return RedirectResponse(settings.ui_base_url)
    if not settings.github_oauth_client_id:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GitHub OAuth is not configured")
    state = secrets.token_urlsafe(32)
    query = urlencode(
        {
            "client_id": settings.github_oauth_client_id,
            "redirect_uri": _callback_url(settings),
            "scope": "read:user",
            "state": state,
            "allow_signup": "false",
        }
    )
    resp = RedirectResponse(f"{AUTHORIZE_URL}?{query}")
    resp.set_cookie(
        STATE_COOKIE,
        serializer(settings, "oauth-state").dumps(state),
        max_age=STATE_MAX_AGE_S,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path="/auth",
    )
    return resp


async def fetch_github_user(settings: Settings, code: str) -> User:
    async with httpx.AsyncClient(timeout=10) as client:
        token_resp = await client.post(
            TOKEN_URL,
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_oauth_client_id,
                "client_secret": settings.github_oauth_client_secret.get_secret_value(),
                "code": code,
                "redirect_uri": _callback_url(settings),
            },
        )
        token_resp.raise_for_status()
        token = token_resp.json().get("access_token")
        if not token:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "GitHub rejected the login")
        user_resp = await client.get(
            USER_URL,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        user_resp.raise_for_status()
        u = user_resp.json()
    return User(login=str(u["login"]), name=u.get("name"), avatar_url=u.get("avatar_url"))


@router.get("/github/callback")
async def github_callback(
    settings: SettingsDep,
    code: str,
    state: str,
    faultline_oauth_state: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    try:
        expected = serializer(settings, "oauth-state").loads(
            faultline_oauth_state or "", max_age=STATE_MAX_AGE_S
        )
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid OAuth state") from exc
    if not secrets.compare_digest(str(expected), state):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid OAuth state")
    try:
        user = await fetch_github_user(settings, code)
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "GitHub is unreachable") from exc
    if not login_allowed(settings, user.login):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{user.login} is not allowed")
    resp = RedirectResponse(settings.ui_base_url)
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    resp.set_cookie(
        SESSION_COOKIE,
        encode_session(settings, user),
        max_age=SESSION_MAX_AGE_S,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
    )
    return resp


@router.get("/me")
def me(user: CurrentUser, settings: SettingsDep) -> dict[str, object]:
    return {
        "user": user.model_dump(),
        "auth_mode": settings.faultline_auth_mode,
        "public_read": settings.public_read,
        "demo_enabled": settings.demo_enabled,
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(_: Request) -> Response:
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(SESSION_COOKIE)
    return resp
