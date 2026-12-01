"""Vigil VisDrone training on Kaggle. Self-contained: no repo imports.

Pipeline: pip install -> download + convert VisDrone2019-DET (train/val/test-dev)
-> train yolo11s (50 ep) -> export -> train yolo11n (40 ep) -> export.

Each model's artifacts are written as soon as it finishes, so a stopped run still keeps
every completed model:

    /kaggle/working/artifacts/
        data_manifest.json
        yolo11s/{best.pt,best.onnx,results.csv,val_metrics.json,run_meta.json}
        yolo11n/{...}

Fetch with:  kaggle kernels output gajananbarve/vigil-visdrone-train -p ./kaggle_out

Optional: add a Kaggle secret HF_TOKEN (and HF_MODEL_REPO, default thebenmerlin/Vigil) to also
upload each model to the Hub under runs/<model>/. Upload failures never fail the run.

Local dry run (CPU, ~1 min):  VIGIL_SMOKE=1 VIGIL_SKIP_PIP=1 python kaggle_train.py
test-dev is downloaded/converted for later evaluation but is never trained or validated on here.
VisDrone is non-commercial research data (AISKYEYE team, Tianjin University).
"""

import gc
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

# ----------------------------------------------------------------------------- config
SMOKE = os.environ.get("VIGIL_SMOKE") == "1"
SEED = 42
IMGSZ = 320 if SMOKE else 960
MODELS = [  # order matters: yolo11s artifacts must be saved first
    {"weights": "yolo11s.pt", "epochs": 1 if SMOKE else 50},
    {"weights": "yolo11n.pt", "epochs": 1 if SMOKE else 40},
]
SPLITS = ["val"] if SMOKE else ["train", "val", "test-dev"]
MAX_IMAGES = 24 if SMOKE else None
BATCH_PER_GPU = 8  # safe on 15 GB T4 at imgsz=960 in DDP; single GPU uses AutoBatch (-1)
LR0 = 0.001  # Ultralytics' 0.01 default is too high for explicit AdamW
ONNX_OPSET = 17
URL_TEMPLATE = "https://github.com/ultralytics/assets/releases/download/v0.0.0/VisDrone2019-DET-{split}.zip"
DEFAULT_HF_REPO = "thebenmerlin/Vigil"
NOTICE = (
    "VisDrone is provided by the AISKYEYE team (Tianjin University) for non-commercial academic "
    "research. Models trained on it may inherit that restriction; verify the dataset terms "
    "before any commercial use."
)

ON_KAGGLE = Path("/kaggle/working").is_dir()
WORK_DIR = Path("/kaggle/working") if ON_KAGGLE else Path("vigil_working").resolve()
# Scratch dataset lives outside /kaggle/working so it is not saved as kernel output.
SCRATCH = Path("/kaggle/tmp") if Path("/kaggle/tmp").is_dir() else Path("/tmp")
DATA_DIR = SCRATCH / ("visdrone_smoke" if SMOKE else "visdrone")
ARTIFACTS = WORK_DIR / "artifacts"
RUNS_DIR = WORK_DIR / "runs"

CLASSES = ["pedestrian", "people", "bicycle", "car", "van", "truck", "tricycle", "awning-tricycle", "bus", "motor"]
RAW_TO_YOLO = {str(i + 1): i for i in range(10)}  # raw 0 (ignored) and 11 (others) are dropped
COMPLETE_MARKER = ".complete"


def log(msg: str) -> None:
    print(f"[vigil] {msg}", flush=True)


def pip_install() -> None:
    pkgs = ["ultralytics", "onnx", "onnxruntime-gpu", "onnxslim", "huggingface_hub"]
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *pkgs])


