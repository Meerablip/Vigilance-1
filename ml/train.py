"""Train a YOLO11 detector on VisDrone and export reproducible ONNX artifacts.

    python -m ml.train --model yolo11s.pt --data datasets/visdrone/visdrone.yaml
    python -m ml.train --model yolo11n.pt --data /tmp/visdrone_smoke/visdrone.yaml \\
        --epochs 1 --imgsz 320 --batch 4 --device cpu --fraction 0.5   # smoke run

Writes best.pt, best.onnx, results.csv and run_meta.json into --out-dir.
Requires: ultralytics, onnx, onnxslim (ONNX simplify), onnxruntime (export check).
Never touches the test-dev split: it is only evaluated by ml/eval.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from ml.constants import DEFAULT_IMGSZ, SEED

REPO_ROOT = Path(__file__).resolve().parents[1]
ONNX_OPSET = 17
DEFAULT_HF_REPO = "thebenmerlin/Vigil"
HUB_FILES = ("best.pt", "best.onnx", "results.csv", "run_meta.json")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="yolo11s.pt", help="Ultralytics weights to fine-tune")
    p.add_argument("--data", default="datasets/visdrone/visdrone.yaml", help="dataset yaml from prepare_visdrone")
    p.add_argument("--epochs", type=int, default=50)
    p.add_argument("--imgsz", type=int, default=DEFAULT_IMGSZ)
    p.add_argument("--batch", type=int, default=-1, help="-1 = Ultralytics AutoBatch (CUDA only; CPU falls back to 16)")
    p.add_argument("--device", default=None, help="e.g. cpu, 0, 0,1 (default: auto)")
    p.add_argument("--fraction", type=float, default=1.0, help="fraction of the train set to use")
    p.add_argument("--lr0", type=float, default=0.001, help="initial LR; Ultralytics' 0.01 default is too high for explicit AdamW")
    p.add_argument("--project", default="runs/vigil")
    p.add_argument("--name", default="vigil-yolo11s")
    p.add_argument("--out-dir", default="artifacts", help="where best.pt/best.onnx/results.csv/run_meta.json are copied")
    p.add_argument("--resume", action="store_true", help="resume <project>/<name>/weights/last.pt")
    p.add_argument("--push-hub", action="store_true", help="upload artifacts to $HF_MODEL_REPO (needs HF_TOKEN)")
    p.add_argument("--dry-run-export", action="store_true", help="skip training; export --model weights to check the ONNX path")
    return p.parse_args(argv)


# --------------------------------------------------------------------------- helpers
def git_info() -> dict:
    def git(*cmd: str) -> str | None:
        try:
            out = subprocess.run(["git", *cmd], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10, check=True)
            return out.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None

    status = git("status", "--porcelain")
    return {"sha": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


def hardware_info() -> dict:
    info = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(), "cpu_count": os.cpu_count()}
    try:
        import torch

        info.update(
            torch=torch.__version__,
            cuda_available=torch.cuda.is_available(),
            gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
            mps_available=bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()),
        )
    except ImportError:
        pass
    return info


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def best_val_metrics(results, results_csv: Path) -> dict:
    """mAP50 / mAP50-95 of best.pt: final validation result, else the best row of results.csv."""
    rd = getattr(results, "results_dict", None) or {}
    map50, map5095, source = rd.get("metrics/mAP50(B)"), rd.get("metrics/mAP50-95(B)"), "final_validation"
    if (map50 is None or map5095 is None) and results_csv.is_file():  # e.g. multi-GPU parent process
        with results_csv.open() as fh:
            rows = [{k.strip(): v for k, v in row.items()} for row in csv.DictReader(fh)]
        if rows:
            fitness = lambda r: 0.1 * float(r["metrics/mAP50(B)"]) + 0.9 * float(r["metrics/mAP50-95(B)"])  # noqa: E731
            best = max(rows, key=fitness)
            map50, map5095, source = float(best["metrics/mAP50(B)"]), float(best["metrics/mAP50-95(B)"]), "results.csv"
    to_float = lambda v: None if v is None else float(v)  # noqa: E731
    return {"map50": to_float(map50), "map50_95": to_float(map5095), "source": source}


def verify_onnx(path: Path) -> dict | None:
    """Load the export with onnxruntime (CPU). Raises if the file is unusable."""
    try:
        import onnxruntime as ort
    except ImportError:
        print("[warn] onnxruntime not installed; skipping ONNX load check", file=sys.stderr)
        return None
    sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return {
        "inputs": [{"name": i.name, "shape": i.shape} for i in sess.get_inputs()],
        "outputs": [{"name": o.name, "shape": o.shape} for o in sess.get_outputs()],
    }


def push_to_hub(out_dir: Path, name: str, token: str) -> None:
    from huggingface_hub import HfApi

    repo = os.environ.get("HF_MODEL_REPO", DEFAULT_HF_REPO)
    HfApi(token=token).upload_folder(
        folder_path=str(out_dir),
        path_in_repo=f"runs/{name}",
        repo_id=repo,
        repo_type="model",
        allow_patterns=list(HUB_FILES),
        commit_message=f"Upload training artifacts: {name}",
    )
    print(f"[hub] uploaded {', '.join(HUB_FILES)} -> {repo}/runs/{name}")


# --------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = os.environ.get("HF_TOKEN")
    if args.push_hub and not token:
        raise SystemExit("--push-hub requires the HF_TOKEN environment variable")
    if not (args.dry_run_export or args.resume) and not Path(args.data).is_file():
        raise SystemExit(f"dataset yaml not found: {args.data} (run ml.data.prepare_visdrone first)")

    from ultralytics import YOLO  # deferred so --help stays fast

    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    results = None

    if args.dry_run_export:
        model = YOLO(args.model)
        best_pt, save_dir = Path(model.ckpt_path), None
    else:
        if args.resume:
            last = Path(args.project) / args.name / "weights" / "last.pt"
            if not last.is_file():
                raise SystemExit(f"cannot resume: {last} not found")
            model = YOLO(str(last))
            results = model.train(resume=True)
        else:
            model = YOLO(args.model)
            results = model.train(
                data=str(Path(args.data).resolve()),
                epochs=args.epochs,
                imgsz=args.imgsz,
                batch=args.batch,
                device=args.device,
                fraction=args.fraction,
                project=str(Path(args.project).resolve()),
                name=args.name,
                optimizer="AdamW",
                lr0=args.lr0,
                close_mosaic=10,
                flipud=0.0,
                scale=0.5,
                copy_paste=0.0,
                seed=SEED,
                val=True,
            )
        save_dir = Path(model.trainer.save_dir)
        best_pt = save_dir / "weights" / "best.pt"
        if not best_pt.is_file():
            best_pt = save_dir / "weights" / "last.pt"
    train_seconds = time.monotonic() - t0

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_pt, out_dir / "best.pt")  # copied first so weights survive an export failure
    results_csv = save_dir / "results.csv" if save_dir else None
    if results_csv and results_csv.is_file():
        shutil.copy2(results_csv, out_dir / "results.csv")

    # Export on CPU: deterministic fp32 graph regardless of the training device.
    exported = Path(YOLO(str(best_pt)).export(format="onnx", imgsz=args.imgsz, opset=ONNX_OPSET, simplify=True, device="cpu"))
    onnx_io = verify_onnx(exported)
    shutil.copy2(exported, out_dir / "best.onnx")

    metrics = best_val_metrics(results, results_csv) if results_csv else {"map50": None, "map50_95": None, "source": "dry_run_export"}
    git = git_info()
    import ultralytics

    meta = {
        "args": vars(args),
        "hardware": hardware_info(),
        "git_sha": git["sha"],
        "git_dirty": git["dirty"],
        "ultralytics_version": ultralytics.__version__,
        "started_at_utc": started.isoformat(timespec="seconds"),
        "duration_sec": round(time.monotonic() - t0, 1),
        "train_duration_sec": round(train_seconds, 1),
        "best_val_map50": metrics["map50"],
        "best_val_map50_95": metrics["map50_95"],
        "metrics_source": metrics["source"],
        "onnx": {"opset": ONNX_OPSET, "imgsz": args.imgsz, "simplify": True, "io": onnx_io},
        "artifacts": {
            f.name: {"bytes": f.stat().st_size, "sha256": sha256(f)}
            for f in sorted(out_dir.iterdir())
            if f.name in HUB_FILES and f.name != "run_meta.json"
        },
    }
    (out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"[done] artifacts in {out_dir.resolve()}: {sorted(p.name for p in out_dir.iterdir())}")
    print(f"[done] best val mAP50={metrics['map50']} mAP50-95={metrics['map50_95']} ({metrics['source']})")

    if args.push_hub:
        push_to_hub(out_dir, args.name, token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
