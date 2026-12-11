import json
import uuid
import datetime
from dataclasses import dataclass
from typing import Optional
from sqlalchemy.orm import Session
from app.models.entities import Incident, AuthorizationRecord, ConnectedMessage
from app.services.audit_chain import append_audit_entry

INCIDENT_SOURCES = ("operational", "demo")


@dataclass(frozen=True)
class RoutingDecision:
    """Pure outcome of the policy rules for one observation (no DB, no side effects)."""
    rule: str  # confidence_fallback | sensor_disagreement | auto_dispatch | human_review
    workflow_status: str
    authorization_status: str
    communication_status: str
    decision_reason: str
    required_role: Optional[str]


class ThreatPolicyEngine:
    POLICY_VERSION = "VIGILANCE-DEMO-2.5"
    CONFIDENCE_FALLBACK_THRESHOLD = 75.0
    # Zone-aware sensitivity: the fallback threshold per sector (default above for unknown sectors).
    ZONE_THRESHOLDS = {"LOC-NORTH-01": 70.0, "LOC-WEST-02": 80.0, "LOC-EAST-03": 75.0, "LOC-CENTRAL-04": 85.0}

    @classmethod
    def threshold_for(cls, location_id: Optional[str]) -> float:
        return cls.ZONE_THRESHOLDS.get(location_id or "", cls.CONFIDENCE_FALLBACK_THRESHOLD)

    @classmethod
    def decide(cls, threat_level: str, confidence: float, sensor_disagreement: bool = False,
               location_id: Optional[str] = None) -> RoutingDecision:
        """The routing rules, in priority order. `evaluate_and_route` and the Copilot `/why` both use this."""
        threshold = cls.threshold_for(location_id)
        if confidence < threshold or sensor_disagreement:
            # Fallback policy: low confidence or sensor conflict overrides automation
            return RoutingDecision(
                rule="confidence_fallback" if confidence < threshold else "sensor_disagreement",
                workflow_status="fallback_held",
                authorization_status="pending",
                communication_status="queued",
                decision_reason=(f"FALLBACK TRIGGERED: Confidence ({confidence}%) is below the {threshold:g}% zone threshold."
                                 if confidence < threshold else
                                 "FALLBACK TRIGGERED: the arbitrator found a sensor disagreement.")
                                + " Automated dispatch held for review.",
                required_role="supervisor",
            )
        if threat_level in ["L1", "L2"]:
            # Path A: Automated AI-led workflow
            return RoutingDecision(
                rule="auto_dispatch",
                workflow_status="automated_dispatched",
                authorization_status="not_required",
                communication_status="transmitted",
                decision_reason=f"Policy {cls.POLICY_VERSION}: Level {threat_level} auto-dispatched within predefined defense telemetry bounds.",
                required_role=None,
            )
        # Path B: Human-in-the-Loop review queue for L3, L4, L5
        return RoutingDecision(
            rule="human_review",
            workflow_status="pending_authorization",
            authorization_status="pending",
            communication_status="queued",
            decision_reason=f"Policy {cls.POLICY_VERSION}: High consequence level {threat_level} requires verified commander sign-off.",
            required_role="administrator" if threat_level == "L5" else "supervisor",
        )

    @classmethod
    def evaluate_and_route(
        cls,
        db: Session,
        threat_level: str,
        confidence: float,
        location_id: str,
        summary: str,
        description: str,
        sensors_contributing: list,
        sensor_disagreement: bool = False,
        source: str = "operational",
    ) -> Incident:
        if source not in INCIDENT_SOURCES:
            raise ValueError(f"source must be one of {INCIDENT_SOURCES}, got {source!r}")
        incident_id = f"INC-2026-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.datetime.utcnow()

        # Step 1-2: Check uncertainty & fallback triggers, determine workflow and routing path
        uncertainty_score = round(100.0 - confidence, 1)
        decision = cls.decide(threat_level, confidence, sensor_disagreement, location_id)
        workflow_status = decision.workflow_status
        authorization_status = decision.authorization_status
        comm_status = decision.communication_status
        decision_reason = decision.decision_reason
        required_role = decision.required_role

        # Step 3: Create Incident Record
        incident = Incident(
            id=incident_id,
            timestamp=now,
            threat_level=threat_level,
            confidence=confidence,
            uncertainty_score=uncertainty_score,
            location_id=location_id,
            summary=summary,
            description=description,
            sensors_contributing=json.dumps(sensors_contributing),
            workflow_status=workflow_status,
            authorization_status=authorization_status,
            communication_status=comm_status,
            decision_reason=decision_reason,
            policy_version=cls.POLICY_VERSION,
            source=source,
            sensor_disagreement=bool(sensor_disagreement),
            created_at=now
        )
        db.add(incident)
        db.flush()

        # Step 4: If L1/L2 auto-dispatched, create simulated connected defense network message
        if workflow_status == "automated_dispatched":
            msg = ConnectedMessage(
                id=f"MSG-{uuid.uuid4().hex[:8].upper()}",
                incident_id=incident_id,
                destination_system="Regional Defense QRF Ingest",
                payload=json.dumps({
                    "incident_id": incident_id,
                    "threat_level": threat_level,
                    "summary": summary,
                    "timestamp": now.isoformat(),
                    "dispatched_by": "VIGILANCE Autonomous Policy Engine"
                }),
                status="acknowledged", # Simulated real-time defense handshake
                ack_received_at=now,
                created_at=now
            )
            db.add(msg)
            incident.communication_status = "acknowledged"

        # Step 5: If HITL required, create Authorization Record in queue
        if authorization_status == "pending":
            auth_rec = AuthorizationRecord(
                id=f"AUTH-{uuid.uuid4().hex[:8].upper()}",
                incident_id=incident_id,
                required_role=required_role,
                decision="pending",
                reason="Awaiting supervisory decision review and reason justification",
                created_at=now
            )
            db.add(auth_rec)

        # Step 6: Log in the hash-chained audit log (same transaction as the incident)
        append_audit_entry(
            db,
            user_identity="SYSTEM_AI_ENGINE",
            action="INCIDENT_CLASSIFIED_AND_ROUTED",
            resource_type="Incident",
            resource_id=incident_id,
            details=f"Classified {threat_level} with {confidence}% confidence. Workflow: {workflow_status}. Source: {source}.",
        )

        db.commit()
        db.refresh(incident)
        return incident
