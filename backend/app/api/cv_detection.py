import base64
import binascii
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.services import fusion, model_loader, persistence, saliency, vigil_detector
from app.services.threat_engine import ThreatPolicyEngine

router = APIRouter(prefix="/cv", tags=["Computer Vision & Drone Detection"])

DEFAULT_LOCATION_ID = "LOC-NORTH-01"
CAPABILITY_NOTE = (
    "Vigil is trained on VisDrone (aerial imagery). Detections are only validated for overhead/aerial "
    "views; ground-level, thermal and maritime feeds are not validated."
)

# Static feed registry (descriptive metadata, not live telemetry).
_FEEDS: List[Dict[str, Any]] = [
    {
        "id": "CAM-NORTH-04", "name": "Perimeter Optical Checkpoint Alpha", "type": "Optical 4K PTZ",
        "location": "LOC-NORTH-01 (Northern Command)", "location_id": "LOC-NORTH-01",
        "lat": 34.0837, "lng": 74.7973, "resolution": "3840x2160 @ 60 FPS", "fov_deg": 90,
        "zoom": "24x Optical", "thermal_capable": True, "tripwire_armed": True, "status": "STREAMING",
        "view": "ground",
    },
    {
        "id": "UAV-FALCON-02", "name": "UAV Falcon-02 Aerial Recon", "type": "Autonomous Drone EO/IR Gimbal",
        "location": "LOC-NORTH-01 (Patrol Vector Bravo)", "location_id": "LOC-NORTH-01",
        "lat": 34.0920, "lng": 74.8100, "resolution": "1920x1080 @ 60 FPS", "fov_deg": 120,
        "altitude_m": 420, "battery_pct": 84, "thermal_capable": True, "tripwire_armed": True,
        "status": "STREAMING", "view": "aerial",
    },
    {
        "id": "THM-NORTH-03", "name": "Long-Range FLIR Thermal Sentry", "type": "Cooled InSb MWIR Thermal Camera",
        "location": "LOC-NORTH-01 (Ridge Sentry)", "location_id": "LOC-NORTH-01",
        "lat": 34.0750, "lng": 74.7890, "resolution": "1280x1024 @ 60 FPS", "fov_deg": 45,
        "spectral_band": "3.0 - 5.0 um", "thermal_capable": True, "tripwire_armed": True,
        "status": "STREAMING", "view": "thermal",
    },
    {
        "id": "CAM-WEST-01", "name": "Naval Harbor Barrier Surveillance", "type": "Maritime Long-Range Optical",
        "location": "LOC-WEST-02 (Western Naval Command)", "location_id": "LOC-WEST-02",
        "lat": 18.9220, "lng": 72.8347, "resolution": "3840x2160 @ 30 FPS", "fov_deg": 75,
        "zoom": "36x Optical", "thermal_capable": False, "tripwire_armed": False, "status": "STREAMING",
        "view": "maritime",
    },
]
_FEED_LOCATIONS = {f["id"]: f["location_id"] for f in _FEEDS}


# --------------------------------------------------------------------------- request models

class DetectOptions(BaseModel):
    feed_id: str = Field("UPLOAD", min_length=1, max_length=64)
    tripwire_armed: bool = True
    zone_polygon: Optional[List[List[float]]] = Field(
        None, description="Restricted zone as normalized [[x, y], ...] (>= 3 points)"
    )
    conf_threshold: float = Field(vigil_detector.DEFAULT_CONF_THRESHOLD, ge=0.0, le=1.0)

    @field_validator("zone_polygon")
    @classmethod
    def _check_polygon(cls, v: Optional[List[List[float]]]) -> Optional[List[List[float]]]:
        if v is None:
            return v
        if len(v) < 3:
            raise ValueError("zone_polygon needs at least 3 points")
        for pt in v:
            if len(pt) != 2 or not all(0.0 <= c <= 1.0 for c in pt):
                raise ValueError("zone_polygon points must be [x, y] normalized to [0, 1]")
        return v


class DetectJSONRequest(DetectOptions):
    image_b64: str = Field(..., min_length=1, description="Base64 image (optionally a data: URL)")


