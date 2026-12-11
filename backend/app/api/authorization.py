import uuid
import datetime
import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.api.deps import current_officer
from app.core.database import get_db
from app.core.roles import SECOND_OFFICER, can_satisfy
from app.core.security import verify_totp_code
from app.models.entities import AuthorizationRecord, Incident, User
from app.services import analytics, dispatch
from app.services.audit_chain import append_audit_entry

DEADLINE_MIN = {"L5": 5, "L4": 12}

router = APIRouter(prefix="/authorizations", tags=["HITL Authorization Queue"])

class DecisionActionRequest(BaseModel):
    decision: str # approved, dismissed, escalated, info_requested
    reason: str
    reviewer_identity: Optional[str] = None  # ignored: the reviewer is the signed-in officer
    second_reviewer_identity: Optional[str] = None  # second officer's email (L5 approval)
    second_reviewer_role: Optional[str] = None  # ignored: read from the second officer's account
    second_reviewer_totp: Optional[str] = None  # required when the second officer has MFA enabled
    destination_system: Optional[str] = "Regional Defense QRF Ingest (Northern Command)"

@router.get("/queue")
def get_authorization_queue(db: Session = Depends(get_db)):
    """
    Returns priority-ranked pending authorization records joined with incident details.
    """
    records = db.query(AuthorizationRecord, Incident).\
        join(Incident, AuthorizationRecord.incident_id == Incident.id).\
        filter(AuthorizationRecord.decision == "pending").\
        order_by(
            # Sort L5 first, then L4, then L3
            Incident.threat_level.desc(),
            Incident.timestamp.desc()
        ).all()
    
    output = []
    for auth, inc in records:
        sensors = []
        try:
            sensors = json.loads(inc.sensors_contributing) if inc.sensors_contributing else []
        except:
            sensors = [inc.sensors_contributing]

        output.append({
            "auth_id": auth.id,
            "incident_id": inc.id,
            "threat_level": inc.threat_level,
            "summary": inc.summary,
            "description": inc.description,
            "confidence": inc.confidence,
            "uncertainty_score": inc.uncertainty_score,
            "location_id": inc.location_id,
            "sensors_contributing": sensors,
            "required_role": auth.required_role,
            "workflow_status": inc.workflow_status,
            "authorization_status": inc.authorization_status,
            "decision_reason": inc.decision_reason,
            "policy_version": inc.policy_version,
            "created_at": auth.created_at.isoformat(),
            **_deadline(auth.created_at, inc.threat_level),
        })
    return output

def _deadline(created_at, level):
    minutes = DEADLINE_MIN.get(level, 25)
    due = created_at + datetime.timedelta(minutes=minutes)
    left = (due - datetime.datetime.utcnow()).total_seconds()
    return {"deadline_minutes": minutes, "deadline_at": due.isoformat() + "Z",
            "seconds_remaining": int(left), "overdue": left < 0,
            "deadline_minutes_remaining": max(0, int(left // 60))}


@router.post("/{auth_id}/decide")
def submit_authorization_decision(auth_id: str, req: DecisionActionRequest, db: Session = Depends(get_db),
                                  officer: User = Depends(current_officer)):
    auth = db.query(AuthorizationRecord).filter(AuthorizationRecord.id == auth_id).first()
    if not auth:
        raise HTTPException(status_code=404, detail="Authorization request not found.")

    if not req.reason or len(req.reason.strip()) < 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mandatory justification required: You must record a reasoned explanation for your decision."
        )

    incident = db.query(Incident).filter(Incident.id == auth.incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Parent incident record not found.")
    if auth.decision != "pending":
        raise HTTPException(status_code=409, detail=f"Already decided: {auth.decision}.")
    if not can_satisfy(officer.role, auth.required_role):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"Role '{officer.role}' cannot decide this; it requires {auth.required_role} or above.")
    reviewer = officer.officer_name or officer.email
    second_name = None

    # Two-person rule for L5 approvals: a different, existing commander/administrator, MFA-verified if enrolled.
    if incident.threat_level == "L5" and req.decision == "approved":
        email = (req.second_reviewer_identity or "").strip().lower()
        second = db.query(User).filter(User.email == email).first() if email else None
        if not second or not second.is_active or second.id == officer.id or second.role not in SECOND_OFFICER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Dual-Officer Protocol: L5 approval needs a second, different officer with role commander or administrator (give their email)."
            )
        if second.is_mfa_enabled and not verify_totp_code(second.mfa_secret, (req.second_reviewer_totp or "").strip()):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Dual-Officer Protocol: the second officer's authenticator code is invalid.")
        second_name = second.officer_name or second.email

    now = datetime.datetime.utcnow()
    auth.decision = req.decision
    auth.reason = req.reason.strip()
    auth.reviewer_id = reviewer

    # Update parent incident
    if req.decision == "approved":
        incident.authorization_status = "approved"
        incident.workflow_status = "authorized_approved"
        incident.communication_status = "acknowledged"

        # Deliver to the connected system and record the measured acknowledgement.
        dest = req.destination_system or "Regional Defense QRF Ingest (Northern Command)"
        dispatch.deliver(db, incident.id, dest, {
            "incident_id": incident.id,
            "threat_level": incident.threat_level,
            "authorized_by": reviewer,
            "second_authorizer": second_name,
            "justification": req.reason.strip(),
            "target_system": dest,
            "policy_rule": f"{incident.policy_version}: COMMANDER_DISPATCH_AUTHORIZED",
            "timestamp": now.isoformat(),
        })

    elif req.decision == "dismissed":
        incident.authorization_status = "rejected"
        incident.workflow_status = "authorized_dismissed"
        analytics.label_dismissal(db, incident, req.reason.strip())
    elif req.decision == "escalated":
        incident.authorization_status = "escalated"
        incident.workflow_status = "escalated"
    elif req.decision == "info_requested":
        incident.workflow_status = "in_review"

    incident.decision_reason = f"Decision by {reviewer} ({officer.role}): {req.reason.strip()}"
    if second_name:
        incident.decision_reason += f" (Dual-authorized by {second_name})"

    # Log in immutable audit log
    append_audit_entry(
        db,
        user_identity=reviewer,
        action=f"HITL_DECISION_{req.decision.upper()}",
        resource_type="AuthorizationRecord",
        resource_id=auth.id,
        details=f"Decision: {req.decision} for Incident {auth.incident_id}. Justification: {req.reason.strip()}" + f" | Role: {officer.role}" + (f" | Dual-Officer: {second_name}" if second_name else ""),
    )
    db.commit()

    return {
        "success": True,
        "message": f"Authorization decision recorded: {req.decision.upper()}",
        "auth_id": auth.id,
        "incident_id": auth.incident_id,
        "threat_level": incident.threat_level,
        "decision": req.decision,
        "workflow_status": incident.workflow_status,
        "reviewer": reviewer,
        "dual_authorized": bool(second_name)
    }
