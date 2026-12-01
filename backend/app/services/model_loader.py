"""Resolve, verify and lazily load the Vigil ONNX model (+ optional manifest.json).

Resolution order:
  1. ``VIGIL_ONNX_PATH`` env var (local file; a sibling ``manifest.json`` is used if present)
  2. ``hf_hub_download(settings.HF_MODEL_REPO, "best.onnx", revision=settings.HF_MODEL_REVISION)``
     (+ optional ``manifest.json`` from the same repo/revision)

The file's sha256 is always computed and exposed; if ``settings.VIGIL_ONNX_SHA256`` is set a
mismatch raises ``ModelLoadError`` (a ``RuntimeError``). If the manifest carries ``onnx_sha256`` it
must agree with the file, otherwise its calibration curve would belong to a different model.

Nothing here runs at import time, so the app imports cleanly without network. ``get_model()`` is
a thread-safe lazy singleton; ``get_model_status()`` never triggers a load.

manifest.json schema. The producer is ``ml/eval/evaluate_final.py`` (``schema: 1``); this loader reads
only the three keys below (all optional) and ignores the rest (metrics, latency, io shapes, ...)::

    {"version": "<onnx_sha256[:12]>", "onnx_sha256": "<hex>",
     "isotonic_calibration": {"x": [raw confs, ascending], "y": [calibrated confs]}}

``tests/test_model_loader.py`` pins the producer's key set against this contract (AST check), so a
rename on either side fails CI instead of silently dropping calibration.
"""
import hashlib
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings

ONNX_FILENAME = "best.onnx"
MANIFEST_FILENAME = "manifest.json"


class ModelLoadError(RuntimeError):
    """The model could not be resolved, verified or parsed."""


@dataclass(frozen=True)
class LoadedModel:
    onnx_path: str
    source: str  # "local" | "huggingface"
    repo: str
    revision: str
    sha256: str
    sha256_verified: bool  # True only when an expected sha256 was configured and matched
    version: Optional[str]
    manifest_present: bool
    calibration: Optional[Dict[str, List[float]]]  # {"x": [...], "y": [...]} or None


_lock = threading.Lock()
_model: Optional[LoadedModel] = None
_last_error: Optional[str] = None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_sha(value: str) -> str:
    return value.strip().lower()


def _parse_calibration(raw: Any) -> Optional[Dict[str, List[float]]]:
    if raw is None:
        return None
    try:
        xs = [float(v) for v in raw["x"]]
        ys = [float(v) for v in raw["y"]]
    except (TypeError, KeyError, ValueError) as exc:
        raise ModelLoadError("manifest isotonic_calibration must be {'x': [...], 'y': [...]} of numbers") from exc
    if len(xs) != len(ys) or len(xs) < 2:
        raise ModelLoadError("manifest isotonic_calibration needs x and y of equal length >= 2")
    if any(b < a for a, b in zip(xs, xs[1:])):
        raise ModelLoadError("manifest isotonic_calibration.x must be non-decreasing")
    return {"x": xs, "y": ys}