class TriggerIncidentRequest(BaseModel):
    feed_id: str
    threat_level: Optional[Literal["L1", "L2", "L3", "L4", "L5"]] = Field(
        None, description="If omitted, derived from detections_count"
    )
    detection_summary: Optional[str] = None
    confidence: Optional[float] = Field(
        None, ge=0.0, le=100.0, description="Percent (0-100), e.g. confidence_pct from /cv/detect"
    )
    detections_count: Optional[int] = Field(None, ge=0, description="Number of detections driving the alert")
    officer_email: Optional[str] = None
    source: Literal["operational", "demo"] = Field(
        "operational", description="'demo' incidents are hidden from the default incident list"
    )


_DETECT_OPENAPI = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "feed_id": {"type": "string", "default": "UPLOAD"},
                        "tripwire_armed": {"type": "boolean", "default": True},
                        "conf_threshold": {"type": "number", "minimum": 0, "maximum": 1,
                                           "default": vigil_detector.DEFAULT_CONF_THRESHOLD},
                        "zone_polygon": {"type": "string", "description": "JSON-encoded [[x, y], ...]"},
                    },
                }
            },
            "application/json": {"schema": DetectJSONRequest.model_json_schema()},
        },
    }
}


# --------------------------------------------------------------------------- helpers

def _validation_error(exc: ValidationError) -> HTTPException:
    return HTTPException(status_code=422, detail=jsonable_encoder(exc.errors(include_url=False, include_context=False)))


async def _parse_detect_request(request: Request) -> tuple:
    """Return (image_bytes, DetectOptions) from a multipart or JSON request."""
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    try:
        if ctype == "multipart/form-data":
            async with request.form() as form:  # closes the spooled upload temp files on exit
                upload = form.get("file")
                if upload is None or not hasattr(upload, "read"):
                    raise HTTPException(status_code=422, detail="multipart field 'file' (image) is required")
                image = await upload.read(vigil_detector.MAX_IMAGE_BYTES + 1)
                fields: Dict[str, Any] = {
                    k: form[k] for k in ("feed_id", "tripwire_armed", "conf_threshold") if k in form
                }
                if "zone_polygon" in form:
                    try:
                        fields["zone_polygon"] = json.loads(form["zone_polygon"])
                    except (ValueError, TypeError):
                        raise HTTPException(status_code=422, detail="zone_polygon must be a JSON array of [x, y] points")
            return image, DetectOptions(**fields)
        if ctype == "application/json":
            try:
                payload = await request.json()
            except ValueError:
                raise HTTPException(status_code=422, detail="request body is not valid JSON")
            body = DetectJSONRequest.model_validate(payload)
            b64 = body.image_b64
            if b64.startswith("data:"):
                b64 = b64.split(",", 1)[-1]
            try:
                image = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                raise HTTPException(status_code=400, detail="image_b64 is not valid base64")
            return image, body
    except ValidationError as exc:
        raise _validation_error(exc)
    raise HTTPException(status_code=415, detail="Content-Type must be multipart/form-data or application/json")


def _model_status_payload() -> Dict[str, Any]:
    return {"model": model_loader.get_model_status(), "detector": vigil_detector.get_detector_info()}


# --------------------------------------------------------------------------- routes

@router.get("/status")
def get_cv_status():
    """
    Live model-loader and ONNX detector state. Never triggers a model download or load.
    """
    return _model_status_payload()


@router.get("/feeds")
def get_tactical_feeds():
    """
    Static feed registry (descriptive metadata, not live telemetry), annotated with the assigned
    model (`HF_MODEL_REPO`) and whether it is valid for the feed's view. Vigil is aerial-only.
    """
    return [
        {
            **{k: v for k, v in feed.items() if k != "location_id"},
            "model_assigned": settings.HF_MODEL_REPO,
            "model_capability": "aerial-only",
            "detector_applicable": feed["view"] == "aerial",
            "capability_note": CAPABILITY_NOTE,
            "metadata_source": "static_registry",
        }
        for feed in _FEEDS
    ]