# ----------------------------------------------------------------------------- dataset
def download(url: str, dest: Path, retries: int = 3) -> None:
    if dest.is_file():
        log(f"skip download, exists: {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            log(f"download {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "vigil-kaggle-train"})
            with urllib.request.urlopen(req, timeout=60) as resp, part.open("wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                shutil.copyfileobj(resp, fh, 1 << 20)
            if total and part.stat().st_size != total:
                raise OSError(f"truncated download: {part.stat().st_size} of {total} bytes")
            part.replace(dest)
            return
        except OSError as exc:
            part.unlink(missing_ok=True)
            if attempt == retries:
                raise RuntimeError(f"failed to download {url}: {exc}") from exc
            log(f"attempt {attempt} failed ({exc}); retrying")
            time.sleep(2 * attempt)


def extract_split(zip_path: Path, split_dir: Path, max_images) -> None:
    if (split_dir / COMPLETE_MARKER).is_file():
        log(f"skip extract, exists: {split_dir.name}")
        return
    prefix = split_dir.name + "/"
    with zipfile.ZipFile(zip_path) as zf:
        members = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(prefix):] if info.filename.startswith(prefix) else info.filename
            parts = PurePosixPath(rel).parts
            if not parts or rel.startswith("/") or ".." in parts:
                continue
            members[rel] = info
        wanted = sorted(r for r in members if r.startswith("images/") and r.endswith(".jpg"))
        if max_images is not None:
            wanted = wanted[:max_images]
            keep = set(wanted) | {f"annotations/{Path(r).stem}.txt" for r in wanted}
            members = {r: i for r, i in members.items() if r in keep}
        log(f"extract {zip_path.name}: {len(members)} files")
        for rel, info in members.items():
            target = split_dir / rel
            if target.is_file() and target.stat().st_size == info.file_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    if max_images is None:
        (split_dir / COMPLETE_MARKER).touch()


def convert_annotation(text: str, width: int, height: int, stats: dict) -> list:
    lines = []
    for raw in text.splitlines():
        parts = raw.strip().strip(",").split(",")
        if len(parts) < 6:
            if raw.strip():
                stats["malformed_rows"] += 1
            continue
        try:
            left, top, w, h = (float(v) for v in parts[:4])
        except ValueError:
            stats["malformed_rows"] += 1
            continue
        cls = RAW_TO_YOLO.get(parts[5].strip())
        if cls is None:
            stats["dropped_class"] += 1
            continue
        x1, y1 = min(max(left, 0.0), width), min(max(top, 0.0), height)
        x2, y2 = min(max(left + w, 0.0), width), min(max(top + h, 0.0), height)
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            stats["dropped_area"] += 1
            continue
        lines.append(
            f"{cls} {(x1 + x2) / 2 / width:.6f} {(y1 + y2) / 2 / height:.6f} "
            f"{(x2 - x1) / width:.6f} {(y2 - y1) / height:.6f}"
        )
        stats["per_class"][CLASSES[cls]] += 1
    return lines


def convert_split(split_dir: Path, root: Path, max_images):
    from PIL import Image

    images = sorted((split_dir / "images").glob("*.jpg"))
    if max_images is not None:
        images = images[:max_images]
    labels_dir = split_dir / "labels"
    labels_dir.mkdir(exist_ok=True)
    stats = {
        "images": len(images),
        "boxes": 0,
        "per_class": dict.fromkeys(CLASSES, 0),
        "dropped_class": 0,
        "dropped_area": 0,
        "malformed_rows": 0,
        "missing_annotations": 0,
    }
    paths, ann_digest = [], hashlib.sha256()
    for img in images:
        with Image.open(img) as im:
            width, height = im.size
        ann = split_dir / "annotations" / f"{img.stem}.txt"
        if ann.is_file():
            data = ann.read_bytes()
            ann_digest.update(ann.name.encode() + b"\0" + data)
            lines = convert_annotation(data.decode("utf-8", "replace"), width, height, stats)
        else:
            stats["missing_annotations"] += 1
            lines = []
        label = labels_dir / f"{img.stem}.txt"
        label.write_text("".join(line + "\n" for line in lines))
        paths += [img, label]
        stats["boxes"] += len(lines)
    rel = sorted(p.relative_to(root).as_posix() for p in paths)
    stats["sha256_paths"] = hashlib.sha256("\n".join(rel).encode()).hexdigest()
    stats["sha256_annotations"] = ann_digest.hexdigest()
    return stats, images


