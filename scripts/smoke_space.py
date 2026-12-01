#!/usr/bin/env python3
"""Smoke test for a running Vigilance single-origin server or HF Space."""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = REPO_ROOT / "frontend" / "public" / "videos" / "visdrone_sample.jpg"


def wait_for_ready(base_url: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        try:
            r = requests.get(f"{base_url}/api/health", timeout=5)
            if r.status_code == 200:
                return
            last_err = f"HTTP {r.status_code}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(1.0)
    raise RuntimeError(f"Server did not become healthy within {timeout_s}s: {last_err}")


def run_smoke(base_url: str, image_path: Path, timeout_s: float) -> None:
    base = base_url.rstrip("/")
    wait_for_ready(base, timeout_s)

    root = requests.get(f"{base}/", timeout=15)
    if root.status_code != 200 or "<html" not in root.text.lower():
        raise AssertionError(f"GET / failed: status={root.status_code}")

    health = requests.get(f"{base}/api/health", timeout=15)
    health.raise_for_status()
    health_json = health.json()
    if health_json.get("status") != "healthy":
        raise AssertionError(f"Unexpected health payload: {health_json}")

    model = requests.get(f"{base}/api/model", timeout=15)
    model.raise_for_status()
    model_json = model.json()
    if "detector" not in model_json or "repo" not in model_json:
        raise AssertionError(f"Unexpected /api/model payload: {model_json}")

    if not image_path.is_file():
        raise FileNotFoundError(f"Sample image missing: {image_path}")

    t0 = time.perf_counter()
    with image_path.open("rb") as fh:
        detect = requests.post(
            f"{base}/api/cv/detect",
            files={"file": (image_path.name, fh, "image/jpeg")},
            data={"feed_id": "UAV-FALCON-02", "tripwire_armed": "true"},
            timeout=60,
        )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    detect.raise_for_status()
    det_json = detect.json()
    for key in ("detections", "detections_count", "threat_level", "latency_ms", "model"):
        if key not in det_json:
            raise AssertionError(f"Missing key {key!r} in /api/cv/detect response")
    if float(det_json["latency_ms"]) <= 0:
        raise AssertionError(f"Invalid latency_ms: {det_json['latency_ms']}")

    print(
        f"SMOKE PASS | url={base} | db={health_json.get('database')} | "
        f"model={model_json.get('repo')} | detections={det_json['detections_count']} | "
        f"threat={det_json['threat_level']} | inference_ms={det_json['latency_ms']} | wall_ms={wall_ms:.1f}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test Vigilance HF Space or local Docker/uvicorn server.")
    parser.add_argument("--base-url", default="http://127.0.0.1:7860", help="Target server base URL")
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE, help="Aerial image to run /api/cv/detect on")
    parser.add_argument("--timeout", type=float, default=30.0, help="Startup wait timeout in seconds")
    args = parser.parse_args()
    try:
        run_smoke(args.base_url, args.image, args.timeout)
    except Exception as exc:
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
