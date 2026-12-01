#!/usr/bin/env python3
"""Drive a VIGILANCE server through the demo flow and record a verifiable transcript.

For each frame it runs the real pipeline over HTTP:
    POST /api/cv/detect  ->  POST /api/cv/trigger-incident (source="demo")  ->  POST /api/copilot/query "/why <id>"
then GET /api/audit?resource_id=<id> for every incident and GET /api/audit/verify, and writes everything to
frontend/public/demo/run.json together with an integrity digest.

    python scripts/record_demo.py --smoke                  # boot scripts/e2e_server.py locally and record against it
    python scripts/record_demo.py --base-url http://127.0.0.1:17860
    python scripts/record_demo.py --base-url https://thebenmerlin-vigilance.hf.space
    python scripts/record_demo.py --verify-only            # offline check of an existing run.json

PROVENANCE: a run is only marked "live" when the server's loaded ONNX sha256 equals the one in
ml/reports/manifest.json and --smoke was not used. `--smoke` boots the e2e server with a synthetic fixture
model, so its detections are NOT Vigil output; the file says so (provenance.kind == "smoke") and must be
re-recorded against the deployed Space before it is presented as a real run.

Stdlib only for HTTP; OpenCV is imported lazily for --crops. The audit-entry hashing below is deliberately
an independent re-implementation of the format documented in backend/app/services/audit_chain.py, so a
passing --verify-only proves the documented algorithm (the one a browser SubtleCrypto verifier follows).
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FRAME = REPO_ROOT / "frontend" / "public" / "videos" / "visdrone_sample.jpg"
DEFAULT_OUTPUT = REPO_ROOT / "frontend" / "public" / "demo" / "run.json"
MANIFEST = REPO_ROOT / "ml" / "reports" / "manifest.json"
DEFAULT_BASE_URL = "http://127.0.0.1:17860"
SPACE_URL = "https://thebenmerlin-vigilance.hf.space"
FEED_ID = "UAV-FALCON-02"  # the aerial feed: the only view Vigil is validated for
ZONE = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]  # normalized restricted zone covering the frame centre
SCHEMA = 1
GENESIS_HASH = "0" * 64
MAX_DETECTIONS_RECORDED = 25

Call = Callable[..., Tuple[int, Any]]


class RecorderError(RuntimeError):
    pass


# --------------------------------------------------------------------------- hashing (independent of backend)

def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def audit_entry_hash(entry: Dict[str, Any]) -> str:
    """SHA-256 of the canonical payload for an entry as returned by GET /api/audit (`timestamp` == timestamp_iso)."""
    payload = {
        "id": entry["id"], "timestamp_iso": entry["timestamp"], "user_identity": entry["user_identity"],
        "action": entry["action"], "resource_type": entry["resource_type"], "resource_id": entry["resource_id"],
        "details": entry["details"], "previous_hash": entry["previous_hash"],
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def integrity_digest(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical({k: v for k, v in doc.items() if k != "integrity"}).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- HTTP

def http_caller(base_url: str, timeout: float = 300.0) -> Call:
    if not base_url.startswith(("http://", "https://")):
        raise RecorderError(f"--base-url must be http(s)://..., got {base_url!r}")
    root = base_url.rstrip("/")

    def call(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            root + path, data=data, method=method,
            headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "vigilance-record-demo/1"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310: scheme validated above
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {"raw": raw}

    return call


def _ok(result: Tuple[int, Any], what: str) -> Any:
    status, payload = result
    if status != 200:
        raise RecorderError(f"{what} returned HTTP {status}: {json.dumps(payload)[:300]}")
    return payload


# --------------------------------------------------------------------------- recording

def _manifest_sha() -> Optional[str]:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8")).get("onnx_sha256")
    except (OSError, ValueError):
        return None


def _is_loopback(base_url: str) -> bool:
    return any(h in base_url for h in ("://127.0.0.1", "://localhost", "://[::1]"))


def record(call: Call, frames: Sequence[Tuple[str, bytes]], *, smoke: bool, base_url: str,
           manifest_sha256: Optional[str]) -> Dict[str, Any]:
    health = _ok(call("GET", "/api/health"), "GET /api/health")
    runs: List[Dict[str, Any]] = []
    for name, data in frames:
        detect_req = {"image_b64": base64.b64encode(data).decode("ascii"), "feed_id": FEED_ID,
                      "tripwire_armed": True, "zone_polygon": ZONE}
        det = _ok(call("POST", "/api/cv/detect", detect_req), f"POST /api/cv/detect ({name})")
        trigger_req = {
            "feed_id": FEED_ID, "threat_level": det["threat_level"], "confidence": det["confidence_pct"],
            "detections_count": det["detections_count"], "detection_summary": det["summary"], "source": "demo",
        }
        trig = _ok(call("POST", "/api/cv/trigger-incident", trigger_req), f"POST /api/cv/trigger-incident ({name})")
        incident_id = trig["incident_id"]
        why = _ok(call("POST", "/api/copilot/query", {"query": f"/why {incident_id}"}), f"copilot /why {incident_id}")
        audit = _ok(call("GET", f"/api/audit?resource_id={incident_id}&limit=500"), f"GET /api/audit ({incident_id})")
        runs.append({
            "frame": {"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
            "detect": {
                "model": det["model"], "image": det["image"], "summary": det["summary"],
                "detections_count": det["detections_count"], "detections_recorded": min(det["detections_count"], MAX_DETECTIONS_RECORDED),
                "detections": det["detections"][:MAX_DETECTIONS_RECORDED], "tripwire": det["tripwire"],
                "threat_level": det["threat_level"], "confidence_pct": det["confidence_pct"],
                "latency_ms": det["latency_ms"], "inference_ms": det["inference_ms"],
            },
            "incident": trig,
            "why": why,
            "audit_entries": sorted(audit["items"], key=lambda e: e["timestamp"]),
        })
    audit_verify = _ok(call("GET", "/api/audit/verify"), "GET /api/audit/verify")
    model = _ok(call("GET", "/api/model"), "GET /api/model")  # after inference, so `loaded` is truthful

    live_sha = model.get("sha256")
    matches_manifest = bool(live_sha and manifest_sha256 and live_sha == manifest_sha256)
    kind = "live" if (matches_manifest and not smoke) else "smoke"
    doc: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "script": "scripts/record_demo.py",
        "provenance": {
            "kind": kind,
            "target": "local" if _is_loopback(base_url) else base_url,
            "model_sha256": live_sha,
            "manifest_sha256": manifest_sha256,
            "model_matches_manifest": matches_manifest,
            **({"warning": "Detections come from a synthetic fixture model, not Vigil. Re-record against the deployed Space "
                           "before presenting this as a real run."} if kind == "smoke" else {}),
        },
        "health": {k: health.get(k) for k in ("status", "database", "audit_chain_valid", "model_repo")},
        "model": {k: model.get(k) for k in ("loaded", "repo", "revision", "source", "sha256", "sha256_prefix", "sha256_verified")},
        "runs": runs,
        "audit_verify": audit_verify,
    }
    doc["integrity"] = {"algorithm": "sha256", "digest": integrity_digest(doc)}
    return doc


# --------------------------------------------------------------------------- verification (offline)

def verify_run(path: Path) -> List[str]:
    """Return a list of problems with a recorded run; empty means the file is internally consistent."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"cannot read {path}: {exc}"]
    errors: List[str] = []
    if doc.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}, found {doc.get('schema')!r}")
    if doc.get("integrity", {}).get("digest") != integrity_digest(doc):
        errors.append("integrity digest does not match file contents (edited after recording?)")
    if not doc.get("runs"):
        errors.append("no runs recorded")
    verify = doc.get("audit_verify", {})
    if verify.get("valid") is not True:
        errors.append(f"server audit chain was not valid when recorded: {verify}")
    for index, run in enumerate(doc.get("runs", [])):
        incident_id = run.get("incident", {}).get("incident_id")
        label = f"runs[{index}] ({incident_id})"
        if run.get("incident", {}).get("source") != "demo":
            errors.append(f"{label}: incident was not tagged source='demo'")
        why = run.get("why", {})
        if not (why.get("grounded") is True and why.get("command") == f"/why {incident_id}" and why.get("mode") == "deterministic"):
            errors.append(f"{label}: /why response is not a grounded deterministic answer for this incident")
        cited = {c["id"] for c in why.get("citations", []) if c.get("type") == "incident"}
        if cited != {incident_id}:
            errors.append(f"{label}: /why incident citations {sorted(cited)} do not equal the recorded incident")
        entries = run.get("audit_entries", [])
        if not any(e.get("action") == "INCIDENT_CLASSIFIED_AND_ROUTED" and e.get("resource_id") == incident_id for e in entries):
            errors.append(f"{label}: no INCIDENT_CLASSIFIED_AND_ROUTED audit entry recorded")
        recorded_ids = {e["id"] for e in entries}
        for c in why.get("citations", []):
            if c.get("type") == "audit" and c["id"] not in recorded_ids:
                errors.append(f"{label}: /why cites audit entry {c['id']} that is not in the recorded entries")
        for entry in entries:
            if audit_entry_hash(entry) != entry.get("entry_hash"):
                errors.append(f"{label}: audit entry {entry.get('id')} SHA-256 does not recompute")
    return errors


