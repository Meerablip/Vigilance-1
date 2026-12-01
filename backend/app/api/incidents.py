import datetime
from typing import List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models.entities import Incident, AuthorizationRecord, ConnectedMessage
from app.services.audit_chain import append_audit_entry
from app.services.threat_engine import ThreatPolicyEngine

router = APIRouter(prefix="/incidents", tags=["Threat Incidents"])

_DELETE_CHUNK = 500  # keep IN (...) lists well under the SQLite / driver bind-parameter limits


class EvaluateThreatRequest(BaseModel):
    threat_level: str # L1, L2, L3, L4, L5
    confidence: float
    location_id: str
    summary: str
    description: str
    sensors_contributing: List[str]
    sensor_disagreement: bool = False
    source: Literal["operational", "demo"] = "operational"


def purge_demo_incidents(db: Session, older_than_hours: Optional[float] = None) -> int:
    """Delete `source == "demo"` incidents (and their authorizations / messages); never touches operational rows.

    With `older_than_hours` only demo rows older than that are removed (TTL cleanup). The audit entries that
    mention the purged incidents stay in the chain (it is append-only); the purge itself is recorded in it.
    Returns the number of incidents deleted.
    """
    query = select(Incident.id).where(Incident.source == "demo")
    if older_than_hours is not None:
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=older_than_hours)
        query = query.where(Incident.timestamp < cutoff)
    ids = list(db.scalars(query))
    if not ids:
        return 0
    for start in range(0, len(ids), _DELETE_CHUNK):
        chunk = ids[start:start + _DELETE_CHUNK]
        db.execute(delete(AuthorizationRecord).where(AuthorizationRecord.incident_id.in_(chunk)))
        db.execute(delete(ConnectedMessage).where(ConnectedMessage.incident_id.in_(chunk)))
        db.execute(delete(Incident).where(Incident.id.in_(chunk)))
    scope = f" older than {older_than_hours:g}h" if older_than_hours is not None else ""
    append_audit_entry(
        db,
        user_identity="DEMO_CLEANUP_API",
        action="DEMO_INCIDENTS_PURGED",
        resource_type="Incident",
        resource_id=None,
        details=f"Deleted {len(ids)} demo incident(s){scope} with linked authorizations and messages; "
                f"operational incidents untouched. Ids: {', '.join(ids[:20])}{', ...' if len(ids) > 20 else ''}.",
    )
    db.commit()
    return len(ids)


@router.get("/")
def list_incidents(
    threat_level: Optional[str] = None,
    workflow_status: Optional[str] = None,
    include_demo: bool = Query(False, description="Also return source='demo' incidents (hidden by default)"),
    db: Session = Depends(get_db)
):
    query = db.query(Incident)
    if not include_demo:
        query = query.filter(Incident.source != "demo")
    if threat_level:
        query = query.filter(Incident.threat_level == threat_level)
    if workflow_status:
        query = query.filter(Incident.workflow_status == workflow_status)
    return query.order_by(Incident.timestamp.desc()).all()

@router.delete("/demo")
def delete_demo_incidents(
    older_than_hours: Optional[float] = Query(
        None, gt=0, le=24 * 365, description="Only delete demo incidents older than this many hours"
    ),
    db: Session = Depends(get_db),
):
    """Remove demo-tagged incidents only (all, or those older than `older_than_hours`)."""
    return {"deleted": purge_demo_incidents(db, older_than_hours), "older_than_hours": older_than_hours}

@router.get("/{incident_id}")
def get_incident(incident_id: str, db: Session = Depends(get_db)):
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident record not found.")
    return incident

@router.post("/evaluate")
def evaluate_and_create_incident(req: EvaluateThreatRequest, db: Session = Depends(get_db)):
    incident = ThreatPolicyEngine.evaluate_and_route(
        db=db,
        threat_level=req.threat_level,
        confidence=req.confidence,
        location_id=req.location_id,
        summary=req.summary,
        description=req.description,
        sensors_contributing=req.sensors_contributing,
        sensor_disagreement=req.sensor_disagreement,
        source=req.source,
    )
    return {
        "message": "Observation processed by 5-Level Threat Engine",
        "incident": incident
    }
