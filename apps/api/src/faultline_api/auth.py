"""Session auth (ADR 0007): GitHub OAuth, then a signed HTTP-only cookie.

FAULTLINE_AUTH_MODE=disabled (local dev, CI) treats every request as the user "local".
"""

import hmac
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

from faultline_api.settings import Settings, get_settings

SESSION_COOKIE = "faultline_session"
STATE_COOKIE = "faultline_oauth_state"
SESSION_MAX_AGE_S = 12 * 3600
STATE_MAX_AGE_S = 600


class User(BaseModel):
    login: str
    name: str | None = None
    avatar_url: str | None = None


LOCAL_USER = User(login="local", name="Local developer")
GUEST = User(login="guest", name="Guest")


def serializer(settings: Settings, salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt=salt)


def encode_session(settings: Settings, user: User) -> str:
    return serializer(settings, "session").dumps(user.model_dump())


def decode_session(settings: Settings, token: str) -> User | None:
    try:
        data = serializer(settings, "session").loads(token, max_age=SESSION_MAX_AGE_S)
    except BadSignature:
        return None
    return User.model_validate(data)


def login_allowed(settings: Settings, login: str) -> bool:
    allowed = {x.strip().lower() for x in settings.allowed_github_logins.split(",") if x.strip()}
    return not allowed or login.lower() in allowed


AUTOMATION_USER = User(login="chaos-lab", name="Chaos Lab")


def current_user(
    settings: Annotated[Settings, Depends(get_settings)],
    faultline_session: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if settings.faultline_auth_mode == "disabled":
        return LOCAL_USER
    token = settings.automation_token.get_secret_value()
    if token and authorization and authorization.startswith("Bearer "):
        if hmac.compare_digest(authorization.removeprefix("Bearer ").encode(), token.encode()):
            return AUTOMATION_USER
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")
    user = decode_session(settings, faultline_session) if faultline_session else None
    if user is None or not login_allowed(settings, user.login):
        if settings.public_read:
            return GUEST  # public demo: read-only (ADR 0011)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in required")
    return user


def signed_in_user(user: Annotated[User, Depends(current_user)]) -> User:
    """Writes (resolve, re-run, feedback) always need a real sign-in, even in demo mode.

    The automation token is read-only apart from the endpoints that opt in through
    `automation_or_signed_in_user` (the Chaos Lab only reads and saves benchmark snapshots).
    """
    if user.login == GUEST.login:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in to do this")
    if user.login == AUTOMATION_USER.login:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "the automation token cannot do this")
    return user


def automation_or_signed_in_user(user: Annotated[User, Depends(current_user)]) -> User:
    if user.login == AUTOMATION_USER.login:
        return user
    return signed_in_user(user)


def require_csrf_header(x_requested_with: Annotated[str | None, Header()] = None) -> None:
    """State-changing requests must carry a header a cross-site form cannot set."""
    if x_requested_with != "faultline":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing X-Requested-With: faultline")


CurrentUser = Annotated[User, Depends(current_user)]
SignedInUser = Annotated[User, Depends(signed_in_user)]
