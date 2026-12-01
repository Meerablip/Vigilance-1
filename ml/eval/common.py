"""Shared, deterministic evaluation helpers for the Vigil P3 tooling.

Every metric in ``ml/reports/*.json`` is produced here, through ONE pipeline for both PyTorch and
ONNX weights so that a PT-vs-ONNX difference can only come from the export:

    letterbox (square, pad 114, INTER_LINEAR) -> raw model output [1, 4+nc, N]
    -> argmax class per anchor -> class-aware greedy NMS (IoU 0.45, <=300 dets)    (mirrors vigil_detector)

Metrics: COCO-style greedy IoU matching, COCO-style 101-point AP (same as Ultralytics 8.4 compute_ap), mean over the
classes that have ground truth. Size buckets follow COCO (out-of-bucket GT / unmatched out-of-bucket
predictions are ignored). Bootstrap CI resamples images with replacement (fixed seed).

Smoke runs (``--smoke-dir``) write ONLY under that directory and never touch the ``test-dev`` guard.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from ml.constants import DEFAULT_IMGSZ, SEED, VISDRONE_CLASSES

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORTS_DIR = REPO_ROOT / "ml" / "reports"
DEFAULT_DATA_YAML = Path("datasets/visdrone/visdrone.yaml")

NC = len(VISDRONE_CLASSES)
EVAL_CONF = 0.001            # prediction floor for AP / calibration (not an operating point)
NMS_IOU = 0.45               # mirrors backend NMS_IOU_THRESHOLD
MAX_PRE_NMS = 1000
MAX_DET = 300
LETTERBOX_COLOR = 114
IOU_THRS = np.linspace(0.5, 0.95, 10)
N_THR = len(IOU_THRS)
CALIB_MIN_CONF = 0.05        # predictions below this raw score are not used for ECE / isotonic fit
BOOTSTRAP_N = 1000
BOOTSTRAP_LEVEL = 0.95
PARITY_TOLERANCE = 0.005
DEFAULT_SERVING_CONF = 0.25  # mirrors backend DEFAULT_CONF_THRESHOLD; fallback if no F1 > 0 on val
SIZE_BUCKETS = {             # px^2 of the box in the ORIGINAL image; lo <= area < hi
    "small": (0.0, 32.0 ** 2),
    "medium": (32.0 ** 2, 96.0 ** 2),
    "large": (96.0 ** 2, float("inf")),
}
TEST_GUARD_FILE = "test_touched.json"
_R101 = np.linspace(0.0, 1.0, 101)


# --------------------------------------------------------------------------- small utilities
def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def git_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _clean(obj):
    """JSON-safe copy: numpy -> python, NaN/inf -> None, floats rounded to 6 dp (stable diffs)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, np.generic):
        return _clean(obj.item())
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, float):
        return None if not math.isfinite(obj) else round(obj, 6)
    return obj


def write_json(path: str | Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(obj), indent=2, allow_nan=False) + "\n")
    return path


def read_json(path: str | Path):
    return json.loads(Path(path).read_text())


