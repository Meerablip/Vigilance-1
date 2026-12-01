"""Baseline ladder on ``val`` (never test-dev), written to ``<reports>/baselines.json``.

    python -m ml.eval.run_baselines --data datasets/visdrone/visdrone.yaml \
        --ft-n artifacts/yolo11n/best.pt --ft-s artifacts/best.pt

Rungs (all scored by the same pipeline as the final model):
    0 empty_predictor          no detections: the floor
    1 zero_shot_coco_yolo11s   COCO yolo11s.pt, COCO classes mapped onto VisDrone, no fine-tuning
    2 finetuned_yolo11n        --ft-n
    3 finetuned_yolo11s        --ft-s
A rung whose weights are not supplied is recorded as ``status: not_run`` (never faked).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ml.constants import DEFAULT_IMGSZ, SEED, VISDRONE_CLASSES
from ml.eval import common as C

# COCO class id -> VisDrone class id. person->pedestrian only; COCO has no van / people / tricycle /
# awning-tricycle, so those classes score 0 by construction (reported, not hidden).
COCO_TO_VISDRONE = {0: 0, 1: 2, 2: 3, 3: 9, 5: 8, 7: 5}
COCO_NAMES = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


def _rung(idx: int, name: str, description: str, weights: Path | None, class_map=None, *, empty=False,
          samples=None, gts=None, imgsz=DEFAULT_IMGSZ, bootstrap_n=C.BOOTSTRAP_N, require_file=True) -> dict:
    entry = {"rung": idx, "name": name, "description": description,
             "weights": weights.name if weights else None, "weights_sha256": None}
    if not empty:
        if weights is None or (require_file and not weights.is_file()):
            entry.update(status="not_run", reason=f"weights not provided or not found: {weights}")
            return entry
        if weights.is_file():
            entry["weights_sha256"] = C.sha256_file(weights)
    preds = C.empty_predictions(len(gts)) if empty else \
        C.run_predictions(C.load_detector(weights, imgsz, class_map=class_map), samples, desc=name)
    metrics, _ = C.evaluate_predictions(preds, gts, bootstrap_n=bootstrap_n)
    entry.update(status="ok", metrics=metrics)
    return entry


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    C.add_run_args(p)
    p.add_argument("--coco-weights", type=Path, default=Path("yolo11s.pt"),
                   help="COCO-pretrained yolo11s (auto-downloaded by Ultralytics if absent)")
    p.add_argument("--ft-n", type=Path, default=None, help="fine-tuned yolo11n .pt/.onnx")
    p.add_argument("--ft-s", type=Path, default=None, help="fine-tuned yolo11s .pt/.onnx")
    p.add_argument("--imgsz", type=int, default=DEFAULT_IMGSZ)
    p.add_argument("--bootstrap-n", type=int, default=C.BOOTSTRAP_N)
    args = p.parse_args(argv)

    reports_dir, smoke = C.resolve_reports_dir(args.reports_dir, args.smoke_dir)
    samples, _ = C.load_split(args.data, "val")
    gts = C.load_gts(samples)
    kw = dict(samples=samples, gts=gts, imgsz=args.imgsz, bootstrap_n=args.bootstrap_n)

    rungs = [
        _rung(0, "empty_predictor", "Predicts nothing; the metric floor.", None, empty=True, **kw),
        _rung(1, "zero_shot_coco_yolo11s",
              "COCO-pretrained yolo11s, no fine-tuning; COCO classes mapped onto VisDrone "
              "(unmapped VisDrone classes score 0).", args.coco_weights, COCO_TO_VISDRONE,
              require_file=False, **kw),
        _rung(2, "finetuned_yolo11n", "yolo11n fine-tuned on VisDrone train.", args.ft_n, **kw),
        _rung(3, "finetuned_yolo11s", "yolo11s fine-tuned on VisDrone train.", args.ft_s, **kw),
    ]
    dm = C.data_manifest_path(args.data)
    out = C.write_json(reports_dir / "baselines.json", {
        "schema": 1, "generated_at_utc": C.utc_now(), "smoke": smoke, "split": "val", "n_images": len(samples),
        "imgsz": args.imgsz, "seed": SEED,
        "eval": {"conf_floor": C.EVAL_CONF, "nms_iou": C.NMS_IOU, "max_det": C.MAX_DET},
        "data_manifest_sha256": C.sha256_file(dm) if dm.is_file() else None,
        "coco_to_visdrone": {COCO_NAMES[k]: VISDRONE_CLASSES[v] for k, v in COCO_TO_VISDRONE.items()},
        "rungs": rungs,
    })
    for r in rungs:
        m = r.get("metrics")
        print(f"[baselines] rung {r['rung']} {r['name']}: " +
              (f"map50={m['map50']:.4f} map50_95={m['map50_95']:.4f}" if m else r["status"]))
    print(f"[baselines] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
