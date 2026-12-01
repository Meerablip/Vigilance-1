from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.entities import AuditLog
from app.services.audit_chain import entry_to_dict, verify_audit_chain

router = APIRouter(prefix="/audit", tags=["Audit Chain"])


class AuditEntryOut(BaseModel):
    id: str
    timestamp: str  # canonical timestamp_iso: hash this exact string (see app.services.audit_chain)
    user_identity: str
    action: str
    resource_type: str
    resource_id: Optional[str]
    details: Optional[str]
    previous_hash: Optional[str]
    entry_hash: str


class AuditPage(BaseModel):
    items: List[AuditEntryOut]
    total: int
    limit: int
    offset: int


class AuditVerifyOut(BaseModel):
    valid: bool
    count: int
    head_hash: Optional[str]
    broken_at_id: Optional[str]
    broken_reason: Optional[str]


@router.get("", response_model=AuditPage)
def list_audit_entries(
    resource_id: Optional[str] = Query(None, max_length=128),
    action: Optional[str] = Query(None, max_length=128),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """Audit entries, newest first, optionally filtered by exact `resource_id` and/or `action`."""
    filters = []
    if resource_id:
        filters.append(AuditLog.resource_id == resource_id)
    if action:
        filters.append(AuditLog.action == action)
    total = db.execute(select(func.count()).select_from(AuditLog).where(*filters)).scalar_one()
    rows = db.scalars(
        select(AuditLog).where(*filters)
        .order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .limit(limit).offset(offset)
    ).all()
    return {"items": [entry_to_dict(r) for r in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/verify", response_model=AuditVerifyOut)
def verify_chain(db: Session = Depends(get_db)):
    """Recompute every SHA-256 and previous_hash link across the whole log."""
    return verify_audit_chain(db)
