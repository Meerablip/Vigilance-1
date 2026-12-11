"""End-to-end API tests: real ONNX inference via TestClient (no mocked CV), incident routing, wiring."""
import base64
import hashlib
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.main import mount_frontend, resolve_frontend_dist
from app.models.entities import AuthorizationRecord, Incident
from app.services import vigil_detector as vd

LEVELS = {"L1", "L2", "L3", "L4", "L5"}
FULL_FRAME = [[0, 0], [1, 0], [1, 1], [0, 1]]
LEFT_HALF = [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]


def _multipart(client, image, **fields):
    data = {k: (json.dumps(v) if isinstance(v, (bool, list)) else str(v)) for k, v in fields.items()}
    return client.post("/api/cv/detect", files={"file": ("frame.jpg", image, "image/jpeg")}, data=data)


def _json(client, image, **fields):
    return client.post("/api/cv/detect", json={"image_b64": base64.b64encode(image).decode(), **fields})


def _onnx_sha() -> str:
    return hashlib.sha256(Path(os.environ["VIGIL_ONNX_PATH"]).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def warm(client, sample_image_bytes):
    r = _multipart(client, sample_image_bytes, feed_id="UAV-FALCON-02")
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------------- /api/cv/detect

def test_detect_multipart_runs_real_inference(client, sample_image_bytes):
    r = _multipart(client, sample_image_bytes, feed_id="UAV-FALCON-02", tripwire_armed=True, conf_threshold=0.25)
    assert r.status_code == 200, r.text
    body = r.json()
    h, w = cv2.imdecode(np.frombuffer(sample_image_bytes, np.uint8), cv2.IMREAD_COLOR).shape[:2]
    assert body["feed_id"] == "UAV-FALCON-02" and body["image"] == {"width": w, "height": h}
    assert body["input_hw"] == client.get("/api/cv/status").json()["detector"]["input_hw"]
    assert body["latency_ms"] > 0 and 0 < body["inference_ms"] <= body["latency_ms"]
    assert body["model"]["repo"] == settings.HF_MODEL_REPO and body["model"]["sha256_prefix"] == _onnx_sha()[:12]
    assert body["threat_level"] in LEVELS
    assert body["tripwire"] == {"armed": True, "zone_defined": False, "breach": False, "breach_count": 0}

    dets = body["detections"]
    assert body["detections_count"] == len(dets) >= 1
    assert [d["confidence"] for d in dets] == sorted((d["confidence"] for d in dets), reverse=True)
    for d in dets:
        x1, y1, x2, y2 = d["bbox"]
        assert 0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0
        assert d["class_name"] == vd.CLASS_NAMES[d["class_id"]]
        assert 0.25 <= d["raw_confidence"] <= 1.0 and 0.0 <= d["confidence"] <= 1.0
        assert d["in_zone"] is None


def test_detect_latency_is_measured_not_constant(client, sample_image_bytes):
    values = {_multipart(client, sample_image_bytes).json()["latency_ms"] for _ in range(3)}
    assert len(values) > 1


def test_detect_base64_json_matches_multipart(client, sample_image_bytes):
    multipart = _multipart(client, sample_image_bytes, feed_id="CAM-X").json()
    as_json = _json(client, sample_image_bytes, feed_id="CAM-X", tripwire_armed=True, conf_threshold=0.25)
    assert as_json.status_code == 200, as_json.text
    assert as_json.json()["detections"] == multipart["detections"]
    data_url = _json(client, sample_image_bytes).json()  # also accepts a data: URL prefix
    prefixed = client.post("/api/cv/detect", json={"image_b64": "data:image/jpeg;base64," + base64.b64encode(sample_image_bytes).decode()})
    assert prefixed.status_code == 200 and prefixed.json()["detections"] == data_url["detections"]


def test_detect_conf_threshold_filters_on_raw_score(client, sample_image_bytes):
    low = _multipart(client, sample_image_bytes, conf_threshold=0.25).json()
    high = _multipart(client, sample_image_bytes, conf_threshold=0.9).json()
    assert high["detections_count"] < low["detections_count"]
    assert all(d["raw_confidence"] >= 0.9 for d in high["detections"])


def test_detect_zone_polygon_json_and_multipart(client, sample_image_bytes):
    for resp in (_json(client, sample_image_bytes, zone_polygon=FULL_FRAME),
                 _multipart(client, sample_image_bytes, zone_polygon=FULL_FRAME)):
        body = resp.json()
        assert resp.status_code == 200 and body["tripwire"]["zone_defined"] is True
        assert all(d["in_zone"] is True for d in body["detections"])
        assert body["tripwire"]["breach"] is True and body["tripwire"]["breach_count"] == body["detections_count"]


def test_detect_partial_zone_matches_geometry_helper(client, sample_image_bytes):
    body = _json(client, sample_image_bytes, zone_polygon=LEFT_HALF).json()
    for d in body["detections"]:
        assert d["in_zone"] == vd.box_in_polygon(d["bbox"], LEFT_HALF)
    assert body["tripwire"]["breach_count"] == sum(d["in_zone"] for d in body["detections"])


def test_detect_disarmed_tripwire_never_reports_breach(client, sample_image_bytes):
    body = _json(client, sample_image_bytes, tripwire_armed=False, zone_polygon=FULL_FRAME).json()
    assert body["tripwire"]["breach"] is False and body["tripwire"]["breach_count"] == 0
    assert body["threat_level"] in {"L1", "L2"}


# ----------------------------------------------------------------------------- invalid input: no mock fallback

def _assert_rejected(resp, status):
    assert resp.status_code == status, resp.text
    assert "detections" not in resp.json()


def test_detect_rejects_undecodable_images_with_400(client, sample_image_bytes):
    _assert_rejected(_multipart(client, b"definitely not an image"), 400)
    _assert_rejected(_multipart(client, b""), 400)
    _assert_rejected(_multipart(client, sample_image_bytes[:200]), 400)  # truncated JPEG header
    _assert_rejected(client.post("/api/cv/detect", json={"image_b64": base64.b64encode(b"hello world").decode()}), 400)
    _assert_rejected(client.post("/api/cv/detect", json={"image_b64": "***not base64***"}), 400)


def test_detect_rejects_invalid_parameters_with_422(client, sample_image_bytes):
    b64 = base64.b64encode(sample_image_bytes).decode()
    bad_bodies = [
        {"feed_id": "CAM", "tripwire_armed": True},                              # legacy payload: no image
        {"image_b64": b64, "conf_threshold": 2},
        {"image_b64": b64, "zone_polygon": [[0, 0], [1, 1]]},                     # < 3 points
        {"image_b64": b64, "zone_polygon": [[0, 0], [1, 0], [5, 5]]},             # outside [0, 1]
        {"image_b64": b64, "tripwire_armed": "maybe"},
    ]
    for body in bad_bodies:
        _assert_rejected(client.post("/api/cv/detect", json=body), 422)
    _assert_rejected(client.post("/api/cv/detect", content=b"{oops", headers={"content-type": "application/json"}), 422)
    _assert_rejected(client.post("/api/cv/detect", data={"feed_id": "x"}, files={"other": ("a.txt", b"x", "text/plain")}), 422)
    _assert_rejected(_multipart(client, sample_image_bytes, conf_threshold="abc"), 422)
    _assert_rejected(_multipart(client, sample_image_bytes, zone_polygon="not-json"), 422)


def test_detect_rejects_unsupported_content_type(client):
    _assert_rejected(client.post("/api/cv/detect", content=b"raw", headers={"content-type": "text/plain"}), 415)


# ----------------------------------------------------------------------------- status / model / health / feeds

def test_cv_status_reports_live_loader_and_detector(client, warm):
    body = client.get("/api/cv/status").json()
    assert body["model"]["loaded"] is True and body["model"]["repo"] == settings.HF_MODEL_REPO
    det = body["detector"]
    assert det["engine"] == "onnxruntime" and det["providers"] == ["CPUExecutionProvider"]
    assert det["session_loaded"] is True and det["capability"] == "aerial-only"
    assert det["intra_op_num_threads"] == int(os.getenv("ORT_NUM_THREADS", "2"))
    assert det["input_hw"] == warm["input_hw"] and len(det["classes"]) == 10


def test_model_endpoint_exposes_sha_and_calibration_state(client, warm):
    body = client.get("/api/model").json()
    assert body["loaded"] is True and body["source"] == "local"
    assert body["sha256"] == _onnx_sha() and body["sha256_prefix"] == _onnx_sha()[:12]
    assert body["calibration"] == {"available": False, "method": None, "points": 0}
    assert body["repo"] == settings.HF_MODEL_REPO and body["detector"]["session_loaded"] is True


def test_health_reports_real_dialect_and_model_state(client, warm):
    body = client.get("/api/health").json()
    assert body["status"] == "healthy" and body["database_connected"] is True
    assert body["database"] == engine.dialect.name == "sqlite"
    assert body["model_loaded"] is True and body["model_repo"] == settings.HF_MODEL_REPO
    assert body["model_sha256_prefix"] == _onnx_sha()[:12]


def test_feeds_reflect_vigil_and_honest_capability(client):
    feeds = client.get("/api/cv/feeds").json()
    assert {f["id"] for f in feeds} >= {"CAM-NORTH-04", "UAV-FALCON-02", "THM-NORTH-03", "CAM-WEST-01"}
    for f in feeds:
        assert f["model_assigned"] == settings.HF_MODEL_REPO and f["model_capability"] == "aerial-only"
        assert "location_id" not in f and f["metadata_source"] == "static_registry"
    assert {f["id"] for f in feeds if f["detector_applicable"]} == {"UAV-FALCON-02"}
    assert "keremberke" not in json.dumps(feeds)


# ----------------------------------------------------------------------------- /api/cv/trigger-incident

def _incident(incident_id):
    with SessionLocal() as db:
        inc = db.get(Incident, incident_id)
        role = db.query(AuthorizationRecord.required_role).filter_by(incident_id=incident_id).scalar()
        return inc.confidence, inc.workflow_status, inc.authorization_status, inc.location_id, role


@pytest.mark.parametrize("level,conf,workflow,auth,role", [
    ("L1", 92.0, "automated_dispatched", "not_required", None),
    ("L2", 88.8, "automated_dispatched", "not_required", None),
    ("L2", 75.0, "automated_dispatched", "not_required", None),          # boundary: 75 is NOT uncertain
    ("L3", 90.0, "pending_authorization", "pending", "supervisor"),
    ("L4", 80.0, "pending_authorization", "pending", "supervisor"),
    ("L5", 99.0, "pending_authorization", "pending", "administrator"),
    ("L1", 69.9, "fallback_held", "pending", "supervisor"),              # <70% (LOC-NORTH-01 zone) overrides automation
    ("L5", 60.0, "fallback_held", "pending", "supervisor"),
])
def test_trigger_incident_routes_through_policy_engine(client, level, conf, workflow, auth, role):
    r = client.post("/api/cv/trigger-incident", json={
        "feed_id": "UAV-FALCON-02", "threat_level": level, "confidence": conf, "detections_count": 4,
        "detection_summary": "unit-test alert",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow_status"] == workflow and body["authorization_status"] == auth
    assert body["threat_level"] == level and body["confidence"] == conf != 94.2
    assert body["confidence_source"] == "client" and body["threat_level_source"] == "client"
    assert _incident(body["incident_id"]) == (conf, workflow, auth, "LOC-NORTH-01", role)


def test_trigger_incident_derives_location_from_feed(client):
    r = client.post("/api/cv/trigger-incident", json={"feed_id": "CAM-WEST-01", "threat_level": "L1", "confidence": 90})
    assert _incident(r.json()["incident_id"])[3] == "LOC-WEST-02"


def test_trigger_incident_without_confidence_is_held_not_invented(client):
    r = client.post("/api/cv/trigger-incident", json={"feed_id": "UAV-FALCON-02", "threat_level": "L2"})
    body = r.json()
    assert r.status_code == 200 and body["workflow_status"] == "fallback_held"
    assert body["confidence"] == 0.0 and body["confidence_source"] == "unspecified_held_for_review"


@pytest.mark.parametrize("count,level", [(0, "L1"), (1, "L3"), (2, "L3"), (4, "L4"), (7, "L5")])
def test_trigger_incident_derives_level_from_detections_count(client, count, level):
    r = client.post("/api/cv/trigger-incident", json={"feed_id": "UAV-FALCON-02", "detections_count": count, "confidence": 90})
    assert r.status_code == 200, r.text
    assert r.json()["threat_level"] == level and r.json()["threat_level_source"] == "derived_from_detections_count"


@pytest.mark.parametrize("payload", [
    {"feed_id": "F"},                                                              # neither level nor count
    {"feed_id": "F", "threat_level": "L9", "confidence": 90},
    {"feed_id": "F", "threat_level": "L1", "confidence": 150},
    {"feed_id": "F", "threat_level": "L1", "confidence": -1},
    {"feed_id": "F", "threat_level": "L1", "confidence": 90, "detections_count": -2},
    {"feed_id": "F", "threat_level": "L4", "confidence": 90, "detections_count": 0},  # alert with nothing detected
])
def test_trigger_incident_validates_input(client, payload):
    assert client.post("/api/cv/trigger-incident", json=payload).status_code == 422


def test_detect_result_feeds_trigger_incident_without_hardcoded_values(client, sample_image_bytes):
    det = _json(client, sample_image_bytes, feed_id="UAV-FALCON-02", zone_polygon=FULL_FRAME).json()
    r = client.post("/api/cv/trigger-incident", json={
        "feed_id": det["feed_id"], "threat_level": det["threat_level"],
        "confidence": det["confidence_pct"], "detections_count": det["tripwire"]["breach_count"],
    })
    assert r.status_code == 200, r.text
    stored_conf, workflow, *_ = _incident(r.json()["incident_id"])
    assert stored_conf == det["confidence_pct"]
    if det["confidence_pct"] < 75.0:
        assert workflow == "fallback_held"
    else:
        assert workflow in {"automated_dispatched", "pending_authorization"}


# ----------------------------------------------------------------------------- connected systems (simulator labelling)

def test_connected_systems_status_is_simulated_and_dispatch_is_really_acknowledged(client, officer):
    tag = {"simulated": True, "mode": "deterministic_simulator"}
    status = client.get("/api/connected-systems/status").json()
    assert status and all(tag.items() <= row.items() for row in status)
    assert tag.items() <= client.post("/api/connected-systems/ping", json={"destination_system": "SYS-NET-01"}).json().items()

    assert client.post("/api/connected-systems/dispatch", json={
        "incident_id": "INC-2026-9041", "destination_system": "SYS-NET-01", "payload_summary": "test"}).status_code == 401
    sent = client.post("/api/connected-systems/dispatch", json={
        "incident_id": "INC-2026-9041", "destination_system": "SYS-NET-01", "payload_summary": "test"},
        headers=officer("supervisor"))
    body = sent.json()
    assert sent.status_code == 200 and body["status"] == "acknowledged" and body["simulated"] is False
    assert body["ack"]["incident_id"] == "INC-2026-9041" and body["round_trip_latency_ms"] >= 0
    ledger = client.get("/api/connected-systems/messages").json()
    mine = next(m for m in ledger if m["id"] == body["message_id"])
    assert mine["status"] == "acknowledged" and mine["payload"]["transport"] == "in-process"


# ----------------------------------------------------------------------------- SPA mount

@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>SPA-INDEX</html>")
    (root / "assets" / "app.js").write_text("console.log('app')")
    (root / "favicon.svg").write_text("<svg>FAVICON</svg>")
    (tmp_path / "secret.txt").write_text("TOP-SECRET")
    return root


def test_spa_mount_serves_assets_fallback_and_keeps_api_routes_first(dist):
    demo = FastAPI()

    @demo.get("/api/ping")
    def ping():
        return {"pong": True}

    assert mount_frontend(demo, dist) is True
    c = TestClient(demo)
    assert c.get("/api/ping").json() == {"pong": True}                      # API registered first wins
    assert c.get("/api/does-not-exist").status_code == 404                  # unknown API path: JSON 404, not HTML
    assert "SPA-INDEX" not in c.get("/api/does-not-exist").text
    assert "SPA-INDEX" in c.get("/").text and "SPA-INDEX" in c.get("/dashboard/incidents/42").text
    assert c.get("/assets/app.js").text == "console.log('app')"
    assert "FAVICON" in c.get("/favicon.svg").text
    assert "TOP-SECRET" not in c.get("/..%2fsecret.txt").text               # no path traversal


def test_spa_mount_is_skipped_without_a_build(tmp_path, monkeypatch):
    assert mount_frontend(FastAPI(), None) is False
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(tmp_path / "empty"))
    assert resolve_frontend_dist() is None


def test_frontend_dist_dir_env_is_honoured(dist, monkeypatch):
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist))
    assert resolve_frontend_dist() == dist.resolve()


def test_real_app_unknown_api_path_is_json_404(client):
    r = client.get("/api/definitely-missing")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
