"""model_loader: resolution order, sha256 verification, manifest/calibration, lazy singleton.

Uses tiny placeholder files (the loader never parses ONNX) and stubs only the HF network call.
"""
import ast
import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

import huggingface_hub
import pytest
from huggingface_hub.errors import LocalEntryNotFoundError

from app.core.config import settings
from app.services import model_loader as ml
from app.services import vigil_detector

PAYLOAD = b"placeholder-onnx-bytes"
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()
SMOKE_ONNX = os.environ["VIGIL_ONNX_PATH"]  # set by conftest before collection
ROOT = Path(__file__).resolve().parents[1]
SAMPLE_IMAGE = ROOT / "frontend" / "public" / "videos" / "visdrone_sample.jpg"


@pytest.fixture
def local_model(tmp_path, monkeypatch):
    onnx = tmp_path / "best.onnx"
    onnx.write_bytes(PAYLOAD)
    monkeypatch.setenv("VIGIL_ONNX_PATH", str(onnx))
    monkeypatch.setattr(settings, "VIGIL_ONNX_SHA256", None)
    return onnx


def _write_manifest(onnx, **overrides):
    manifest = {
        "version": "vigil-test-1",
        "onnx_sha256": PAYLOAD_SHA,
        "isotonic_calibration": {"x": [0.0, 0.5, 1.0], "y": [0.0, 0.3, 1.0]},
    }
    manifest.update(overrides)
    (onnx.parent / "manifest.json").write_text(json.dumps(manifest))


def test_local_path_without_manifest(local_model):
    m = ml.resolve_model()
    assert m.source == "local" and m.sha256 == PAYLOAD_SHA
    assert m.sha256_verified is False and m.manifest_present is False
    assert m.calibration is None and m.version is None


def test_sha256_match_is_verified_and_case_insensitive(local_model, monkeypatch):
    monkeypatch.setattr(settings, "VIGIL_ONNX_SHA256", PAYLOAD_SHA.upper())
    assert ml.resolve_model().sha256_verified is True


def test_sha256_mismatch_raises_runtime_error(local_model, monkeypatch):
    monkeypatch.setattr(settings, "VIGIL_ONNX_SHA256", "0" * 64)
    with pytest.raises(RuntimeError, match="sha256 mismatch"):
        ml.resolve_model()


def test_missing_local_file_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("VIGIL_ONNX_PATH", str(tmp_path / "nope.onnx"))
    with pytest.raises(RuntimeError, match="VIGIL_ONNX_PATH"):
        ml.resolve_model()


def test_sibling_manifest_provides_version_and_calibration(local_model):
    _write_manifest(local_model)
    m = ml.resolve_model()
    assert m.manifest_present and m.version == "vigil-test-1"
    assert m.calibration == {"x": [0.0, 0.5, 1.0], "y": [0.0, 0.3, 1.0]}


def test_manifest_sha_must_match_the_onnx_file(local_model):
    _write_manifest(local_model, onnx_sha256="f" * 64)
    with pytest.raises(RuntimeError, match="manifest onnx_sha256"):
        ml.resolve_model()


@pytest.mark.parametrize("bad", [
    {"x": [0.5, 0.1], "y": [0.1, 0.5]},   # x not sorted
    {"x": [0.0, 1.0], "y": [0.0]},        # length mismatch
    {"x": [0.0], "y": [0.0]},             # too few points
    {"nope": 1},                          # wrong keys
])
def test_malformed_calibration_is_rejected_not_ignored(local_model, bad):
    _write_manifest(local_model, isotonic_calibration=bad)
    with pytest.raises(RuntimeError):
        ml.resolve_model()