def environment_info() -> dict:
    info = {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
            "cpu_count": os.cpu_count(), "numpy": np.__version__, "opencv": cv2.__version__}
    for mod in ("onnxruntime", "torch", "ultralytics"):
        try:
            info[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001 - optional in render/publish-only environments
            info[mod] = None
    return info


def add_run_args(p, *, data: bool = True) -> None:
    if data:
        p.add_argument("--data", type=Path, default=DEFAULT_DATA_YAML, help="visdrone.yaml from prepare_visdrone")
    p.add_argument("--reports-dir", type=Path, default=None, help=f"default {DEFAULT_REPORTS_DIR}")
    p.add_argument("--smoke-dir", type=Path, default=None,
                   help="smoke mode: write ONLY under <dir>/reports, skip the test-dev guard, never publish")


def resolve_reports_dir(reports_dir: Path | None, smoke_dir: Path | None) -> tuple[Path, bool]:
    """Return ``(reports_dir, smoke)``. Smoke runs are fully isolated from ``ml/reports``."""
    if smoke_dir is not None:
        if reports_dir is not None:
            raise SystemExit("--smoke-dir and --reports-dir are mutually exclusive")
        root = Path(smoke_dir).resolve()
        if root == DEFAULT_REPORTS_DIR.resolve() or DEFAULT_REPORTS_DIR.resolve() in root.parents:
            raise SystemExit("--smoke-dir must not be inside the real ml/reports directory")
        out = root / "reports"
    else:
        out = Path(reports_dir or DEFAULT_REPORTS_DIR).resolve()
    out.mkdir(parents=True, exist_ok=True)
    return out, smoke_dir is not None


# --------------------------------------------------------------------------- test-dev guard
class SingleLookViolation(RuntimeError):
    """test-dev would be evaluated more than once."""


def check_test_guard(reports_dir: str | Path, force: bool = False, allow_smoke: bool = False) -> dict:
    """Enforce the ``test-dev`` single look via ``<reports_dir>/test_touched.json``.

    * ``allow_smoke=True``  -> skipped: nothing is read or written (smoke runs are isolated).
    * first call            -> record created atomically (``O_EXCL``), status ``first_look``.
    * later calls           -> :class:`SingleLookViolation` unless ``force`` (status ``forced``; the
                               previous looks are kept in ``previous`` as an audit trail).
    Call it AFTER all inputs are validated and right BEFORE the first test-dev inference.
    """
    if allow_smoke:
        return {"status": "skipped_smoke", "path": None}
    path = Path(reports_dir) / TEST_GUARD_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"split": "test-dev", "touched_at_utc": utc_now(), "git_sha": git_sha(), "forced": bool(force),
              "post_final_uses": []}
    if path.exists():
        prev = read_json(path)
        if not force:
            raise SingleLookViolation(
                f"test-dev was already evaluated at {prev.get('touched_at_utc')} ({path}). "
                "Refusing a second look; pass --force only for a documented re-evaluation."
            )
        record["previous"] = [*prev.get("previous", []),
                              {k: prev.get(k) for k in ("touched_at_utc", "git_sha", "forced")}]
        write_json(path, record)
        return {"status": "forced", "path": str(path), "record": record}
    try:
        with open(path, "x") as fh:
            fh.write(json.dumps(record, indent=2) + "\n")
    except FileExistsError as exc:  # lost a race with another process
        raise SingleLookViolation(f"test-dev guard {path} was created concurrently") from exc
    return {"status": "first_look", "path": str(path), "record": record}


def record_test_use(reports_dir: str | Path, purpose: str, allow_smoke: bool = False) -> dict | None:
    """Post-final descriptive analyses (e.g. robustness) must follow ``evaluate_final`` and are logged."""
    if allow_smoke:
        return None
    path = Path(reports_dir) / TEST_GUARD_FILE
    if not path.is_file():
        raise SingleLookViolation(f"{path} not found: run ml.eval.evaluate_final first ('{purpose}' is post-final).")
    rec = read_json(path)
    rec.setdefault("post_final_uses", []).append({"purpose": purpose, "at_utc": utc_now()})
    write_json(path, rec)
    return rec


# --------------------------------------------------------------------------- data
@dataclass(frozen=True)
class Sample:
    image: Path
    label: Path


@dataclass
class GT:
    boxes: np.ndarray   # [m, 4] xyxy px (original image)
    cls: np.ndarray     # [m] int


@dataclass
class Pred:
    boxes: np.ndarray   # [n, 4] xyxy px (original image)
    conf: np.ndarray    # [n]
    cls: np.ndarray     # [n] int in VISDRONE_CLASSES space


def _label_path(image: Path) -> Path:
    parts = list(image.parts)
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] == "images":
            parts[i] = "labels"
            break
    return Path(*parts).with_suffix(".txt")


def load_split(data_yaml: str | Path, split: str, allow_smoke: bool = False) -> tuple[list[Sample], str | None]:
    """Resolve ``val`` / ``test-dev`` to ordered samples. Returns ``(samples, note)``.

    ``test-dev`` falls back to ``val`` only in smoke mode when the yaml has no ``test`` entry.
    """
    import yaml

    data_yaml = Path(data_yaml)
    if not data_yaml.is_file():
        raise SystemExit(f"dataset yaml not found: {data_yaml} (run ml.data.prepare_visdrone)")
    cfg = yaml.safe_load(data_yaml.read_text())
    root = Path(cfg.get("path") or data_yaml.parent)
    key, note = {"val": "val", "test-dev": "test", "test": "test"}[split], None
    if key not in cfg:
        if key == "test" and allow_smoke and "val" in cfg:
            key, note = "val", "smoke: 'test' split not prepared, reusing 'val'"
        else:
            raise SystemExit(f"split '{split}' is not in {data_yaml}; prepare it with ml.data.prepare_visdrone")
    entry = Path(cfg[key])
    entry = entry if entry.is_absolute() else root / entry
    if entry.is_dir():
        images = sorted(entry.glob("*.jpg"))
    elif entry.is_file():
        images = [Path(line.strip()) for line in entry.read_text().splitlines() if line.strip()]
    else:
        raise SystemExit(f"{key} entry does not exist: {entry}")
    if not images:
        raise SystemExit(f"no images found for split '{split}' ({entry})")
    return [Sample(img, _label_path(img)) for img in images], note


