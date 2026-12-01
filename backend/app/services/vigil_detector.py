"""Real Vigil (YOLO11 / VisDrone) detector running on ONNX Runtime (CPU).

No mock detections and no synthetic latency: every number returned comes from the model output or
from ``time.perf_counter()``. The model is aerial-only (VisDrone): results on ground-level, thermal
or maritime views are not validated.

Pure helpers (unit-testable, no model needed):
    letterbox_image, unletterbox_boxes, run_nms, calibrate_confidence, box_in_polygon,
    decode_detections, threat_level_for_counts, score_threat

Model I/O contract (Ultralytics YOLO11 ONNX export):
    input  : [1, 3, H, W] float32 RGB in [0, 1]; (H, W) is read from the session, not hardcoded
    output : [1, 4 + 10, N]  ->  rows 0-3 = cx, cy, w, h in letterboxed pixels, rows 4-13 = class scores
"""
import datetime
import os
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import onnxruntime as ort

from app.services import model_loader

# Index == YOLO class id. Mirrors ml/constants.py::VISDRONE_CLASSES (kept in sync by a unit test).
CLASS_NAMES: Tuple[str, ...] = (
    "pedestrian", "people", "bicycle", "car", "van", "truck", "tricycle", "awning-tricycle", "bus", "motor",
)
NUM_CLASSES = len(CLASS_NAMES)

DEFAULT_CONF_THRESHOLD = 0.25
NMS_IOU_THRESHOLD = 0.45
FALLBACK_INPUT_HW = (960, 960)  # only used if the ONNX declares dynamic H/W
MAX_PRE_NMS = 1000
MAX_DETECTIONS = 300
MAX_IMAGE_BYTES = 20 * 1024 * 1024
LETTERBOX_COLOR = 114

# Threat scoring (deterministic). Detections below STRONG_CONFIDENCE (calibrated) never escalate.
STRONG_CONFIDENCE = 0.5
HEAVY_CLASSES = frozenset({"van", "truck", "bus"})


class InvalidImageError(ValueError):
    """Bytes could not be decoded into an image."""


# --------------------------------------------------------------------------- pure helpers

def letterbox_image(
    img_bgr: np.ndarray, target_hw: Tuple[int, int], color: int = LETTERBOX_COLOR
) -> Tuple[np.ndarray, float, Tuple[int, int]]:
    """Resize keeping aspect ratio and pad to ``target_hw = (H, W)``.

    Returns ``(canvas[H, W, 3], scale, (pad_x, pad_y))`` where ``pad_x/pad_y`` are the integer
    left/top offsets of the resized content inside the canvas.
    """
    th, tw = int(target_hw[0]), int(target_hw[1])
    h, w = img_bgr.shape[:2]
    if h <= 0 or w <= 0 or th <= 0 or tw <= 0:
        raise ValueError("image and target dimensions must be positive")
    scale = min(th / h, tw / w)
    new_w = min(tw, max(1, int(round(w * scale))))
    new_h = min(th, max(1, int(round(h * scale))))
    resized = img_bgr if (new_w, new_h) == (w, h) else cv2.resize(
        img_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR
    )
    pad_x, pad_y = (tw - new_w) // 2, (th - new_h) // 2
    canvas = np.full((th, tw, 3), color, dtype=np.uint8)
    canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
    return canvas, float(scale), (pad_x, pad_y)


def unletterbox_boxes(
    boxes_xyxy: np.ndarray, scale: float, pad: Tuple[int, int], orig_hw: Tuple[int, int]
) -> np.ndarray:
    """Map xyxy boxes from letterboxed pixels back to the original image, normalized to [0, 1]."""
    boxes = np.asarray(boxes_xyxy, dtype=np.float32).reshape(-1, 4).copy()
    oh, ow = orig_hw
    boxes[:, [0, 2]] = (boxes[:, [0, 2]] - pad[0]) / scale / ow
    boxes[:, [1, 3]] = (boxes[:, [1, 3]] - pad[1]) / scale / oh
    return np.clip(boxes, 0.0, 1.0)