# --------------------------------------------------------------------------- frames, local server

def make_crops(name: str, data: bytes) -> List[Tuple[str, bytes]]:
    """Four deterministic quadrant crops of a frame (top-left, top-right, bottom-left, bottom-right)."""
    import cv2  # lazy: only needed for --crops
    import numpy as np

    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise RecorderError(f"cannot decode {name} for cropping")
    h, w = image.shape[:2]
    stem = Path(name).stem
    out: List[Tuple[str, bytes]] = []
    for tag, (ys, xs) in {"tl": (slice(0, h // 2), slice(0, w // 2)), "tr": (slice(0, h // 2), slice(w // 2, w)),
                          "bl": (slice(h // 2, h), slice(0, w // 2)), "br": (slice(h // 2, h), slice(w // 2, w))}.items():
        ok, buf = cv2.imencode(".jpg", image[ys, xs], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok:
            raise RecorderError(f"cannot encode crop {tag} of {name}")
        out.append((f"{stem}.crop_{tag}.jpg", buf.tobytes()))
    return out


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def local_server() -> Iterator[str]:
    """Boot scripts/e2e_server.py (temp SQLite, synthetic ONNX fixture) and yield its base URL."""
    port = _free_port()
    env = {**os.environ, "E2E_PORT": str(port), "VIGILANCE_ENV": "dev", "ALLOW_SQLITE_FALLBACK": "1"}
    for var in ("VIGIL_ONNX_SHA256", "VIGIL_ONNX_PATH"):  # smoke must use the fixture, never a pinned/real model
        env.pop(var, None)
    proc = subprocess.Popen([sys.executable, str(REPO_ROOT / "scripts" / "e2e_server.py")], env=env, cwd=REPO_ROOT)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RecorderError(f"e2e server exited early with code {proc.returncode}")
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=2):  # nosec B310: loopback http
                    break
            except OSError:
                time.sleep(0.5)
        else:
            raise RecorderError("e2e server did not become healthy within 90s")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# --------------------------------------------------------------------------- CLI

def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"target server (default {DEFAULT_BASE_URL}; live Space: {SPACE_URL})")
    p.add_argument("--smoke", action="store_true", help="boot scripts/e2e_server.py (synthetic model) and record against it")
    p.add_argument("--verify-only", action="store_true", help="do not contact any server; verify --output offline")
    p.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument("--frame", type=Path, action="append", default=[], help="extra image frame (repeatable)")
    p.add_argument("--crops", action="store_true", help="also record the four quadrant crops of the default frame")
    args = p.parse_args(argv)

    if args.verify_only:
        errors = verify_run(args.output)
        for line in errors:
            print(f"FAIL {line}", file=sys.stderr)
        if not errors:
            kind = json.loads(args.output.read_text(encoding="utf-8"))["provenance"]["kind"]
            print(f"VERIFIED {args.output} (provenance: {kind})")
        return 1 if errors else 0

    if not DEFAULT_FRAME.is_file():
        raise RecorderError(f"default frame missing: {DEFAULT_FRAME}")
    base_frame = DEFAULT_FRAME.read_bytes()
    frames: List[Tuple[str, bytes]] = [(DEFAULT_FRAME.name, base_frame)]
    if args.crops:
        frames += make_crops(DEFAULT_FRAME.name, base_frame)
    frames += [(f.name, f.read_bytes()) for f in args.frame]

    manifest_sha = _manifest_sha()
    if args.smoke:
        with local_server() as base_url:
            doc = record(http_caller(base_url), frames, smoke=True, base_url=base_url, manifest_sha256=manifest_sha)
    else:
        doc = record(http_caller(args.base_url), frames, smoke=False, base_url=args.base_url, manifest_sha256=manifest_sha)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    errors = verify_run(args.output)
    for line in errors:
        print(f"FAIL {line}", file=sys.stderr)
    print(f"{'WROTE+VERIFIED' if not errors else 'WROTE (VERIFICATION FAILED)'} {args.output} "
          f"| runs={len(doc['runs'])} | provenance={doc['provenance']['kind']}")
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RecorderError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        raise SystemExit(2)
