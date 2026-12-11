"""Sensor registry, sensor agents, the event bus and the fusion engine."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.roles import SENSOR_EDITORS
from app.models.entities import Location, Sensor, User
from app.services import fusion
from app.services.agents import acoustic, ground, radar
from app.services.audit_chain import append_audit_entry
from app.services.bus import bus

router = APIRouter(tags=["Sensors, Agents & Fusion"])
MODALITY_BY_TYPE = {"cctv": "vision", "thermal": "vision", "radar": "radar", "acoustic": "acoustic", "ground": "ground"}


def _sensor_out(s: Sensor) -> Dict[str, Any]:
    return {
        "id": s.id, "name": s.name, "sensor_type": s.sensor_type, "modality": s.modality or MODALITY_BY_TYPE.get(s.sensor_type, "vision"),
        "location_id": s.location_id, "status": s.status, "data_quality": s.data_quality,
        "lat": s.lat, "lng": s.lng, "last_heartbeat": s.last_heartbeat.isoformat() if s.last_heartbeat else None,
    }


def _sensor(db: Session, sensor_id: str, modality: str) -> Sensor:
    s = db.query(Sensor).filter(Sensor.id == sensor_id).first()
    if not s:
        raise HTTPException(404, f"Unknown sensor {sensor_id}")
    if (s.modality or MODALITY_BY_TYPE.get(s.sensor_type)) != modality:
        raise HTTPException(422, f"{sensor_id} is not a {modality} sensor")
    if s.status == "offline":
        raise HTTPException(409, f"{sensor_id} is offline")
    return s


# ------------------------------------------------------------------ registry

@router.get("/sensors")
def list_sensors(db: Session = Depends(get_db)):
    return [_sensor_out(s) for s in db.query(Sensor).order_by(Sensor.id).all()]


class SensorPatch(BaseModel):
    name: Optional[str] = None
    status: Optional[str] = Field(None, pattern="^(online|degraded|offline|calibrating)$")
    data_quality: Optional[float] = Field(None, ge=0, le=100)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)


@router.patch("/sensors/{sensor_id}")
def update_sensor(sensor_id: str, patch: SensorPatch, db: Session = Depends(get_db),
                  officer: User = Depends(require_roles(SENSOR_EDITORS))):
    s = db.query(Sensor).filter(Sensor.id == sensor_id).first()
    if not s:
        raise HTTPException(404, f"Unknown sensor {sensor_id}")
    changes = patch.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(s, k, v)
    append_audit_entry(db, user_identity=officer.officer_name or officer.email, action="SENSOR_UPDATED",
                       resource_type="Sensor", resource_id=s.id, details=f"Changed {changes}")
    db.commit()
    return _sensor_out(s)


# ------------------------------------------------------------------ agents

@router.post("/agents/acoustic")
async def run_acoustic(file: UploadFile = File(...), sensor_id: str = Form("ACS-EAST-01"), db: Session = Depends(get_db)):
    s = _sensor(db, sensor_id, "acoustic")
    data = await file.read()
    try:
        result = await run_in_threadpool(acoustic.agent.classify, data)
    except acoustic.AudioError as exc:
        raise HTTPException(400, str(exc))
    result["event"] = fusion.publish_reading("acoustic", s.id, s.location_id, result)
    return result


class RadarRequest(BaseModel):
    sensor_id: str = "RAD-NORTH-02"
    scenario: str = "walker"
    seed: int = 7


@router.post("/agents/radar")
def run_radar(req: RadarRequest, db: Session = Depends(get_db)):
    s = _sensor(db, req.sensor_id, "radar")
    try:
        result = radar.detect(req.scenario, seed=req.seed)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    result["event"] = fusion.publish_reading("radar", s.id, s.location_id, result)
    return result


class GroundRequest(BaseModel):
    sensor_id: str = "GND-NORTH-05"
    dataset: str = "other-9"
    start: int = Field(0, ge=0)
    length: int = Field(300, ge=10, le=2000)


@router.post("/agents/ground")
def run_ground(req: GroundRequest, db: Session = Depends(get_db)):
    s = _sensor(db, req.sensor_id, "ground")
    try:
        result = ground.agent.run(req.dataset, req.start, req.length)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    result["event"] = fusion.publish_reading("ground", s.id, s.location_id, result)
    return result


@router.get("/agents")
def agent_catalog():
    return {
        "vision": {"model": "Vigil YOLO11s (ONNX, SHA-pinned)", "input": "images / sampled frames", "endpoint": "/api/cv/detect"},
        "acoustic": {"model": f"{acoustic.REPO} (pretrained, int8 ONNX)", "input": "WAV upload", "endpoint": "/api/agents/acoustic"},
        "radar": {"model": "2-D CA-CFAR (classical, no training)", "input": "synthesised range-Doppler map",
                  "scenarios": sorted(radar.SCENARIOS), "endpoint": "/api/agents/radar"},
        "ground": {"model": "Hotelling T-squared SPC (calibrated, no training)", "input": "SKAB public dataset replay",
                   "datasets": sorted(ground.DATASETS), "endpoint": "/api/agents/ground"},
    }


# ------------------------------------------------------------------ bus + fusion

@router.get("/bus/events")
def bus_events(since: int = 0, limit: int = 100):
    return bus.since(since, min(limit, 500))


@router.get("/fusion/{location_id}")
def fusion_state(location_id: str):
    return fusion.engine.assess(location_id)


class CommitRequest(BaseModel):
    source: str = Field("demo", pattern="^(demo|operational)$")


@router.post("/fusion/{location_id}/commit")
def fusion_commit(location_id: str, req: CommitRequest, db: Session = Depends(get_db)):
    if not db.query(Location).filter(Location.id == location_id).first():
        raise HTTPException(404, f"Unknown location {location_id}")
    try:
        incident, assessment = fusion.engine.commit(db, location_id, req.source)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"incident_id": incident.id, "threat_level": incident.threat_level, "workflow_status": incident.workflow_status,
            "sensor_disagreement": incident.sensor_disagreement, "assessment": assessment}


@router.delete("/fusion/{location_id}")
def fusion_clear(location_id: str):
    fusion.engine.clear(location_id)
    return {"cleared": location_id}