def prepare_dataset() -> Path:
    """Download + convert the configured splits; returns the dataset yaml path."""
    root = DATA_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "dataset": "VisDrone2019-DET",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "classes": CLASSES,
        "max_images": MAX_IMAGES,
        "source_urls": {s: URL_TEMPLATE.format(split=s) for s in SPLITS},
        "notice": NOTICE,
        "splits": {},
    }
    entries = {}
    for split in SPLITS:
        name = f"VisDrone2019-DET-{split}"
        download(URL_TEMPLATE.format(split=split), root / f"{name}.zip")
        extract_split(root / f"{name}.zip", root / name, MAX_IMAGES)
        stats, images = convert_split(root / name, root, MAX_IMAGES)
        manifest["splits"][split] = stats
        log(f"converted {split}: {stats['images']} images, {stats['boxes']} boxes")
        if MAX_IMAGES is None:
            entry = f"{name}/images"
        else:
            entry = f"{split}.txt"
            (root / entry).write_text("".join(f"{p}\n" for p in images))
        entries["test" if split == "test-dev" else split] = entry

    lines = [f"path: {json.dumps(str(root))}"]
    if "train" not in entries:  # smoke only
        entries = {"train": entries["val"], **entries}
    lines += [f"{k}: {json.dumps(v)}" for k, v in entries.items()]
    lines += ["names:"] + [f"  {i}: {n}" for i, n in enumerate(CLASSES)]
    yaml_path = root / "visdrone.yaml"
    yaml_path.write_text("\n".join(lines) + "\n")

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (root / "data_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    shutil.copy2(root / "data_manifest.json", ARTIFACTS / "data_manifest.json")
    return yaml_path


# ----------------------------------------------------------------------------- training
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def hardware_info(torch) -> dict:
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "torch": torch.__version__,
        "cuda_available": torch.cuda.is_available(),
        "gpus": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
    }


def verify_onnx(path: Path) -> dict:
    import onnxruntime as ort

    sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return {
        "inputs": [{"name": i.name, "shape": i.shape} for i in sess.get_inputs()],
        "outputs": [{"name": o.name, "shape": o.shape} for o in sess.get_outputs()],
    }


def hf_token():
    try:
        from kaggle_secrets import UserSecretsClient

        return UserSecretsClient().get_secret("HF_TOKEN")
    except Exception:  # not on Kaggle, or secret not attached
        return os.environ.get("HF_TOKEN")


def push_to_hub(folder: Path, name: str) -> None:
    token = hf_token()
    if not token:
        return
    try:
        from huggingface_hub import HfApi

        repo = os.environ.get("HF_MODEL_REPO", DEFAULT_HF_REPO)
        HfApi(token=token).upload_folder(
            folder_path=str(folder), path_in_repo=f"runs/{name}", repo_id=repo, repo_type="model",
            commit_message=f"Upload training artifacts: {name}",
        )
        log(f"uploaded {name} -> {repo}/runs/{name}")
    except Exception as exc:  # never lose a finished run over an upload problem
        log(f"HF upload skipped for {name}: {exc}")