def run_nms(
    boxes: np.ndarray, scores: np.ndarray, iou_thresh: float = NMS_IOU_THRESHOLD,
    class_ids: Optional[Sequence[int]] = None,
) -> np.ndarray:
    """Greedy NMS on xyxy boxes. Returns kept indices ordered by descending score.

    If ``class_ids`` is given, suppression only happens between boxes of the same class.
    """
    boxes = np.asarray(boxes, dtype=np.float32).reshape(-1, 4)
    scores = np.asarray(scores, dtype=np.float32).reshape(-1)
    if boxes.shape[0] == 0:
        return np.empty((0,), dtype=np.int64)
    work = boxes
    if class_ids is not None:
        span = float(boxes.max() - boxes.min()) + 1.0
        work = boxes + (np.asarray(class_ids, dtype=np.float32) * span)[:, None]
    x1, y1, x2, y2 = work[:, 0], work[:, 1], work[:, 2], work[:, 3]
    areas = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    order = np.argsort(-scores, kind="stable")
    keep: List[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        if rest.size == 0:
            break
        inter = np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None) * \
            np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None)
        iou = inter / np.maximum(areas[i] + areas[rest] - inter, 1e-9)
        order = rest[iou <= iou_thresh]
    return np.asarray(keep, dtype=np.int64)


def calibrate_confidence(raw_conf: float, calib: Optional[Dict[str, Sequence[float]]]) -> float:
    """Isotonic calibration: piecewise-linear interpolation of ``calib = {"x": [...], "y": [...]}``.

    Values outside the fitted range clamp to the end points. ``calib=None`` -> identity (clamped).
    """
    raw = float(np.clip(raw_conf, 0.0, 1.0))
    if calib is None:
        return raw
    xs, ys = calib["x"], calib["y"]
    if len(xs) != len(ys) or len(xs) < 2:
        raise ValueError("calibration needs x and y of equal length >= 2")
    return float(np.clip(np.interp(raw, xs, ys), 0.0, 1.0))