def test_huggingface_fallback_uses_configured_repo_and_revision(tmp_path, monkeypatch):
    monkeypatch.delenv("VIGIL_ONNX_PATH", raising=False)
    monkeypatch.setattr(settings, "VIGIL_ONNX_SHA256", None)
    cached = tmp_path / "hf_cache_best.onnx"
    cached.write_bytes(PAYLOAD)
    calls = []

    def fake_download(repo_id, filename, revision=None, **kwargs):
        calls.append((repo_id, filename, revision))
        if filename == "manifest.json":
            raise LocalEntryNotFoundError("no manifest in repo")
        return str(cached)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)
    m = ml.resolve_model()
    assert calls == [
        (settings.HF_MODEL_REPO, "best.onnx", settings.HF_MODEL_REVISION),
        (settings.HF_MODEL_REPO, "manifest.json", settings.HF_MODEL_REVISION),
    ]
    assert m.source == "huggingface" and m.sha256 == PAYLOAD_SHA and m.manifest_present is False


def test_huggingface_download_failure_is_a_model_load_error(monkeypatch):
    monkeypatch.delenv("VIGIL_ONNX_PATH", raising=False)

    def boom(*args, **kwargs):
        raise ConnectionError("offline")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", boom)
    with pytest.raises(ml.ModelLoadError, match="could not download"):
        ml.resolve_model()


def test_status_never_triggers_a_load(monkeypatch):
    monkeypatch.setattr(ml, "_model", None)
    monkeypatch.setattr(ml, "resolve_model", lambda: pytest.fail("status must not load the model"))
    status = ml.get_model_status()
    assert status["loaded"] is False and status["sha256_prefix"] is None
    assert status["repo"] == settings.HF_MODEL_REPO


def test_get_model_is_a_thread_safe_lazy_singleton(local_model, monkeypatch):
    monkeypatch.setattr(ml, "_model", None)
    monkeypatch.setattr(ml, "_last_error", None)
    real_resolve, calls = ml.resolve_model, []

    def slow_resolve():
        calls.append(1)
        time.sleep(0.05)
        return real_resolve()

    monkeypatch.setattr(ml, "resolve_model", slow_resolve)
    results = []
    threads = [threading.Thread(target=lambda: results.append(ml.get_model())) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1 and len({id(r) for r in results}) == 1
    status = ml.get_model_status()
    assert status["loaded"] and status["sha256"] == PAYLOAD_SHA and status["sha256_prefix"] == PAYLOAD_SHA[:12]


def test_failed_load_is_recorded_and_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "_model", None)
    monkeypatch.setattr(ml, "_last_error", None)
    monkeypatch.setenv("VIGIL_ONNX_PATH", str(tmp_path / "missing.onnx"))
    with pytest.raises(RuntimeError):
        ml.get_model()
    status = ml.get_model_status()
    assert status["loaded"] is False and "VIGIL_ONNX_PATH" in status["last_error"]

    good = tmp_path / "best.onnx"
    good.write_bytes(PAYLOAD)
    monkeypatch.setenv("VIGIL_ONNX_PATH", str(good))
    assert ml.get_model().sha256 == PAYLOAD_SHA  # not cached as a failure
    assert ml.get_model_status()["last_error"] is None


# --- manifest.json: producer (ml/eval/evaluate_final.py) <-> consumer (model_loader + vigil_detector) ----

# Keys of the `manifest = {...}` literal in evaluate_final.py, plus the `**io` spread (input/output).
EVALUATE_FINAL_MANIFEST_KEYS = {
    "schema", "name", "version", "generated_at_utc", "smoke", "git_sha",
    "onnx_file", "onnx_sha256", "onnx_bytes", "pt_file", "pt_sha256", "pt_bytes",
    "data_manifest_sha256", "imgsz", "opset", "input", "output",
    "classes", "nms_iou", "conf_threshold", "isotonic_calibration",
    "metrics", "latency", "parity", "capability",
}
CONSUMED_KEYS = {"version", "onnx_sha256", "isotonic_calibration"}


