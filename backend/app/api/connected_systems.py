import uuid
import datetime
import json
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import require_roles
from app.core.roles import DISPATCHERS
from app.models.entities import ConnectedMessage, User
from app.services import dispatch
from app.services.audit_chain import append_audit_entry

router = APIRouter(prefix="/connected-systems", tags=["Connected Military Systems & Dispatch"])

# Every payload from this module is produced by a local deterministic simulator: no external
# network is contacted and the latency / packet figures are fixed constants, not measurements.
SIMULATION_TAG = {"simulated": True, "mode": "deterministic_simulator"}

class PingRequest(BaseModel):
    destination_system: str

class ManualDispatchRequest(BaseModel):
    incident_id: str
    destination_system: str
    payload_summary: str
    dispatched_by: Optional[str] = None  # ignored: taken from the signed-in officer

@router.get("/status")
def get_connected_systems_status():
    """
    Returns the simulated connectivity profile (status, latency, protocol labels) of the connected
    systems. Static simulator data, not live telemetry; every entry carries `simulated: true`.
    """
    systems = [
        {
            "id": "SYS-NET-01",
            "name": "Regional Defense HQ (Joint Ops Sector North)",
            "type": "C2 Command Net",
            "protocol": "Link-16 Tactical Data Exchange",
            "status": "ONLINE",
            "latency_ms": 28.4,
            "packets_transmitted": 1420,
            "packet_delivery_rate": "99.98%",
            "security": "Type-1 High Grade Crypto"
        },
        {
            "id": "SYS-NET-02",
            "name": "Air Defense & Radar Ground Network (AD-Net)",
            "type": "Early Warning Telemetry",
            "protocol": "ASTERIX Cat-048 / 034 Sensor Bus",
            "status": "ONLINE",
            "latency_ms": 19.8,
            "packets_transmitted": 3890,
            "packet_delivery_rate": "100.00%",
            "security": "AES-256-GCM Encrypted"
        },
        {
            "id": "SYS-NET-03",
            "name": "Quick Reaction Force (QRF Tactical Radio Mesh)",
            "type": "Mobile Response Dispatch",
            "protocol": "SINCGARS Frequency Hopping / IP Mesh",
            "status": "ONLINE",
            "latency_ms": 42.1,
            "packets_transmitted": 842,
            "packet_delivery_rate": "99.85%",
            "security": "Frequency Agile Tactical Net"
        },
        {
            "id": "SYS-NET-04",
            "name": "Naval Coastal Defense Corridor Node",
            "type": "Maritime Surveillance Ingest",
            "protocol": "Over-The-Horizon Radar & AIS Stream",
            "status": "ONLINE",
            "latency_ms": 31.6,
            "packets_transmitted": 2105,
            "packet_delivery_rate": "99.94%",
            "security": "Defense Secure Fiber"
        }
    ]
    return [{**system, **SIMULATION_TAG} for system in systems]

@router.get("/messages")
def get_message_ledger(db: Session = Depends(get_db)):
    """
    Returns the local message ledger (most recent 50). Acknowledgements are simulated; round-trip
    time is the stored ack timestamp minus the creation timestamp (null if never acknowledged).
    """
    messages = db.query(ConnectedMessage).order_by(ConnectedMessage.created_at.desc()).limit(50).all()
    output = []
    for msg in messages:
        payload_data = {}
        try:
            payload_data = json.loads(msg.payload)
        except:
            payload_data = {"raw": msg.payload}

        output.append({
            "id": msg.id,
            "incident_id": msg.incident_id,
            "destination_system": msg.destination_system,
            "status": msg.status,
            "payload": payload_data,
            "created_at": msg.created_at.isoformat(),
            "ack_received_at": msg.ack_received_at.isoformat() if msg.ack_received_at else None,
            "round_trip_ms": (
                round((msg.ack_received_at - msg.created_at).total_seconds() * 1000.0, 1)
                if msg.ack_received_at and msg.created_at else None
            ),
            **({"simulated": False, "mode": f"loopback_receiver_{payload_data.get('transport')}"}
               if payload_data.get("transport") else SIMULATION_TAG),
        })
    return output

@router.post("/ping")
def ping_system(req: PingRequest):
    """
    Simulated handshake: always acknowledges with a fixed latency. No packet leaves this process.
    """
    return {
        "destination_system": req.destination_system,
        "status": "ACKNOWLEDGED",
        "latency_ms": 24.8,
        "handshake_hash": uuid.uuid4().hex[:16],
        "timestamp": datetime.datetime.utcnow().isoformat(),
        **SIMULATION_TAG,
    }

@router.post("/receiver/{system_id}")
def receiver(system_id: str, payload: dict):
    """Loopback receiving system: validates and acknowledges a dispatch. Stands in for the downstream system."""
    try:
        return dispatch.receive(system_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/dispatch")
def manual_dispatch(req: ManualDispatchRequest, db: Session = Depends(get_db),
                    officer: User = Depends(require_roles(DISPATCHERS))):
    """
    Delivers a dispatch to the receiver (loopback) and records the measured acknowledgement and round trip.
    Nothing reaches an external military system.
    """
    actor = officer.officer_name or officer.email
    msg = dispatch.deliver(db, req.incident_id, req.destination_system, {
        "incident_id": req.incident_id,
        "dispatched_by": actor,
        "summary": req.payload_summary,
        "protocol": "NATO-STANAG-5516 / Link-16 (label only)",
        "timestamp": datetime.datetime.utcnow().isoformat(),
    })
    append_audit_entry(
        db,
        user_identity=actor,
        action="CONNECTED_SYSTEM_DISPATCH_TRANSMITTED",
        resource_type="ConnectedMessage",
        resource_id=msg.id,
        details=f"Dispatched message {msg.id} to {req.destination_system} for Incident {req.incident_id}: {msg.status}.",
    )
    db.commit()
    body = json.loads(msg.payload)
    return {
        "success": msg.status == "acknowledged",
        "message_id": msg.id,
        "destination_system": req.destination_system,
        "status": msg.status,
        "ack": body.get("ack"),
        "error": body.get("error"),
        "transport": body.get("transport"),
        "ack_received_at": msg.ack_received_at.isoformat() if msg.ack_received_at else None,
        "round_trip_latency_ms": body.get("rtt_ms"),
        "simulated": False,
        "mode": f"loopback_receiver_{body.get('transport')}",
    }