def _read_manifest(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ModelLoadError(f"manifest.json is unreadable: {type(exc).__name__}") from exc
    if not isinstance(data, dict):
        raise ModelLoadError("manifest.json must be a JSON object")
    return data


def _resolve_paths() -> Dict[str, Optional[str]]:
    """Return {"onnx": path, "manifest": path|None, "source": "local"|"huggingface"}."""
    local = os.getenv("VIGIL_ONNX_PATH", "").strip()
    if local:
        if not os.path.isfile(local):
            raise ModelLoadError(f"VIGIL_ONNX_PATH does not point to a file: {local}")
        sibling = Path(local).with_name(MANIFEST_FILENAME)
        return {"onnx": local, "manifest": str(sibling) if sibling.is_file() else None, "source": "local"}

    # Lazy import: keeps module import cheap and offline-safe.
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import EntryNotFoundError

    try:
        onnx = hf_hub_download(
            repo_id=settings.HF_MODEL_REPO, filename=ONNX_FILENAME, revision=settings.HF_MODEL_REVISION
        )
    except Exception as exc:
        raise ModelLoadError(
            f"could not download {ONNX_FILENAME} from {settings.HF_MODEL_REPO}@{settings.HF_MODEL_REVISION}: "
            f"{type(exc).__name__}"
        ) from exc
    try:
        manifest: Optional[str] = hf_hub_download(
            repo_id=settings.HF_MODEL_REPO, filename=MANIFEST_FILENAME, revision=settings.HF_MODEL_REVISION
        )
    except EntryNotFoundError:  # also covers LocalEntryNotFoundError (offline, not cached)
        manifest = None
    return {"onnx": onnx, "manifest": manifest, "source": "huggingface"}


def resolve_model() -> LoadedModel:
    """Resolve + verify the model without touching the singleton (used by get_model and tests)."""
    paths = _resolve_paths()
    onnx_path = paths["onnx"]
    actual = sha256_file(onnx_path)

    expected = settings.VIGIL_ONNX_SHA256
    if expected is not None and _norm_sha(expected) != actual:
        raise ModelLoadError(
            f"sha256 mismatch for {ONNX_FILENAME}: expected {_norm_sha(expected)[:12]}..., got {actual[:12]}..."
        )

    manifest = _read_manifest(paths["manifest"])
    version: Optional[str] = None
    calibration: Optional[Dict[str, List[float]]] = None
    if manifest is not None:
        m_sha = manifest.get("onnx_sha256")
        if m_sha and _norm_sha(str(m_sha)) != actual:
            raise ModelLoadError(
                f"manifest onnx_sha256 {_norm_sha(str(m_sha))[:12]}... does not match {ONNX_FILENAME} {actual[:12]}..."
            )
        version = str(manifest["version"]) if manifest.get("version") is not None else None
        calibration = _parse_calibration(manifest.get("isotonic_calibration"))

    return LoadedModel(
        onnx_path=onnx_path,
        source=paths["source"],
        repo=settings.HF_MODEL_REPO,
        revision=settings.HF_MODEL_REVISION,
        sha256=actual,
        sha256_verified=expected is not None,
        version=version,
        manifest_present=manifest is not None,
        calibration=calibration,
    )


def get_model() -> LoadedModel:
    """Lazy, thread-safe singleton. Failures are not cached (next call retries) but are recorded."""
    global _model, _last_error
    if _model is not None:
        return _model
    with _lock:
        if _model is None:
            try:
                _model = resolve_model()
                _last_error = None
            except Exception as exc:
                _last_error = f"{type(exc).__name__}: {exc}"
                raise
        return _model


def reset_model() -> None:
    """Drop the cached model (tests / hot reload)."""
    global _model, _last_error
    with _lock:
        _model = None
        _last_error = None


def get_model_status() -> Dict[str, Any]:
    """Snapshot of loader state. Never triggers a download or load."""
    m = _model
    calib = m.calibration if m else None
    return {
        "loaded": m is not None,
        "repo": settings.HF_MODEL_REPO,
        "revision": settings.HF_MODEL_REVISION,
        "filename": ONNX_FILENAME,
        "source": m.source if m else ("local" if os.getenv("VIGIL_ONNX_PATH", "").strip() else "huggingface"),
        "version": m.version if m else None,
        "sha256": m.sha256 if m else None,
        "sha256_prefix": m.sha256[:12] if m else None,
        "expected_sha256": settings.VIGIL_ONNX_SHA256,
        "sha256_verified": bool(m and m.sha256_verified),
        "manifest_present": bool(m and m.manifest_present),
        "calibration": {
            "available": calib is not None,
            "method": "isotonic" if calib else None,
            "points": len(calib["x"]) if calib else 0,
        },
        "last_error": _last_error,
    }