def _producer_manifest_keys() -> set:
    """Statically read the manifest key set out of evaluate_final.py (no ML imports, no data needed)."""
    tree = ast.parse((ROOT / "ml" / "eval" / "evaluate_final.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                and any(isinstance(t, ast.Name) and t.id == "manifest" for t in node.targets)):
            keys = {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
            spread = [v for k, v in zip(node.value.keys, node.value.values) if k is None]
            assert [getattr(v, "id", None) for v in spread] == ["io"], "unexpected ** spread in manifest"
            return keys | {"input", "output"}  # `io` = {"input": ..., "output": ...}
    raise AssertionError("manifest = {...} literal not found in ml/eval/evaluate_final.py")


def _evaluate_final_manifest(onnx_sha: str, classes) -> dict:
    """A manifest.json with exactly the shape/value types evaluate_final.py writes."""
    return {
        "schema": 1, "name": "Vigil", "version": onnx_sha[:12], "generated_at_utc": "2026-01-01T00:00:00+00:00",
        "smoke": True, "git_sha": "0" * 40,
        "onnx_file": "best.onnx", "onnx_sha256": onnx_sha, "onnx_bytes": 123,
        "pt_file": "best.pt", "pt_sha256": "1" * 64, "pt_bytes": 456,
        "data_manifest_sha256": "2" * 64, "imgsz": 320, "opset": 17,
        "input": {"name": "images", "shape": [1, 3, 320, 320]},
        "output": {"shape": [1, 4 + len(classes), None], "layout": "cx, cy, w, h, then class scores"},
        "classes": list(classes), "nms_iou": 0.7, "conf_threshold": 0.25,
        "isotonic_calibration": {"x": [0.0, 0.25, 0.5, 0.75, 1.0], "y": [0.0, 0.1, 0.35, 0.7, 1.0]},
        "metrics": {"split": "test-dev", "map50": 0.1, "map50_95": 0.05, "precision": 0.5, "recall": 0.4,
                    "f1": 0.44, "ece_calibrated": 0.02},
        "latency": {"threads": 2, "p50_ms": 10.0, "p95_ms": 12.0},
        "parity": {"abs_diff_map50": 0.001, "tolerance": 0.01, "ok": True},
        "capability": "aerial-only",
    }


def test_manifest_contract_matches_the_evaluate_final_producer():
    producer = _producer_manifest_keys()
    assert producer == EVALUATE_FINAL_MANIFEST_KEYS, (
        f"evaluate_final.py manifest keys drifted: +{producer - EVALUATE_FINAL_MANIFEST_KEYS} "
        f"-{EVALUATE_FINAL_MANIFEST_KEYS - producer}; update model_loader + this test together"
    )
    assert CONSUMED_KEYS <= producer, "model_loader reads a key evaluate_final.py no longer writes"
    assert set(_evaluate_final_manifest("a" * 64, ["x"])) == producer


def test_evaluate_final_manifest_loads_in_model_loader_and_vigil_detector(tmp_path, monkeypatch):
    onnx = tmp_path / "best.onnx"
    shutil.copyfile(SMOKE_ONNX, onnx)
    sha = ml.sha256_file(str(onnx))
    manifest = _evaluate_final_manifest(sha, vigil_detector.CLASS_NAMES)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))  # json.dumps(None) -> null, like write_json

    monkeypatch.setenv("VIGIL_ONNX_PATH", str(onnx))
    monkeypatch.setattr(settings, "VIGIL_ONNX_SHA256", sha)
    ml.reset_model()
    try:
        loaded = ml.get_model()
        assert loaded.manifest_present and loaded.sha256_verified
        assert loaded.version == sha[:12]
        assert loaded.calibration == manifest["isotonic_calibration"]
        status = ml.get_model_status()
        assert status["calibration"] == {"available": True, "method": "isotonic", "points": 5}

        result = vigil_detector.VigilDetector().detect_image_bytes(SAMPLE_IMAGE.read_bytes())
        assert result["model"]["version"] == sha[:12] and result["model"]["calibrated"] is True
        assert result["model"]["sha256_prefix"] == sha[:12]
        assert result["detections_count"] > 0
        for d in result["detections"]:
            expected = vigil_detector.calibrate_confidence(d["raw_confidence"], loaded.calibration)
            assert d["confidence"] == pytest.approx(expected, abs=1e-4)  # raw_confidence is rounded to 5 dp
        assert any(d["confidence"] != d["raw_confidence"] for d in result["detections"])  # curve is applied
    finally:
        ml.reset_model()  # do not leak the tmp-path singleton into later tests
