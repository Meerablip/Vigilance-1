import datetime
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import init_db, SessionLocal, engine, get_db
from app.models.entities import Location, Sensor, Incident, User, AuditLog
from app.api.auth import router as auth_router
from app.api.incidents import router as incidents_router
from app.api.authorization import router as auth_queue_router
from app.api.cv_detection import router as cv_router
from app.api.connected_systems import router as connected_systems_router
from app.api.audit import router as audit_router
from app.api.copilot import router as copilot_router
from app.api.sensing import router as sensing_router
from app.api.analytics import router as analytics_router
from app.services import model_loader, vigil_detector
from app.services.audit_chain import QUICK_CHECK_TAIL, verify_audit_chain

_START_MONOTONIC = time.monotonic()


def _repo_root() -> Path:
    """Repo root locally (backend/app/main.py -> parents[2]) and /app inside the Space image."""
    return Path(__file__).resolve().parents[2]


def resolve_reports_dir() -> Optional[Path]:
    """`VIGILANCE_REPORTS_DIR` if set, else `<root>/ml/reports`. None unless it holds at least one *.json (read-only)."""
    configured = os.getenv("VIGILANCE_REPORTS_DIR", "").strip()
    directory = (Path(configured) if configured else _repo_root() / "ml" / "reports").resolve()
    return directory if directory.is_dir() and any(directory.glob("*.json")) else None


def resolve_model_card() -> Optional[Path]:
    """`VIGILANCE_MODEL_CARD` if set, else `<root>/docs/MODEL_CARD.md`. None if the file is absent (read-only)."""
    configured = os.getenv("VIGILANCE_MODEL_CARD", "").strip()
    path = (Path(configured) if configured else _repo_root() / "docs" / "MODEL_CARD.md").resolve()
    return path if path.is_file() else None