def _point_in_polygon(px: float, py: float, poly: Sequence[Sequence[float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _segments_intersect(p1, p2, p3, p4) -> bool:
    def orient(a, b, c) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_seg(a, b, c) -> bool:
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    d1, d2, d3, d4 = orient(p3, p4, p1), orient(p3, p4, p2), orient(p1, p2, p3), orient(p1, p2, p4)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 != 0 and d2 != 0 and d3 != 0 and d4 != 0:
        return True
    return (d1 == 0 and on_seg(p3, p4, p1)) or (d2 == 0 and on_seg(p3, p4, p2)) or \
        (d3 == 0 and on_seg(p1, p2, p3)) or (d4 == 0 and on_seg(p1, p2, p4))


def box_in_polygon(norm_box: Sequence[float], polygon: Optional[Sequence[Sequence[float]]]) -> bool:
    """True if the xyxy box overlaps (or touches) the polygon area. Needs a polygon of >= 3 points."""
    if polygon is None or len(polygon) < 3:
        return False
    x1, y1, x2, y2 = (float(v) for v in norm_box)
    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if any(_point_in_polygon(cx, cy, polygon) for cx, cy in corners):
        return True
    if any(x1 <= float(px) <= x2 and y1 <= float(py) <= y2 for px, py in polygon):
        return True
    n = len(polygon)
    for k in range(4):
        a, b = corners[k], corners[(k + 1) % 4]
        for i in range(n):
            if _segments_intersect(a, b, tuple(polygon[i]), tuple(polygon[(i + 1) % n])):
                return True
    return False


def decode_detections(
    output: np.ndarray, conf_threshold: float, iou_thresh: float, scale: float,
    pad: Tuple[int, int], orig_hw: Tuple[int, int],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode a raw YOLO11 output into ``(boxes_norm[n,4] xyxy in [0,1], raw_conf[n], class_ids[n])``.

    Sorted by descending confidence, class-aware NMS applied.
    """
    arr = np.asarray(output, dtype=np.float32)
    arr = arr[0] if arr.ndim == 3 else arr
    rows = 4 + NUM_CLASSES
    if arr.ndim != 2 or rows not in arr.shape:
        raise RuntimeError(f"unexpected model output shape {tuple(np.asarray(output).shape)}; expected [1, {rows}, N]")
    if arr.shape[0] != rows:
        arr = arr.T  # [N, 14] -> [14, N]
    cand = arr.T  # [N, 14]
    cls_scores = cand[:, 4:]
    class_ids = cls_scores.argmax(axis=1)
    conf = cls_scores[np.arange(cand.shape[0]), class_ids]
    mask = conf >= conf_threshold
    cand, class_ids, conf = cand[mask], class_ids[mask], conf[mask]
    if conf.size == 0:
        return np.empty((0, 4), np.float32), np.empty((0,), np.float32), np.empty((0,), np.int64)
    if conf.size > MAX_PRE_NMS:
        top = np.argsort(-conf, kind="stable")[:MAX_PRE_NMS]
        cand, class_ids, conf = cand[top], class_ids[top], conf[top]

    cx, cy, w, h = cand[:, 0], cand[:, 1], cand[:, 2], cand[:, 3]
    xyxy = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    keep = run_nms(xyxy, conf, iou_thresh, class_ids=class_ids)[:MAX_DETECTIONS]
    boxes = unletterbox_boxes(xyxy[keep], scale, pad, orig_hw)
    conf, class_ids = conf[keep], class_ids[keep].astype(np.int64)
    valid = ((boxes[:, 2] - boxes[:, 0]) > 1e-6) & ((boxes[:, 3] - boxes[:, 1]) > 1e-6)  # drop padding-only boxes
    return boxes[valid], conf[valid], class_ids[valid]


def threat_level_for_counts(n_zone: int, n_other: int = 0, heavy_in_zone: bool = False) -> str:
    """Deterministic L1-L5 ladder.

    No in-zone detections: L1 (nothing) or L2 (activity observed outside the zone).
    In-zone: 1-2 -> L3, 3-5 -> L4, 6+ -> L5; a heavy vehicle (van/truck/bus) in the zone adds one level.
    """
    if n_zone <= 0:
        return "L2" if n_other > 0 else "L1"
    level = 3 if n_zone <= 2 else 4 if n_zone <= 5 else 5
    if heavy_in_zone:
        level = min(5, level + 1)
    return f"L{level}"


def score_threat(
    detections: Sequence[Dict[str, Any]], tripwire_armed: bool, zone_defined: bool
) -> Tuple[str, Optional[float]]:
    """Return ``(threat_level, confidence_pct)`` from detections that carry calibrated ``confidence``.

    Only detections with calibrated confidence >= STRONG_CONFIDENCE can escalate. ``confidence_pct``
    is the mean calibrated confidence of the detections that drove the level (0-100), or None if
    nothing was detected.
    """
    strong = [d for d in detections if d["confidence"] >= STRONG_CONFIDENCE]
    zone_active = tripwire_armed and zone_defined
    zone = [d for d in strong if zone_active and d.get("in_zone")]
    n_other = len(strong) - len(zone)
    level = threat_level_for_counts(len(zone), n_other, any(d["class_name"] in HEAVY_CLASSES for d in zone))
    driving = zone or strong or list(detections)
    pct = round(float(np.mean([d["confidence"] for d in driving])) * 100.0, 1) if driving else None
    return level, pct


# --------------------------------------------------------------------------- detector

class VigilDetector:
    """Lazy ONNX Runtime session around the model returned by ``model_loader.get_model()``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session: Optional[ort.InferenceSession] = None
        self._input_name: Optional[str] = None
        self._input_hw: Optional[Tuple[int, int]] = None
        self._input_hw_source: Optional[str] = None
        self._threads = int(os.getenv("ORT_NUM_THREADS", "2"))
        self._model: Optional[model_loader.LoadedModel] = None

    def _ensure_session(self) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            model = model_loader.get_model()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self._threads
            opts.log_severity_level = 3
            session = ort.InferenceSession(model.onnx_path, sess_options=opts, providers=["CPUExecutionProvider"])
            inp = session.get_inputs()[0]
            h, w = inp.shape[2], inp.shape[3]
            if isinstance(h, int) and isinstance(w, int) and h > 0 and w > 0:
                hw, source = (h, w), "model"
            else:
                hw, source = FALLBACK_INPUT_HW, "fallback_dynamic_axes"
            self._input_name, self._input_hw, self._input_hw_source = inp.name, hw, source
            self._model = model
            self._session = session  # published last

    def get_info(self) -> Dict[str, Any]:
        return {
            "engine": "onnxruntime",
            "ort_version": ort.__version__,
            "providers": ["CPUExecutionProvider"],
            "intra_op_num_threads": self._threads,
            "session_loaded": self._session is not None,
            "input_hw": list(self._input_hw) if self._input_hw else None,
            "input_hw_source": self._input_hw_source,
            "classes": list(CLASS_NAMES),
            "default_conf_threshold": DEFAULT_CONF_THRESHOLD,
            "nms_iou_threshold": NMS_IOU_THRESHOLD,
            "capability": "aerial-only",
        }

    def detect_image_bytes(
        self,
        image_bytes: bytes,
        feed_id: str = "UPLOAD",
        tripwire_armed: bool = True,
        zone_polygon: Optional[Sequence[Sequence[float]]] = None,
        conf_threshold: float = DEFAULT_CONF_THRESHOLD,
    ) -> Dict[str, Any]:
        """Decode, run inference and score one frame.

        ``conf_threshold`` filters on the raw model score; reported ``confidence`` is calibrated
        (identity when the model has no isotonic calibration). ``zone_polygon`` is normalized
        ``[[x, y], ...]``; without one no zone evaluation happens (``tripwire.zone_defined=False``).
        Raises ``InvalidImageError`` for undecodable input and ``model_loader.ModelLoadError`` if the
        model is unavailable.
        """
        t0 = time.perf_counter()
        if not image_bytes:
            raise InvalidImageError("empty image payload")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise InvalidImageError(f"image exceeds {MAX_IMAGE_BYTES // (1024 * 1024)} MB limit")
        img = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None or img.shape[0] < 2 or img.shape[1] < 2:
            raise InvalidImageError("payload is not a decodable image")
        orig_h, orig_w = img.shape[:2]

        self._ensure_session()
        model, hw = self._model, self._input_hw
        canvas, scale, pad = letterbox_image(img, hw)
        tensor = np.ascontiguousarray(
            cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None], dtype=np.float32
        ) / 255.0

        t_inf = time.perf_counter()
        output = self._session.run(None, {self._input_name: tensor})[0]
        inference_ms = (time.perf_counter() - t_inf) * 1000.0

        boxes, raw_conf, class_ids = decode_detections(
            output, conf_threshold, NMS_IOU_THRESHOLD, scale, pad, (orig_h, orig_w)
        )
        zone_defined = zone_polygon is not None and len(zone_polygon) >= 3
        detections: List[Dict[str, Any]] = []
        for box, raw, cid in zip(boxes, raw_conf, class_ids):
            bbox = [round(float(v), 5) for v in box]
            detections.append({
                "class_id": int(cid),
                "class_name": CLASS_NAMES[int(cid)],
                "confidence": round(calibrate_confidence(float(raw), model.calibration), 5),
                "raw_confidence": round(float(raw), 5),
                "bbox": bbox,
                "in_zone": box_in_polygon(bbox, zone_polygon) if zone_defined else None,
            })
        detections.sort(key=lambda d: d["confidence"], reverse=True)

        threat_level, confidence_pct = score_threat(detections, tripwire_armed, zone_defined)
        breaches = [d for d in detections if d["in_zone"]] if (tripwire_armed and zone_defined) else []
        counts: Dict[str, int] = {}
        for d in detections:
            counts[d["class_name"]] = counts.get(d["class_name"], 0) + 1
        mix = ", ".join(f"{n} {name}" for name, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        summary = (f"{len(detections)} detection(s): {mix}" if detections else "No objects detected") + (
            f"; {len(breaches)} inside restricted zone" if breaches else ""
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "feed_id": feed_id,
            "model": {
                "repo": model.repo, "revision": model.revision, "version": model.version,
                "sha256_prefix": model.sha256[:12], "calibrated": model.calibration is not None,
            },
            "image": {"width": orig_w, "height": orig_h},
            "input_hw": [hw[0], hw[1]],
            "conf_threshold": conf_threshold,
            "detections": detections,
            "detections_count": len(detections),
            "tripwire": {
                "armed": tripwire_armed, "zone_defined": zone_defined,
                "breach": bool(breaches), "breach_count": len(breaches),
            },
            "threat_level": threat_level,
            "confidence_pct": confidence_pct,
            "summary": summary,
            "latency_ms": round(latency_ms, 3),
            "inference_ms": round(inference_ms, 3),
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }


_detector = VigilDetector()


def detect_image_bytes(
    image_bytes: bytes,
    feed_id: str = "UPLOAD",
    tripwire_armed: bool = True,
    zone_polygon: Optional[Sequence[Sequence[float]]] = None,
    conf_threshold: float = DEFAULT_CONF_THRESHOLD,
) -> Dict[str, Any]:
    return _detector.detect_image_bytes(image_bytes, feed_id, tripwire_armed, zone_polygon, conf_threshold)


def get_detector_info() -> Dict[str, Any]:
    return _detector.get_info()


def preload() -> None:
    """Warm ONNX Runtime session in background when VIGIL_PRELOAD_MODEL=1."""
    _detector._ensure_session()
