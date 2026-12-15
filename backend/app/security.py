"""Authentication and role checks.

A user's role always comes from the database row behind a valid token,
never from anything the user types to the AI.
"""

import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AuditLog, Role, User

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "tv": user.token_version,
        "iat": now,
        "exp": now + timedelta(minutes=s.jwt_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def _unauthorized(detail: str = "Not signed in") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise _unauthorized()
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
        user_id = int(payload["sub"])
        token_version = int(payload.get("tv", -1))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _unauthorized("Session expired, sign in again")
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.token_version != token_version:
        raise _unauthorized("Session expired, sign in again")
    return user


def require_roles(*roles: Role):
    allowed = {r.value for r in roles}

    def check(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this")
        return user

    return check


def audit(db: Session, action: str, user: User | None, request: Request | None = None, **detail) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            detail=detail,
            ip=request.client.host if request and request.client else None,
        )
    )


class LoginLimiter:
    """Counts failed logins per username in memory (one process)."""

    def __init__(self) -> None:
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _trim(self, key: str) -> deque[float]:
        window = get_settings().login_window_seconds
        q = self._fails[key]
        cutoff = time.monotonic() - window
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def blocked(self, username: str) -> bool:
        return len(self._trim(username.lower())) >= get_settings().login_max_failures

    def fail(self, username: str) -> None:
        self._trim(username.lower()).append(time.monotonic())

    def clear(self, username: str) -> None:
        self._fails.pop(username.lower(), None)


login_limiter = LoginLimiter()
