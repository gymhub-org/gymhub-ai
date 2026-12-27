import os
from dataclasses import dataclass

import httpx
from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

import backend_client
from messages import ApiError, request_locale

SECRET_KEY = os.getenv("SECRET_KEY") or ""
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY environment variable is not set — refusing to start")
ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


@dataclass
class AuthUser:
    id: str
    # Empty when the profile has none: the ``sub`` of the token is an account id, not a name.
    name: str
    token: str
    is_root: bool = False
    # The profile language ("es" | "en"), None when the user has not chosen one.
    locale: str | None = None


async def get_current_user(request: Request, token: str = Depends(oauth2_scheme)) -> AuthUser:
    lang = request_locale(request)
    # Decode locally to reject malformed/expired tokens fast…
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if not payload.get("sub"):
            raise ApiError(401, "AUTH_INVALID_TOKEN", lang)
    except JWTError:
        raise ApiError(401, "AUTH_INVALID_TOKEN", lang)

    # …then resolve the user via the backend so the AI server never reads the DB.
    try:
        me = backend_client.get("/auth/me", token)
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise ApiError(401 if status == 401 else 502, "AUTH_VALIDATION_FAILED", lang)
    except Exception:
        raise ApiError(502, "AUTH_BACKEND_UNAVAILABLE", lang)

    if not me or not me.get("id"):
        raise ApiError(401, "AUTH_USER_NOT_FOUND", lang)

    return AuthUser(
        id=me["id"],
        name=(me.get("name") or "").strip(),
        token=token,
        is_root=bool(me.get("is_root")),
        locale=me.get("locale") if me.get("locale") in ("es", "en") else None,
    )
