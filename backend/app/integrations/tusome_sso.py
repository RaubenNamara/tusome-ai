"""Sign in with a Tusome account.

eSpace (TusomeAiController) sends a signed-in person here with a pass:
base64url(json).base64url(HMAC-SHA256(json, shared secret)). This module
checks the signature, the expiry and that the pass is used once, then finds
or creates the matching Tusome AI account. The role comes from Tusome, so
the person gets the assistant for their role in Tusome.
"""

import base64
import hashlib
import hmac
import json
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Role, User

ROLE_MAP = {"student": Role.student.value, "teacher": Role.teacher.value, "hod": Role.hod.value,
            "admin": Role.admin.value, "super_admin": Role.admin.value,
            # the Tusome team, from eSpace's developer portal (school "devportal"); only these
            # Tusome-made accounts may open the AI Dashboard (User.can_dashboard)
            "dev_admin": Role.admin.value}
MAX_AGE = 180  # seconds; eSpace issues passes valid for 120


class PassError(ValueError):
    pass


_used: dict[str, float] = {}
_used_lock = threading.Lock()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify(token: str, secret: str | list[str], now: float | None = None) -> dict:
    """secret may be a list while a key is being changed: the new one and the one before it
    (TUSOME_SSO_SECRET_PREVIOUS), so passes Tusome signed with either still work."""
    now = time.time() if now is None else now
    secrets = [secret] if isinstance(secret, str) else [x for x in secret if x and len(x) >= 32]
    try:
        body, sig = token.strip().split(".", 1)
        given = _b64d(sig)
        if not any(
            hmac.compare_digest(hmac.new(k.encode(), body.encode(), hashlib.sha256).digest(), given) for k in secrets
        ):
            raise PassError("bad signature")
        data = json.loads(_b64d(body))
    except PassError:
        raise
    except (ValueError, TypeError) as e:
        raise PassError("unreadable pass") from e
    if data.get("v") != 1 or not all(k in data for k in ("school", "role", "id", "exp", "nonce", "iat")):
        raise PassError("incomplete pass")
    if not (data["iat"] - 30 <= now <= data["exp"]) or data["exp"] - data["iat"] > MAX_AGE:
        raise PassError("expired pass")
    if data["role"] not in ROLE_MAP:
        raise PassError("this Tusome account type cannot use Tusome AI")
    if (data["role"] == "dev_admin") != (data["school"] == "devportal"):  # only the dev portal makes these
        raise PassError("this Tusome account type cannot use Tusome AI")
    with _used_lock:  # each pass works once
        for k in [k for k, exp in _used.items() if exp < now]:
            del _used[k]
        if data["nonce"] in _used:
            raise PassError("pass already used")
        _used[data["nonce"]] = data["exp"] + 60
    return data


def account_for(db: Session, data: dict) -> User:
    """The Tusome AI account for this Tusome person, created or brought up to date."""
    school = str(data["school"] or "home")[:40]
    ext = f"tusome:{school}:{data['role']}:{int(data['id'])}"
    role = ROLE_MAP[data["role"]]
    name = (str(data.get("name") or "").strip() or "Tusome user")[:160]
    user = db.scalar(select(User).where(User.external_id == ext))
    if user is None:
        user = User(username=f"tusome-{school}-{data['role']}-{int(data['id'])}"[:80], full_name=name, role=role,
                    password_hash="!tusome-sso",  # no password: these accounts only sign in through Tusome
                    external_id=ext, is_active=True)
        db.add(user)
        db.flush()
    else:
        if user.role != role:  # role changed in Tusome: old sessions end, chats move to the new assistant
            user.role = role
            user.token_version += 1
        user.full_name = name
    return user
