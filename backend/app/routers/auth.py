from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..integrations import tusome_sso
from ..models import User
from ..schemas import LoginIn, PasswordChangeIn, TokenOut, UserOut
from ..security import audit, create_token, current_user, hash_password, login_limiter, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Checked against when the username does not exist, so both paths take as long.
_DUMMY_HASH = hash_password("tusome-ai-dummy-password")


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    username = body.username.strip()
    address = request.client.host if request.client else None
    if login_limiter.blocked(username, address):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again in 15 minutes.")

    user = db.scalar(select(User).where(func.lower(User.username) == username.lower()))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        login_limiter.fail(username, address)
        audit(db, "login_failed", user, request, username=username)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")

    login_limiter.clear(username)
    audit(db, "login", user, request)
    db.commit()
    return TokenOut(token=create_token(user), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/password", response_model=TokenOut)
def change_password(
    body: PasswordChangeIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # signs out every other session
    audit(db, "password_changed", user, request)
    db.commit()
    return TokenOut(token=create_token(user), user=UserOut.model_validate(user))


# ---------------------------------------------------------------- Sign in with Tusome
class TusomePassIn(BaseModel):
    token: str = Field(min_length=20, max_length=4000)


@router.get("/tusome")
def tusome_sign_in_info():
    """Whether "Sign in with Tusome" is available, and where its button goes."""
    s = get_settings()
    on = bool(s.tusome_sso_secret and len(s.tusome_sso_secret) >= 32 and s.tusome_sso_url)
    return {"enabled": on, "url": s.tusome_sso_url if on else None, "login_url": s.tusome_login_url if on else None,
            "origins": s.tusome_origin_list if on else []}


@router.post("/tusome", response_model=TokenOut)
def tusome_sign_in(body: TusomePassIn, request: Request, db: Session = Depends(get_db)):
    """Exchanges a pass from Tusome (eSpace) for a Tusome AI session."""
    s = get_settings()
    if not (s.tusome_sso_secret and len(s.tusome_sso_secret) >= 32):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        data = tusome_sso.verify(body.token, [s.tusome_sso_secret, s.tusome_sso_secret_previous or ""])
    except tusome_sso.PassError as e:
        audit(db, "login_tusome_failed", None, request, reason=str(e))
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This Tusome sign-in link is not valid or has expired. Open Tusome AI from Tusome again.")
    user = tusome_sso.account_for(db, data)
    if not user.is_active:
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your Tusome AI account has been turned off. Ask your school administrator.")
    audit(db, "login", user, request, via="tusome", school=data["school"])
    db.commit()
    return TokenOut(token=create_token(user), user=UserOut.model_validate(user))
