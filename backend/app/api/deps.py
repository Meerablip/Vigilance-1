"""Bearer-token officer authentication and role guards."""
from typing import Iterable, Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import verify_access_token
from app.models.entities import User


def current_officer(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in as an officer: this action needs a Bearer token.",
                            headers={"WWW-Authenticate": "Bearer"})
    payload = verify_access_token(authorization.split(" ", 1)[1].strip())
    user = db.query(User).filter(User.id == payload.get("sub")).first() if payload else None
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session is invalid or expired; sign in again.",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_roles(roles: Iterable[str]):
    allowed = set(roles)

    def guard(user: User = Depends(current_officer)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Role '{user.role}' may not do this; needs one of: {', '.join(sorted(allowed))}.")
        return user

    return guard