def train_one(spec: dict, yaml_path: Path, device: str, n_gpu: int, torch) -> None:
    from ultralytics import YOLO

    name = Path(spec["weights"]).stem
    out = ARTIFACTS / name
    out.mkdir(parents=True, exist_ok=True)
    first_device = device.split(",")[0]
    batch = -1 if n_gpu < 2 else BATCH_PER_GPU * n_gpu
    started, t0 = datetime.now(timezone.utc), time.monotonic()
    log(f"=== {name}: {spec['epochs']} epochs, imgsz {IMGSZ}, device {device}, batch {batch} ===")

    model = YOLO(spec["weights"])
    model.train(
        data=str(yaml_path), epochs=spec["epochs"], imgsz=IMGSZ, batch=batch, device=device,
        fraction=0.5 if SMOKE else 1.0, project=str(RUNS_DIR), name=name, exist_ok=True,
        optimizer="AdamW", lr0=LR0, close_mosaic=10, flipud=0.0, scale=0.5, copy_paste=0.0,
        seed=SEED, val=True,
    )
    save_dir = Path(model.trainer.save_dir)
    best_pt = save_dir / "weights" / "best.pt"
    if not best_pt.is_file():
        best_pt = save_dir / "weights" / "last.pt"
    train_seconds = time.monotonic() - t0

    # Weights first, so they survive any later failure.
    shutil.copy2(best_pt, out / "best.pt")
    if (save_dir / "results.csv").is_file():
        shutil.copy2(save_dir / "results.csv", out / "results.csv")

    # Validate best.pt on a single device (DDP's parent process has no metrics of its own).
    del model
    gc.collect()
    torch.cuda.empty_cache()
    best = YOLO(str(best_pt))
    val = best.val(data=str(yaml_path), split="val", imgsz=IMGSZ, batch=16 if not SMOKE else 4,
                   device=first_device, plots=False)
    val_metrics = {
        "split": "val",
        "map50": float(val.box.map50),
        "map50_95": float(val.box.map),
        "precision": float(val.box.mp),
        "recall": float(val.box.mr),
        "per_class_map50_95": {val.names[int(c)]: float(v) for c, v in zip(val.box.ap_class_index, val.box.maps[val.box.ap_class_index])},
    }
    (out / "val_metrics.json").write_text(json.dumps(val_metrics, indent=2) + "\n")
    log(f"{name} val mAP50={val_metrics['map50']:.4f} mAP50-95={val_metrics['map50_95']:.4f}")

    exported = Path(best.export(format="onnx", imgsz=IMGSZ, opset=ONNX_OPSET, simplify=True, device="cpu"))
    onnx_io = verify_onnx(exported)
    shutil.copy2(exported, out / "best.onnx")

    import ultralytics

    meta = {
        "model": spec["weights"],
        "epochs": spec["epochs"],
        "imgsz": IMGSZ,
        "batch": batch,
        "device": device,
        "seed": SEED,
        "lr0": LR0,
        "smoke": SMOKE,
        "hardware": hardware_info(torch),
        "ultralytics_version": ultralytics.__version__,
        "started_at_utc": started.isoformat(timespec="seconds"),
        "train_duration_sec": round(train_seconds, 1),
        "duration_sec": round(time.monotonic() - t0, 1),
        "best_val_map50": val_metrics["map50"],
        "best_val_map50_95": val_metrics["map50_95"],
        "onnx": {"opset": ONNX_OPSET, "imgsz": IMGSZ, "simplify": True, "io": onnx_io},
        "artifacts": {f: {"bytes": (out / f).stat().st_size, "sha256": sha256(out / f)}
                      for f in ("best.pt", "best.onnx", "results.csv", "val_metrics.json") if (out / f).is_file()},
    }
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    log(f"{name} artifacts saved to {out}")
    push_to_hub(out, name)
    del best
    gc.collect()
    torch.cuda.empty_cache()


def main() -> int:
    if os.environ.get("VIGIL_SKIP_PIP") != "1":
        pip_install()
    import torch

    n_gpu = torch.cuda.device_count()
    device = "0,1" if n_gpu >= 2 else ("0" if n_gpu == 1 else "cpu")
    log(f"gpus detected: {n_gpu} -> device '{device}'; smoke={SMOKE}")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    yaml_path = prepare_dataset()

    failures = []
    for spec in MODELS:
        try:
            train_one(spec, yaml_path, device, n_gpu, torch)
        except Exception:
            traceback.print_exc()
            failures.append(spec["weights"])
            gc.collect()
            torch.cuda.empty_cache()
    log(f"finished; artifacts in {ARTIFACTS}; failed models: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