def load_gts(samples: list[Sample]) -> list[GT]:
    from PIL import Image

    gts = []
    for s in samples:
        with Image.open(s.image) as im:
            w, h = im.size
        rows = []
        if s.label.is_file():
            for line in s.label.read_text().splitlines():
                parts = line.split()
                if len(parts) >= 5:
                    c, cx, cy, bw, bh = int(parts[0]), *(float(v) for v in parts[1:5])
                    rows.append((c, (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h))
        arr = np.asarray(rows, dtype=np.float64).reshape(-1, 5)
        gts.append(GT(arr[:, 1:], arr[:, 0].astype(np.int64)))
    return gts


def data_manifest_path(data_yaml: str | Path) -> Path:
    return Path(data_yaml).parent / "data_manifest.json"


# --------------------------------------------------------------------------- inference
def letterbox(img_bgr: np.ndarray, hw: tuple[int, int]) -> tuple[np.ndarray, float, tuple[int, int]]:
    th, tw = hw
    h, w = img_bgr.shape[:2]
    scale = min(th / h, tw / w)
    nw, nh = min(tw, max(1, int(round(w * scale)))), min(th, max(1, int(round(h * scale))))
    resized = img_bgr if (nw, nh) == (w, h) else cv2.resize(img_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    px, py = (tw - nw) // 2, (th - nh) // 2
    canvas = np.full((th, tw, 3), LETTERBOX_COLOR, dtype=np.uint8)
    canvas[py:py + nh, px:px + nw] = resized
    return canvas, float(scale), (px, py)


def to_tensor(canvas_bgr: np.ndarray) -> np.ndarray:
    rgb = cv2.cvtColor(canvas_bgr, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None]
    return np.ascontiguousarray(rgb, dtype=np.float32) / 255.0


def nms(boxes: np.ndarray, scores: np.ndarray, cls: np.ndarray, iou_thresh: float = NMS_IOU) -> np.ndarray:
    """Class-aware greedy NMS (same algorithm as backend ``run_nms``). Returns kept indices, best first."""
    if boxes.shape[0] == 0:
        return np.empty((0,), dtype=np.int64)
    span = float(boxes.max() - boxes.min()) + 1.0
    work = boxes + (cls.astype(np.float32) * span)[:, None]
    x1, y1, x2, y2 = work[:, 0], work[:, 1], work[:, 2], work[:, 3]
    areas = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    order = np.argsort(-scores, kind="stable")
    keep: list[int] = []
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


def decode(output: np.ndarray, conf_thr: float, scale: float, pad: tuple[int, int],
           orig_hw: tuple[int, int], class_map: dict[int, int] | None = None) -> Pred:
    """Raw ``[1, 4+nc, N]`` -> :class:`Pred` in original-image pixels.

    ``class_map`` (source class id -> VisDrone id) is for the zero-shot COCO baseline: only mapped
    source classes can win the per-anchor argmax; everything else is invisible to the evaluation.
    """
    arr = np.asarray(output, dtype=np.float32)
    arr = arr[0] if arr.ndim == 3 else arr
    if arr.ndim != 2:
        raise RuntimeError(f"unexpected model output shape {tuple(np.asarray(output).shape)}")
    if arr.shape[0] > arr.shape[1]:
        arr = arr.T
    cand = arr.T  # [N, 4+nc]
    scores = cand[:, 4:]
    rows = np.arange(cand.shape[0])
    if class_map:
        cols = np.asarray(sorted(class_map), dtype=np.int64)
        sub = scores[:, cols]
        k = sub.argmax(axis=1)
        conf, cls = sub[rows, k], np.asarray([class_map[int(c)] for c in cols], dtype=np.int64)[k]
    else:
        if scores.shape[1] != NC:
            raise RuntimeError(f"model has {scores.shape[1]} classes, expected {NC}")
        cls = scores.argmax(axis=1).astype(np.int64)
        conf = scores[rows, cls]
    mask = conf >= conf_thr
    cand, cls, conf = cand[mask], cls[mask], conf[mask]
    empty = Pred(np.empty((0, 4)), np.empty((0,)), np.empty((0,), dtype=np.int64))
    if conf.size == 0:
        return empty
    if conf.size > MAX_PRE_NMS:
        top = np.argsort(-conf, kind="stable")[:MAX_PRE_NMS]
        cand, cls, conf = cand[top], cls[top], conf[top]
    cx, cy, w, h = cand[:, 0], cand[:, 1], cand[:, 2], cand[:, 3]
    xyxy = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    keep = nms(xyxy, conf, cls)[:MAX_DET]
    boxes = xyxy[keep].astype(np.float64)
    oh, ow = orig_hw
    boxes[:, [0, 2]] = np.clip((boxes[:, [0, 2]] - pad[0]) / scale, 0, ow)
    boxes[:, [1, 3]] = np.clip((boxes[:, [1, 3]] - pad[1]) / scale, 0, oh)
    ok = ((boxes[:, 2] - boxes[:, 0]) > 1e-3) & ((boxes[:, 3] - boxes[:, 1]) > 1e-3)
    return Pred(boxes[ok], conf[keep][ok].astype(np.float64), cls[keep][ok].astype(np.int64))


EVAL_DEVICE_ENV = "VIGIL_EVAL_DEVICE"
_DEVICES = ("cpu", "auto", "cuda")


def requested_device(device: str | None = None) -> str:
    """``cpu`` (default) | ``auto`` | ``cuda``. ``None`` reads ``$VIGIL_EVAL_DEVICE`` (unset -> ``cpu``).

    GPU is strictly opt-in: unit/parity tests and local runs stay on the CPU unless the environment asks otherwise
    (the Kaggle eval kernel sets ``VIGIL_EVAL_DEVICE=auto``).
    """
    d = (device if device is not None else os.getenv(EVAL_DEVICE_ENV) or "cpu").strip().lower()
    if d not in _DEVICES:
        raise SystemExit(f"invalid eval device {d!r}; expected one of {', '.join(_DEVICES)}")
    return d


def _cuda_available(backend: str) -> bool:
    """Is CUDA usable by this backend (``onnx`` -> ORT CUDAExecutionProvider, ``torch`` -> torch.cuda)?"""
    try:
        if backend == "onnx":
            import onnxruntime as ort

            return "CUDAExecutionProvider" in ort.get_available_providers()
        import torch

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001 - a broken GPU stack must never break CPU evaluation
        return False


def resolve_device(device: str | None, backend: str) -> str:
    """Resolve to ``"cpu"`` or ``"cuda"``. ``auto`` falls back to CPU; an explicit ``cuda`` must be available."""
    d = requested_device(device)
    if d == "cpu":
        return "cpu"
    if _cuda_available(backend):
        return "cuda"
    if d == "cuda":
        raise SystemExit(f"{EVAL_DEVICE_ENV}=cuda requested but CUDA is not available for {backend}")
    return "cpu"


class OnnxDetector:
    kind = "onnx"

    def __init__(self, path: str | Path, threads: int | None = None, class_map: dict[int, int] | None = None,
                 device: str | None = None):
        import onnxruntime as ort

        want = resolve_device(device, "onnx")
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        if threads:
            opts.intra_op_num_threads = int(threads)
        if want == "cuda":
            try:  # ORT >= 1.21: load the CUDA/cuDNN DLLs the wheel needs (e.g. the ones bundled with torch)
                ort.preload_dlls()
            except Exception:  # noqa: BLE001 - older ORT / nothing to preload
                pass
            try:  # no TF32: keep the GPU numerics as close to the CPU (and to torch, see below) as possible
                self.session = ort.InferenceSession(str(path), sess_options=opts, providers=[
                    ("CUDAExecutionProvider", {"use_tf32": 0}), "CPUExecutionProvider"])
            except Exception:  # noqa: BLE001 - option not supported by this ORT build
                self.session = ort.InferenceSession(str(path), sess_options=opts,
                                                    providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        else:
            self.session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.providers = list(self.session.get_providers())
        self.device = "cuda" if "CUDAExecutionProvider" in self.providers else "cpu"
        if want == "cuda":
            if self.device != "cuda" and requested_device(device) == "cuda":
                raise SystemExit(f"CUDAExecutionProvider failed to load for {path}; providers={self.providers}")
            print(f"[eval] onnx providers={self.providers}", file=sys.stderr)
        inp = self.session.get_inputs()[0]
        h, w = inp.shape[2], inp.shape[3]
        if not (isinstance(h, int) and isinstance(w, int) and h > 0 and w > 0):
            raise SystemExit(f"{path} has dynamic input axes; export a static model with ml.export_onnx")
        self.input_name, self.input_hw, self.class_map = inp.name, (h, w), class_map

    def forward(self, tensor: np.ndarray) -> np.ndarray:
        return self.session.run(None, {self.input_name: tensor})[0]


class TorchDetector:
    kind = "pt"

    def __init__(self, path: str | Path, imgsz: int, class_map: dict[int, int] | None = None,
                 device: str | None = None):
        import torch
        from ultralytics import YOLO

        self._torch = torch
        self.device = resolve_device(device, "torch")
        net = YOLO(str(path)).model.float().eval()
        try:
            net = net.fuse(verbose=False)  # same Conv+BN fusion the ONNX export applies
        except Exception:  # noqa: BLE001 - fusing is an optimisation only
            pass
        if self.device == "cuda":
            torch.backends.cudnn.allow_tf32 = False       # fp32 convs/matmuls like the CPU path and ORT (use_tf32=0)
            torch.backends.cuda.matmul.allow_tf32 = False
            net = net.to("cuda")
            print("[eval] torch device=cuda", file=sys.stderr)
        self.net, self.input_hw, self.class_map = net, (int(imgsz), int(imgsz)), class_map

    def forward(self, tensor: np.ndarray) -> np.ndarray:
        with self._torch.inference_mode():
            out = self.net(self._torch.from_numpy(tensor).to(self.device))
        out = out[0] if isinstance(out, (list, tuple)) else out
        return out.cpu().numpy()


def load_detector(path: str | Path, imgsz: int = DEFAULT_IMGSZ, threads: int | None = None,
                  class_map: dict[int, int] | None = None, device: str | None = None):
    """``device``: ``None`` -> ``$VIGIL_EVAL_DEVICE`` (default ``cpu``); see :func:`requested_device`."""
    if str(path).lower().endswith(".onnx"):
        return OnnxDetector(path, threads=threads, class_map=class_map, device=device)
    return TorchDetector(path, imgsz, class_map=class_map, device=device)


def predict_image(det, img_bgr: np.ndarray, conf: float = EVAL_CONF) -> Pred:
    canvas, scale, pad = letterbox(img_bgr, det.input_hw)
    return decode(det.forward(to_tensor(canvas)), conf, scale, pad, img_bgr.shape[:2], det.class_map)


def run_predictions(det, samples: list[Sample], conf: float = EVAL_CONF, desc: str = "") -> list[Pred]:
    preds = []
    for k, s in enumerate(samples, 1):
        img = cv2.imread(str(s.image), cv2.IMREAD_COLOR)
        if img is None:
            raise SystemExit(f"cannot read image {s.image}")
        preds.append(predict_image(det, img, conf))
        if k % 100 == 0 or k == len(samples):
            print(f"  [{desc or det.kind}] {k}/{len(samples)}", file=sys.stderr)
    return preds


def empty_predictions(n: int) -> list[Pred]:
    return [Pred(np.empty((0, 4)), np.empty((0,)), np.empty((0,), dtype=np.int64)) for _ in range(n)]


# --------------------------------------------------------------------------- matching / AP
def box_iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a, b = a[:, None, :], b[None, :, :]
    iw = np.clip(np.minimum(a[..., 2], b[..., 2]) - np.maximum(a[..., 0], b[..., 0]), 0, None)
    ih = np.clip(np.minimum(a[..., 3], b[..., 3]) - np.maximum(a[..., 1], b[..., 1]), 0, None)
    inter = iw * ih
    area_a = (a[..., 2] - a[..., 0]) * (a[..., 3] - a[..., 1])
    area_b = (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])
    return inter / np.maximum(area_a + area_b - inter, 1e-9)


def _box_area(b: np.ndarray) -> np.ndarray:
    return (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])


def _match_image(pb, pk, g: GT, g_ign: np.ndarray, p_in_range: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Greedy COCO matching of conf-sorted predictions at every IoU threshold at once."""
    n = len(pb)
    tp = np.zeros((n, N_THR), dtype=bool)
    ign = np.zeros((n, N_THR), dtype=bool)
    if n == 0:
        return tp, ign
    if len(g.boxes) == 0:
        ign[:] = ~p_in_range[:, None]
        return tp, ign
    iou = np.where(pk[:, None] == g.cls[None, :], box_iou(pb, g.boxes), 0.0)
    matched = np.zeros((N_THR, len(g.boxes)), dtype=bool)
    bonus = (~g_ign).astype(np.float64) * 10.0  # prefer non-ignored GT, then highest IoU
    arange_t = np.arange(N_THR)
    for i in range(n):
        r = iou[i]
        cand = (r[None, :] >= IOU_THRS[:, None]) & ~matched
        if not cand.any():
            continue
        best = np.where(cand, r[None, :] + bonus[None, :], -1.0).argmax(axis=1)
        rows = np.nonzero(cand[arange_t, best])[0]
        matched[rows, best[rows]] = True
        hit_ign = g_ign[best[rows]]
        tp[i, rows] = ~hit_ign
        ign[i, rows] = hit_ign
    ign |= ~(tp | ign) & ~p_in_range[:, None]  # unmatched predictions outside the size range are ignored
    return tp, ign


@dataclass
class Matches:
    conf: np.ndarray
    cls: np.ndarray
    img: np.ndarray
    tp: np.ndarray            # [P, T]
    ign: np.ndarray           # [P, T]
    gt_count: np.ndarray      # [I, NC] non-ignored ground truth
    n_images: int
    _by_class: list = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        for c in range(NC):
            idx = np.nonzero(self.cls == c)[0]
            idx = idx[np.argsort(-self.conf[idx], kind="stable")]
            self._by_class.append((self.img[idx], self.tp[idx], ~self.ign[idx]))


def match_dataset(preds: list[Pred], gts: list[GT], area_rng: tuple[float, float] | None = None) -> Matches:
    lo, hi = area_rng if area_rng else (0.0, float("inf"))
    confs, clss, imgs, tps, igns = [], [], [], [], []
    gt_count = np.zeros((len(gts), NC), dtype=np.float64)
    for i, (p, g) in enumerate(zip(preds, gts)):
        order = np.argsort(-p.conf, kind="stable")
        pb, pc, pk = p.boxes[order], p.conf[order], p.cls[order]
        g_area, p_area = _box_area(g.boxes), _box_area(pb)
        g_ign = ~((g_area >= lo) & (g_area < hi)) if area_rng else np.zeros(len(g.boxes), dtype=bool)
        p_in = ((p_area >= lo) & (p_area < hi)) if area_rng else np.ones(len(pb), dtype=bool)
        tp, ign = _match_image(pb, pk, g, g_ign, p_in)
        confs.append(pc), clss.append(pk), imgs.append(np.full(len(pb), i)), tps.append(tp), igns.append(ign)
        gt_count[i] = np.bincount(g.cls[~g_ign], minlength=NC)[:NC]
    cat = lambda xs, shape, dt: np.concatenate(xs) if xs else np.empty(shape, dtype=dt)  # noqa: E731
    return Matches(cat(confs, (0,), float), cat(clss, (0,), np.int64), cat(imgs, (0,), np.int64),
                   cat(tps, (0, N_THR), bool), cat(igns, (0, N_THR), bool), gt_count, len(gts))


def _ap(tpw: np.ndarray, fpw: np.ndarray, n_gt: float) -> float:
    """COCO AP: mean over 101 recall thresholds of the precision envelope at the first detection reaching
    that recall (0 beyond the maximum recall). Identical to ``ultralytics.utils.metrics.compute_ap``."""
    ctp, cfp = np.cumsum(tpw), np.cumsum(fpw)
    rec = ctp / n_gt
    prec = ctp / np.maximum(ctp + cfp, 1e-12)
    env = np.maximum.accumulate(prec[::-1])[::-1]
    idx = np.searchsorted(rec, _R101, side="left")
    ok = idx < rec.size
    q = np.zeros(_R101.size)
    q[ok] = env[idx[ok]]
    return float(q.mean())


def ap_table(m: Matches, weights: np.ndarray | None = None, thr_idx=range(N_THR)) -> np.ndarray:
    """AP per class and IoU threshold, ``[NC, len(thr_idx)]``; NaN where a class has no ground truth."""
    thr_idx = list(thr_idx)
    w_img = np.ones(m.n_images) if weights is None else weights
    n_gt = w_img @ m.gt_count
    out = np.full((NC, len(thr_idx)), np.nan)
    for c in range(NC):
        if n_gt[c] <= 0:
            continue
        img, tp, keep = m._by_class[c]
        if img.size == 0:
            out[c] = 0.0
            continue
        w = w_img[img]
        for j, t in enumerate(thr_idx):
            k, hit = keep[:, t], tp[:, t]
            out[c, j] = _ap(w * (hit & k), w * (~hit & k), n_gt[c])
    return out


def _nanmean(a: np.ndarray) -> float | None:
    a = a[np.isfinite(a)]
    return float(a.mean()) if a.size else None


def bootstrap_ci(m: Matches, n_boot: int = BOOTSTRAP_N, seed: int = SEED, level: float = BOOTSTRAP_LEVEL) -> dict:
    """Percentile CI of map50 / map50_95 over ``n_boot`` image resamples (with replacement, fixed seed)."""
    rng = np.random.default_rng(seed)
    m50, m5095 = [], []
    for _ in range(n_boot):
        w = np.bincount(rng.integers(0, m.n_images, m.n_images), minlength=m.n_images).astype(np.float64)
        ap = ap_table(m, weights=w)
        m50.append(_nanmean(ap[:, 0]))
        m5095.append(_nanmean(ap))
    lo_q, hi_q = (1 - level) / 2 * 100, (1 + level) / 2 * 100
    pct = lambda xs: {"lo": float(np.nanpercentile(xs, lo_q)), "hi": float(np.nanpercentile(xs, hi_q))}  # noqa: E731
    return {"n_resamples": n_boot, "seed": seed, "level": level, "map50": pct(m50), "map50_95": pct(m5095)}


def evaluate_predictions(preds: list[Pred], gts: list[GT], bootstrap_n: int = BOOTSTRAP_N,
                         buckets: bool = True, seed: int = SEED) -> tuple[dict, Matches]:
    m = match_dataset(preds, gts)
    ap = ap_table(m)
    out = {
        "n_images": len(gts),
        "n_gt": int(m.gt_count.sum()),
        "n_predictions": int(m.conf.size),
        "map50": _nanmean(ap[:, 0]),
        "map50_95": _nanmean(ap),
        "per_class_ap50": {name: (None if np.isnan(ap[c, 0]) else float(ap[c, 0]))
                           for c, name in enumerate(VISDRONE_CLASSES)},
    }
    if buckets:
        out["size_buckets"] = {}
        for name, rng_px2 in SIZE_BUCKETS.items():
            mb = match_dataset(preds, gts, rng_px2)
            out["size_buckets"][name] = {"map50": _nanmean(ap_table(mb, thr_idx=[0])[:, 0]),
                                         "n_gt": int(mb.gt_count.sum())}
    if bootstrap_n:
        out["bootstrap_ci"] = bootstrap_ci(m, bootstrap_n, seed)
    return out, m


# --------------------------------------------------------------------------- operating point / calibration
def operating_point(m: Matches, conf_threshold: float) -> dict:
    """Pooled (class-agnostic) precision / recall / F1 at IoU 0.5 for raw score >= ``conf_threshold``."""
    n_gt = float(m.gt_count.sum())
    sel = m.conf >= conf_threshold
    n_pred, n_tp = int(sel.sum()), int(m.tp[sel, 0].sum())
    p = n_tp / n_pred if n_pred else 0.0
    r = n_tp / n_gt if n_gt else 0.0
    return {"conf_threshold": float(conf_threshold), "precision": p, "recall": r,
            "f1": 2 * p * r / (p + r) if p + r else 0.0, "n_predictions": n_pred, "n_tp": n_tp, "n_gt": int(n_gt)}


def select_conf_threshold(m: Matches, lo: float = 0.01, hi: float = 0.99, step: float = 0.01) -> dict:
    """Threshold on the raw score that maximises pooled F1 (IoU 0.5). Intended for ``val`` only."""
    grid = np.round(np.arange(lo, hi + step / 2, step), 4)
    ops = [operating_point(m, float(t)) for t in grid]
    best = max(ops, key=lambda o: o["f1"])  # first maximum -> lowest threshold on ties
    degenerate = best["f1"] <= 0.0
    if degenerate:
        best = operating_point(m, DEFAULT_SERVING_CONF)
    return {**best, "selected_on": "val", "degenerate": degenerate,
            "grid": {"lo": lo, "hi": hi, "step": step}}


def reliability(conf: np.ndarray, correct: np.ndarray, n_bins: int = 10) -> dict:
    """Equal-width reliability bins on [0, 1] and expected calibration error."""
    conf, correct = np.asarray(conf, dtype=np.float64), np.asarray(correct, dtype=np.float64)
    which = np.minimum((conf * n_bins).astype(int), n_bins - 1)
    bins, ece = [], 0.0
    for b in range(n_bins):
        sel = which == b
        n = int(sel.sum())
        entry = {"lo": b / n_bins, "hi": (b + 1) / n_bins, "n": n, "mean_conf": None, "accuracy": None}
        if n:
            entry["mean_conf"], entry["accuracy"] = float(conf[sel].mean()), float(correct[sel].mean())
            ece += n / conf.size * abs(entry["accuracy"] - entry["mean_conf"])
        bins.append(entry)
    return {"n": int(conf.size), "ece": float(ece) if conf.size else None, "bins": bins}


def apply_calibration(conf: np.ndarray, x, y) -> np.ndarray:
    """Exactly what the backend does: clamped piecewise-linear interpolation of the breakpoints."""
    return np.clip(np.interp(np.clip(conf, 0.0, 1.0), x, y), 0.0, 1.0)


def calibration_stats(m: Matches, x=None, y=None) -> dict:
    """ECE / reliability on predictions with raw score >= CALIB_MIN_CONF (IoU 0.5 correctness)."""
    sel = m.conf >= CALIB_MIN_CONF
    conf, correct = m.conf[sel], m.tp[sel, 0]
    if x is not None:
        conf = apply_calibration(conf, x, y)
    return reliability(conf, correct)


# --------------------------------------------------------------------------- latency
def benchmark_onnx_latency(onnx_path: str | Path, samples: list[Sample], runs: int = 100,
                           warmup: int = 10, threads: int = 2) -> dict:
    """Single-stream CPU latency. ``p50_ms/p95_ms`` time ``session.run`` only (the backend's
    ``inference_ms``); ``e2e_*`` additionally include letterbox, tensor conversion and decode.

    Always ``CPUExecutionProvider``: ``device="cpu"`` is forced here and ignores ``$VIGIL_EVAL_DEVICE``, so a
    GPU accuracy pass can never leak into the serving-latency numbers (the backend runs on CPU Basic)."""
    det = OnnxDetector(onnx_path, threads=threads, device="cpu")
    if det.providers != ["CPUExecutionProvider"]:
        raise RuntimeError(f"latency benchmark must run on CPUExecutionProvider only, got {det.providers}")
    imgs = [cv2.imread(str(s.image), cv2.IMREAD_COLOR) for s in samples[: min(len(samples), 16)]]
    prepared = [(letterbox(im, det.input_hw), im.shape[:2]) for im in imgs]
    tensors = [to_tensor(c) for (c, _, _), _ in prepared]
    for k in range(warmup):
        det.forward(tensors[k % len(tensors)])
    inf, e2e = [], []
    for k in range(runs):
        k %= len(imgs)
        t0 = time.perf_counter()
        canvas, scale, pad = letterbox(imgs[k], det.input_hw)
        tensor = to_tensor(canvas)
        t1 = time.perf_counter()
        out = det.forward(tensor)
        t2 = time.perf_counter()
        decode(out, DEFAULT_SERVING_CONF, scale, pad, imgs[k].shape[:2])
        t3 = time.perf_counter()
        inf.append((t2 - t1) * 1000.0)
        e2e.append((t3 - t0) * 1000.0)
    q = lambda xs, p: float(np.percentile(xs, p))  # noqa: E731
    return {"threads": threads, "provider": "CPUExecutionProvider", "input_hw": list(det.input_hw),
            "warmup": warmup, "runs": runs, "n_distinct_images": len(imgs),
            "p50_ms": q(inf, 50), "p95_ms": q(inf, 95), "mean_ms": float(np.mean(inf)),
            "e2e_p50_ms": q(e2e, 50), "e2e_p95_ms": q(e2e, 95),
            "ort_version": environment_info()["onnxruntime"],
            "platform": platform.platform(), "cpu_count": os.cpu_count()}
