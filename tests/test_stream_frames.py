"""Live-server test: real uvicorn subprocess on a real port, 5-frame sequence through /api/cv/detect."""
import base64
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
FRAMES = 5


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    work = tmp_path_factory.mktemp("live")
    port = _free_port()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{work / 'live.db'}", "PYTHONUNBUFFERED": "1"}
    log = (work / "uvicorn.log").open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT / "backend", env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                if httpx.get(f"{base}/api/health", timeout=1.0).status_code == 200:
                    yield base
                    return
            except httpx.TransportError:
                time.sleep(0.2)
        log.flush()
        pytest.fail(f"uvicorn did not become healthy (exit={proc.poll()}):\n{(work / 'uvicorn.log').read_text()[-2000:]}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def _frames(sample_bytes: bytes):
    """5 distinct frames: a camera pan across the sample (sliding 70% crop), re-encoded as JPEG."""
    img = cv2.imdecode(np.frombuffer(sample_bytes, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    cw, ch = int(w * 0.7), int(h * 0.7)
    for i in range(FRAMES):
        x0, y0 = int((w - cw) * i / (FRAMES - 1)), int((h - ch) * i / (FRAMES - 1))
        ok, buf = cv2.imencode(".jpg", img[y0:y0 + ch, x0:x0 + cw], [cv2.IMWRITE_JPEG_QUALITY, 90])
        assert ok
        yield buf.tobytes()


def test_five_frame_stream_against_live_uvicorn(live_server, sample_image_bytes):
    with httpx.Client(base_url=live_server, timeout=30.0) as c:
        before = c.get("/api/health").json()
        assert before["status"] == "healthy" and before["database"] == "sqlite"
        assert before["model_loaded"] is False  # lazy: nothing downloaded/loaded before the first frame

        results = []
        for i, frame in enumerate(_frames(sample_image_bytes)):
            if i % 2 == 0:  # alternate transports across the stream
                r = c.post("/api/cv/detect", files={"file": (f"f{i}.jpg", frame, "image/jpeg")},
                           data={"feed_id": "UAV-FALCON-02", "tripwire_armed": "true", "conf_threshold": "0.25"})
            else:
                r = c.post("/api/cv/detect", json={"image_b64": base64.b64encode(frame).decode(),
                                                   "feed_id": "UAV-FALCON-02", "tripwire_armed": True})
            assert r.status_code == 200, r.text
            results.append(r.json())

        assert len(results) == FRAMES
        stamps = [x["timestamp"] for x in results]
        assert stamps == sorted(stamps) and len(set(stamps)) == FRAMES
        assert all(x["latency_ms"] > 0 and x["input_hw"] == results[0]["input_hw"] for x in results)
        assert all(x["threat_level"] in {"L1", "L2", "L3", "L4", "L5"} for x in results)
        assert len({str(x["detections"]) for x in results}) > 1  # different frames -> different detections

        health = c.get("/api/health").json()
        model = c.get("/api/model").json()
        assert health["model_loaded"] is True and model["loaded"] is True
        assert health["model_sha256_prefix"] == model["sha256_prefix"] == model["sha256"][:12]
        assert model["detector"]["session_loaded"] is True and model["detector"]["input_hw"] == results[0]["input_hw"]
