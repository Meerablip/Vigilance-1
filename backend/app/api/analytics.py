"""Intelligence: auto-labels from dismissals, recurring-event clusters, retraining-loop status."""
import json

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.entities import Incident, LabelRecord
from app.services import analytics, model_loader

router = APIRouter(prefix="/analytics", tags=["Intelligence"])


@router.get("/labels")
def labels(db: Session = Depends(get_db)):
    rows = db.query(LabelRecord).order_by(LabelRecord.created_at.desc()).limit(100).all()
    return [{"id": r.id, "incident_id": r.incident_id, "label": r.label, "pattern": r.pattern, "reason": r.reason,
             "sensors": json.loads(r.sensors or "[]"), "location_id": r.location_id, "created_at": r.created_at.isoformat()}
            for r in rows]


@router.get("/labels/export", response_class=PlainTextResponse)
def export_labels(db: Session = Depends(get_db)):
    rows = db.query(LabelRecord).order_by(LabelRecord.created_at.asc()).all()
    return "\n".join(json.dumps({"incident_id": r.incident_id, "label": r.label, "pattern": r.pattern,
                                 "sensors": json.loads(r.sensors or "[]"), "location_id": r.location_id,
                                 "created_at": r.created_at.isoformat()}) for r in rows)


@router.get("/clusters")
def clusters(include_demo: bool = True, db: Session = Depends(get_db)):
    q = db.query(Incident)
    if not include_demo:
        q = q.filter(Incident.source != "demo")
    return analytics.clusters(q.all())


@router.get("/retraining")
def retraining(db: Session = Depends(get_db)):
    try:
        info = model_loader.get_model_status()
    except Exception:
        info = {}
    return analytics.retraining_status(db, info or {})