def _preload_model_bg() -> None:
    try:
        vigil_detector.preload()
        print("[STARTUP] Background Vigil ONNX preload complete.")
    except Exception as exc:
        print(f"[STARTUP] Background Vigil ONNX preload deferred: {type(exc).__name__}: {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    print("[STARTUP] Initializing database tables...")
    init_db()
    seed_demo_data()
    if os.getenv("VIGIL_PRELOAD_MODEL", "").strip().lower() in ("1", "true"):
        threading.Thread(target=_preload_model_bg, daemon=True, name="vigil-preload").start()
    print("[STARTUP] VIGILANCE Defense Core API is ready and listening.")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# Read-only grounding inputs and process start time for the deterministic Operator Console.
app.state.start_monotonic = _START_MONOTONIC
app.state.reports_dir = resolve_reports_dir()
app.state.model_card_path = resolve_model_card()

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(incidents_router, prefix=settings.API_V1_STR)
app.include_router(auth_queue_router, prefix=settings.API_V1_STR)
app.include_router(cv_router, prefix=settings.API_V1_STR)
app.include_router(connected_systems_router, prefix=settings.API_V1_STR)
app.include_router(audit_router, prefix=settings.API_V1_STR)
app.include_router(copilot_router, prefix=settings.API_V1_STR)
app.include_router(sensing_router, prefix=settings.API_V1_STR)
app.include_router(analytics_router, prefix=settings.API_V1_STR)

def _database_connected() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    """Liveness + honest dependency state. Never triggers a model download or load.

    `audit_chain_valid` re-verifies only the newest QUICK_CHECK_TAIL entries (cheap enough for keep-alive
    probes); GET /api/audit/verify checks the whole chain. It is null when the database is unreachable.
    """
    model = model_loader.get_model_status()
    db_ok = _database_connected()
    return {
        "status": "healthy" if db_ok else "degraded",
        "service": "VIGILANCE Defense Core API",
        "policy_version": settings.POLICY_VERSION,
        "database": engine.dialect.name,
        "database_connected": db_ok,
        "uptime_s": round(time.monotonic() - _START_MONOTONIC, 2),
        "audit_chain_valid": verify_audit_chain(db, tail=QUICK_CHECK_TAIL)["valid"] if db_ok else None,
        "model_loaded": model["loaded"],
        "model_repo": settings.HF_MODEL_REPO,
        "model_sha256_prefix": model["sha256_prefix"],
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }


@app.get("/api/model")
def model_info():
    """Model metadata, sha256 verification and calibration state (no load is triggered)."""
    return {**model_loader.get_model_status(), "detector": vigil_detector.get_detector_info()}

SENSOR_SEED = [
    ("CAM-NORTH-04", "Perimeter Optical + Thermal Recon CAM-04", "cctv", "vision", "LOC-NORTH-01", 34.0890, 74.8040, 98.8),
    ("RAD-NORTH-02", "Ground Doppler Pulse Radar GS-02", "radar", "radar", "LOC-NORTH-01", 34.0795, 74.7905, 99.2),
    ("ACS-NORTH-06", "Acoustic Tripwire Array #6", "acoustic", "acoustic", "LOC-NORTH-01", 34.0862, 74.7860, 96.4),
    ("GND-NORTH-05", "Ground Pump-Station Telemetry (SKAB replay)", "ground", "ground", "LOC-NORTH-01", 34.0812, 74.8065, 95.0),
    ("CAM-WEST-01", "Harbor Boundary CCTV Tower 1", "cctv", "vision", "LOC-WEST-02", 18.9220, 72.8347, 97.5),
    ("RAD-WEST-01", "Coastal Surface Radar System 1", "radar", "radar", "LOC-WEST-02", 18.9165, 72.8290, 99.0),
    ("ACS-EAST-01", "Acoustic Tripwire Array #7", "acoustic", "acoustic", "LOC-EAST-03", 27.3314, 88.6138, 96.0),
]


def seed_demo_data():
    db = SessionLocal()
    try:
        # 1. Seed Strategic Indian Locations if empty
        if db.query(Location).count() == 0:
            locations = [
                Location(id="LOC-NORTH-01", name="Northern Frontier Outpost Alpha", location_type="Perimeter Outpost", region="Northern Command", lat=34.0837, lng=74.7973, status="Armed"),
                Location(id="LOC-WEST-02", name="Western Maritime Corridor Naval Base", location_type="Naval Perimeter", region="Western Command", lat=18.9220, lng=72.8347, status="Armed"),
                Location(id="LOC-EAST-03", name="Eastern Line Tactical Forward Base", location_type="Forward Command", region="Eastern Command", lat=27.3314, lng=88.6138, status="Armed"),
                Location(id="LOC-CENTRAL-04", name="Central Strategic Defense Depot", location_type="Strategic Depot", region="Central Command", lat=28.6139, lng=77.2090, status="Armed")
            ]
            db.add_all(locations)
            db.commit()
            print("[SEED] Strategic Indian Defense locations populated in Neon DB.")

        # 2. Seed surveillance sensors (upsert by id; backfills coordinates and modality on older databases)
        for sid, name, stype, modality, loc, lat, lng, quality in SENSOR_SEED:
            row = db.query(Sensor).filter(Sensor.id == sid).first()
            if row is None:
                db.add(Sensor(id=sid, name=name, sensor_type=stype, modality=modality, location_id=loc,
                              status="online", data_quality=quality, lat=lat, lng=lng))
            elif row.lat is None or row.modality is None:
                row.lat, row.lng, row.modality = lat, lng, modality
        db.commit()

        # 3. Seed Initial Incidents representing L1-L5
        if db.query(Incident).count() == 0:
            incidents = [
                Incident(
                    id="INC-2026-9041",
                    threat_level="L4",
                    confidence=91.4,
                    uncertainty_score=8.6,
                    location_id="LOC-NORTH-01",
                    summary="Unidentified Heavy Vehicle & Multi-Person Movement Near Zone B",
                    description="Optical sensor CAM-NORTH-04 and Radar GS-RAD-02 detected correlated movements crossing perimeter Zone B. Requires Commander Authorization.",
                    sensors_contributing='["CAM-NORTH-04", "RAD-NORTH-02"]',
                    workflow_status="pending_authorization",
                    authorization_status="pending",
                    communication_status="queued",
                    decision_reason="Policy VIGILANCE-DEMO-2.4: L4 high severity breach alert held for Chief Commander sign-off."
                ),
                Incident(
                    id="INC-2026-9039",
                    threat_level="L3",
                    confidence=84.2,
                    uncertainty_score=15.8,
                    location_id="LOC-WEST-02",
                    summary="Perimeter Proximity Thermal Signature Spike",
                    description="Thermal anomaly detected outside standard patrol schedule.",
                    sensors_contributing='["CAM-WEST-01"]',
                    workflow_status="pending_authorization",
                    authorization_status="pending",
                    communication_status="queued",
                    decision_reason="Policy VIGILANCE-DEMO-2.4: L3 requires supervisory verification."
                ),
                Incident(
                    id="INC-2026-9037",
                    threat_level="L2",
                    confidence=96.1,
                    uncertainty_score=3.9,
                    location_id="LOC-EAST-03",
                    summary="Routine Transport Convoy Checkpoint Verification",
                    description="Scheduled military supply convoy cross-referenced with flight/transport manifests.",
                    sensors_contributing='["ACS-EAST-01"]',
                    workflow_status="automated_dispatched",
                    authorization_status="not_required",
                    communication_status="acknowledged",
                    decision_reason="Policy VIGILANCE-DEMO-2.4: L2 Guarded autonomously verified and communicated to Joint Ops."
                ),
                Incident(
                    id="INC-2026-9032",
                    threat_level="L1",
                    confidence=98.5,
                    uncertainty_score=1.5,
                    location_id="LOC-CENTRAL-04",
                    summary="Perimeter Sensor Telemetry Routine Sweep",
                    description="Normal background baseline reading.",
                    sensors_contributing='["RAD-WEST-01"]',
                    workflow_status="automated_dispatched",
                    authorization_status="not_required",
                    communication_status="acknowledged",
                    decision_reason="Policy VIGILANCE-DEMO-2.4: Routine L1 observation auto-archived."
                ),
                Incident(
                    id="INC-2026-9029",
                    threat_level="L5",
                    confidence=93.8,
                    uncertainty_score=6.2,
                    location_id="LOC-NORTH-01",
                    summary="High Security Vault Perimeter Geofence Disruption",
                    description="Multiple cross-sensor acoustic and optical tripwire disruptions. Highest severity alert.",
                    sensors_contributing='["CAM-NORTH-04", "RAD-NORTH-02"]',
                    workflow_status="pending_authorization",
                    authorization_status="pending",
                    communication_status="queued",
                    decision_reason="Policy VIGILANCE-DEMO-2.4: L5 Critical requires immediate dual-officer authorization."
                )
            ]
            db.add_all(incidents)
            db.commit()
            print("[SEED] 5-Level incident seed records populated in Neon DB.")

    finally:
        db.close()

def resolve_frontend_dist() -> Optional[Path]:
    """`FRONTEND_DIST_DIR` if set, else the repo's `frontend/dist`. None if no built index.html."""
    configured = os.getenv("FRONTEND_DIST_DIR", "").strip()
    dist = Path(configured) if configured else Path(__file__).resolve().parents[2] / "frontend" / "dist"
    return dist.resolve() if (dist / "index.html").is_file() else None


def mount_frontend(target: FastAPI, dist: Optional[Path]) -> bool:
    """Serve built static assets plus an SPA fallback. Call AFTER every /api route is registered."""
    if dist is None:
        return False
    if (dist / "assets").is_dir():
        target.mount("/assets", StaticFiles(directory=dist / "assets"), name="spa-assets")

    @target.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / full_path).resolve()
        if candidate.is_file() and dist in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")

    return True


mount_frontend(app, resolve_frontend_dist())
