from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AuditLog, Role, User
from ..schemas import AuditOut, UserCreateIn, UserOut, UserUpdateIn
from ..security import audit, hash_password, require_roles, same_school, tusome_team

router = APIRouter(prefix="/api/admin", tags=["admin"])
# Every school's accounts are in this one table. A school's own admin sees their school's people and may
# switch an account off or on; making accounts, roles and passwords belong to the Tusome team
# (a school's people sign in through Tusome and have no password here).
admin_only = require_roles(Role.admin)


@router.get("/users", response_model=list[UserOut])
def list_users(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return db.scalars(select(User).where(same_school(admin)).order_by(User.role, User.full_name)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreateIn, request: Request, admin: User = Depends(tusome_team), db: Session = Depends(get_db)):
    exists = db.scalar(select(User.id).where(func.lower(User.username) == body.username.lower()))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "That username is taken")
    user = User(
        username=body.username,
        full_name=body.full_name.strip(),
        role=body.role.value,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    db.flush()
    audit(db, "user_created", admin, request, target_id=user.id, role=user.role)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdateIn, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)
):
    user = db.scalar(select(User).where(User.id == user_id, same_school(admin)))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if not admin.can_dashboard and (body.role is not None or body.password is not None or body.full_name is not None):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Names, roles and passwords are set in Tusome, not here")
    if user.id == admin.id and (body.is_active is False or (body.role and body.role != Role.admin)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate yourself or remove your own admin role")

    changes: dict = {}
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
        changes["full_name"] = True
    if body.role is not None and body.role.value != user.role:
        changes["role"] = [user.role, body.role.value]
        user.role = body.role.value
        user.token_version += 1
    if body.is_active is not None and body.is_active != user.is_active:
        changes["is_active"] = body.is_active
        user.is_active = body.is_active
        user.token_version += 1
    if body.password is not None:
        user.password_hash = hash_password(body.password)
        user.token_version += 1
        changes["password_reset"] = True
    if changes:
        audit(db, "user_updated", admin, request, target_id=user.id, **changes)
    db.commit()
    return user


@router.get("/audit", response_model=list[AuditOut])
def audit_log(
    limit: int = Query(100, ge=1, le=500), admin: User = Depends(admin_only), db: Session = Depends(get_db)
):
    q = select(AuditLog)
    if not admin.can_dashboard:
        q = q.where(AuditLog.user_id.in_(select(User.id).where(same_school(admin))))
    return db.scalars(q.order_by(AuditLog.id.desc()).limit(limit)).all()