@router.post("/detect", openapi_extra=_DETECT_OPENAPI)
async def run_detection(request: Request):
    """
    Runs real Vigil ONNX inference on one image frame.

    Accepts EITHER `multipart/form-data` (`file`, `feed_id`, `tripwire_armed`, `conf_threshold`,
    optional `zone_polygon` JSON string) OR a JSON body
    `{"image_b64", "feed_id", "tripwire_armed", "zone_polygon", "conf_threshold"}`.
    Undecodable images return 400, invalid parameters 422, unavailable model 503. There is no
    synthetic fallback.
    """
    image, opts = await _parse_detect_request(request)
    try:
        result = await run_in_threadpool(
            vigil_detector.detect_image_bytes,
            image,
            feed_id=opts.feed_id,
            tripwire_armed=opts.tripwire_armed,
            zone_polygon=opts.zone_polygon,
            conf_threshold=opts.conf_threshold,
        )
    except vigil_detector.InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except model_loader.ModelLoadError:
        raise HTTPException(status_code=503, detail="Vigil model unavailable; see GET /api/model")
    breach = bool(result.get("tripwire", {}).get("breach"))
    result["persistence"] = persistence.observe(opts.feed_id, breach)
    conf = (result.get("confidence_pct") or 0.0) / 100.0
    n = int(result.get("detections_count") or 0)
    fusion.publish_reading("vision", opts.feed_id, _FEED_LOCATIONS.get(opts.feed_id, DEFAULT_LOCATION_ID), {
        "label": f"{n} object(s)" + (" in zone" if breach else ""),
        "present": n > 0,
        "confidence": conf if n else 0.9,
        "threat_score": round(min(1.0, conf * (1.0 if breach else 0.7)), 3) if n else 0.0,
    })
    return result


@router.post("/saliency")
async def detection_saliency(request: Request):
    """Occlusion saliency: re-runs the real detector with each grid cell greyed out (17 runs at 4x4)."""
    image, _ = await _parse_detect_request(request)
    try:
        return await run_in_threadpool(saliency.occlusion_map, image)
    except vigil_detector.InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except model_loader.ModelLoadError:
        raise HTTPException(status_code=503, detail="Vigil model unavailable; see GET /api/model")


@router.post("/trigger-incident")
def trigger_incident_from_cv(req: TriggerIncidentRequest, db: Session = Depends(get_db)):
    """
    Converts a computer-vision alert into a VIGILANCE incident via the 5-tier Threat Policy Engine.

    `confidence` (percent) is used as supplied; if omitted the alert is treated as unverified and
    routed to `fallback_held` (never auto-dispatched). `threat_level` is used as supplied or derived
    from `detections_count` (all counted as in-zone detections); an L3+ alert with zero detections
    is rejected.
    """
    if req.threat_level is None:
        if req.detections_count is None:
            raise HTTPException(status_code=422, detail="threat_level or detections_count is required")
        threat_level, level_source = vigil_detector.threat_level_for_counts(req.detections_count), "derived_from_detections_count"
    else:
        threat_level, level_source = req.threat_level, "client"
    if req.detections_count == 0 and threat_level in ("L3", "L4", "L5"):
        raise HTTPException(status_code=422, detail=f"{threat_level} alert is inconsistent with detections_count=0")

    confidence_supplied = req.confidence is not None
    confidence = req.confidence if confidence_supplied else 0.0
    count_txt = f"{req.detections_count} detection(s)" if req.detections_count is not None else "detection(s)"
    summary = req.detection_summary or f"{count_txt} on feed {req.feed_id}"
    description = (
        f"{settings.HF_MODEL_REPO} (ONNX) alert on feed {req.feed_id}: {count_txt}, level {threat_level} "
        f"({level_source}). "
        + ("" if confidence_supplied else "No confidence was supplied; held for human review.")
    ).strip()

    incident = ThreatPolicyEngine.evaluate_and_route(
        db=db,
        threat_level=threat_level,
        confidence=confidence,
        location_id=_FEED_LOCATIONS.get(req.feed_id, DEFAULT_LOCATION_ID),
        summary=f"Automated Vigil Detection: {summary}",
        description=description,
        sensors_contributing=[req.feed_id],
        source=req.source,
    )

    return {
        "success": True,
        "incident_id": incident.id,
        "source": incident.source,
        "threat_level": incident.threat_level,
        "threat_level_source": level_source,
        "confidence": incident.confidence,
        "confidence_source": "client" if confidence_supplied else "unspecified_held_for_review",
        "detections_count": req.detections_count,
        "workflow_status": incident.workflow_status,
        "authorization_status": incident.authorization_status,
        "message": f"Incident {incident.id} generated and routed into {incident.workflow_status} queue."
    }
