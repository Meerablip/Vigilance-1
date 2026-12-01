"""Final, single-look evaluation on ``test-dev`` -> final.json, manifest.json, model_card.json.

    python -m ml.eval.evaluate_final --weights artifacts/best.pt --onnx artifacts/best.onnx \
        --data datasets/visdrone/visdrone.yaml

Order of operations (the test-dev guard is taken only after every input has been validated and the
val-selected threshold is known, so a trivial error cannot burn the single look):
    1 validate inputs + calibration.json (must belong to this ONNX)   2 val: select conf_threshold
    3 test_touched.json guard                                         4 test-dev: ONNX metrics + PT parity
    5 2-thread CPU latency                                            6 write reports
Parity: |pt_map50 - onnx_map50| > 0.005 fails (exit 1, final.json still written, nothing publishable)
unless --allow-parity-drift.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ml.constants import SEED, VISDRONE_CLASSES
from ml.eval import common as C


def _onnx_facts(path: Path) -> dict:
    import onnx

    model = onnx.load(str(path), load_external_data=False)
    opset = next((o.version for o in model.opset_import if o.domain in ("", "ai.onnx")), None)
    return {"opset": opset}


def _load_run_meta(weights: Path) -> dict:
    meta_path = weights.parent / "run_meta.json"
    if not meta_path.is_file():
        return {}
    meta = C.read_json(meta_path)
    args = meta.get("args") or meta
    return {"base_model": args.get("model"), "epochs": args.get("epochs"), "imgsz": args.get("imgsz"),
            "batch": args.get("batch"), "fraction": args.get("fraction", 0.5 if meta.get("smoke") else 1.0),
            "lr0": args.get("lr0"),
            "git_sha": meta.get("git_sha"), "git_dirty": meta.get("git_dirty", False),
            "ultralytics_version": meta.get("ultralytics_version"), "hardware": meta.get("hardware"),
            "started_at_utc": meta.get("started_at_utc"), "duration_sec": meta.get("duration_sec")}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    C.add_run_args(p)
    p.add_argument("--weights", type=Path, required=True, help="best.pt")
    p.add_argument("--onnx", type=Path, required=True, help="best.onnx (from ml.export_onnx)")
    p.add_argument("--force", action="store_true", help="allow a documented second test-dev look")
    p.add_argument("--allow-parity-drift", action="store_true")
    p.add_argument("--bootstrap-n", type=int, default=C.BOOTSTRAP_N)
    p.add_argument("--latency-runs", type=int, default=100)
    p.add_argument("--latency-warmup", type=int, default=10)
    p.add_argument("--threads", type=int, default=None, help="ORT threads for accuracy passes (latency is fixed at 2)")
    args = p.parse_args(argv)

    # ---- 1. validate (nothing below touches test-dev)
    reports_dir, smoke = C.resolve_reports_dir(args.reports_dir, args.smoke_dir)
    for f in (args.weights, args.onnx):
        if not f.is_file():
            p.error(f"not found: {f}")
    cal_path = reports_dir / "calibration.json"
    if not cal_path.is_file():
        p.error(f"{cal_path} missing: run ml.eval.calibrate first")
    calib = C.read_json(cal_path)
    onnx_sha, pt_sha = C.sha256_file(args.onnx), C.sha256_file(args.weights)
    if calib.get("onnx_sha256") != onnx_sha:
        p.error("calibration.json was fitted for a different ONNX (sha256 mismatch): re-run ml.eval.calibrate")
    dm_path = C.data_manifest_path(args.data)
    if not dm_path.is_file():
        p.error(f"{dm_path} missing: it is produced by ml.data.prepare_visdrone")
    dm_sha = C.sha256_file(dm_path)
    cal_x, cal_y = calib["isotonic"]["x"], calib["isotonic"]["y"]

    det_onnx = C.load_detector(args.onnx, threads=args.threads)
    imgsz = det_onnx.input_hw[0]
    det_pt = C.load_detector(args.weights, imgsz)

    # ---- 2. val -> operating point
    val_samples, _ = C.load_split(args.data, "val")
    val_gts = C.load_gts(val_samples)
    _, m_val = C.evaluate_predictions(C.run_predictions(det_onnx, val_samples, desc="final/val"),
                                      val_gts, bootstrap_n=0, buckets=False)
    selected = C.select_conf_threshold(m_val)
    thr = selected["conf_threshold"]
    test_samples, split_note = C.load_split(args.data, "test-dev", allow_smoke=smoke)
    test_gts = C.load_gts(test_samples)

    # ---- 3. single look
    guard = C.check_test_guard(reports_dir, force=args.force, allow_smoke=smoke)
    print(f"[final] test-dev guard: {guard['status']}")

    # ---- 4. test-dev
    onnx_metrics, m_test = C.evaluate_predictions(
        C.run_predictions(det_onnx, test_samples, desc="final/onnx"), test_gts, bootstrap_n=args.bootstrap_n)
    op_test = C.operating_point(m_test, thr)
    raw_cal, after_cal = C.calibration_stats(m_test), C.calibration_stats(m_test, cal_x, cal_y)
    pt_metrics, _ = C.evaluate_predictions(
        C.run_predictions(det_pt, test_samples, desc="final/pt"), test_gts, bootstrap_n=0, buckets=False)
    o50, p50 = onnx_metrics["map50"], pt_metrics["map50"]
    diff = abs(p50 - o50) if o50 is not None and p50 is not None else None
    parity_ok = diff is not None and diff <= C.PARITY_TOLERANCE
    parity = {"pt_map50": p50, "onnx_map50": o50, "pt_map50_95": pt_metrics["map50_95"],
              "onnx_map50_95": onnx_metrics["map50_95"], "abs_diff_map50": diff,
              "tolerance": C.PARITY_TOLERANCE, "ok": parity_ok, "allow_parity_drift": args.allow_parity_drift}

    # ---- 5. latency
    latency = C.benchmark_onnx_latency(args.onnx, test_samples, runs=args.latency_runs,
                                       warmup=args.latency_warmup, threads=2)

    # ---- 6. reports
    final = {
        "schema": 1, "generated_at_utc": C.utc_now(), "smoke": smoke, "git_sha": C.git_sha(),
        "split": "test-dev", "split_note": split_note, "n_images": len(test_samples), "imgsz": imgsz,
        "eval": {"conf_floor": C.EVAL_CONF, "nms_iou": C.NMS_IOU, "max_det": C.MAX_DET,
                 "preprocess": "Square letterbox, pad value 114, bilinear resize, RGB/255",
                 "ap": "COCO-style greedy matching; AP = mean precision envelope at 101 recall thresholds; mean over classes with ground truth",
                 "iou_thresholds": [round(float(t), 2) for t in C.IOU_THRS],
                 "size_bucket_bounds_px2": {k: [v[0], None if v[1] == float("inf") else v[1]]
                                            for k, v in C.SIZE_BUCKETS.items()},
                 "seed": SEED},
        "onnx": {"file": args.onnx.name, "sha256": onnx_sha, "metrics": onnx_metrics,
                 "operating_point": {**op_test, "selected_on": "val", "val_precision": selected["precision"],
                                     "val_recall": selected["recall"], "val_f1": selected["f1"],
                                     "degenerate_selection": selected["degenerate"]},
                 "calibration": {"min_raw_conf": C.CALIB_MIN_CONF, "n_predictions": raw_cal["n"],
                                 "ece_raw": raw_cal["ece"], "ece_calibrated": after_cal["ece"],
                                 "reliability_raw": raw_cal["bins"], "reliability_calibrated": after_cal["bins"],
                                 "fitted_on": "val", "out_of_sample": True}},
        "pt": {"file": args.weights.name, "sha256": pt_sha,
               "metrics": {"map50": p50, "map50_95": pt_metrics["map50_95"]}},
        "parity": parity, "latency": latency, "test_guard": {k: v for k, v in guard.items() if k != "record"},
        "environment": C.environment_info(),
    }
    final_path = C.write_json(reports_dir / "final.json", final)
    print(f"[final] map50={o50} map50_95={onnx_metrics['map50_95']} parity_diff={diff} "
          f"p50_ms={latency['p50_ms']:.2f} p95_ms={latency['p95_ms']:.2f} -> {final_path}")

    if not parity_ok and not args.allow_parity_drift:
        print(f"[final] FAIL: PT/ONNX map50 parity |diff|={diff} > {C.PARITY_TOLERANCE}; "
              "final.json written, manifest/model_card NOT written (use --allow-parity-drift to override)")
        return 1

    (reports_dir / "data_manifest.json").write_bytes(dm_path.read_bytes())  # identical bytes -> same sha256
    dm = C.read_json(dm_path)
    onnx_facts = _onnx_facts(args.onnx)
    io = {"input": {"name": det_onnx.input_name, "shape": [1, 3, imgsz, imgsz]},
          "output": {"shape": [1, 4 + len(VISDRONE_CLASSES), None], "layout": "cx, cy, w, h, then class scores"}}
    manifest = {
        "schema": 1, "name": "Vigil", "version": onnx_sha[:12], "generated_at_utc": final["generated_at_utc"],
        "smoke": smoke, "git_sha": final["git_sha"],
        "onnx_file": args.onnx.name, "onnx_sha256": onnx_sha, "onnx_bytes": args.onnx.stat().st_size,
        "pt_file": args.weights.name, "pt_sha256": pt_sha, "pt_bytes": args.weights.stat().st_size,
        "data_manifest_sha256": dm_sha, "imgsz": imgsz, "opset": onnx_facts["opset"], **io,
        "classes": VISDRONE_CLASSES, "nms_iou": C.NMS_IOU, "conf_threshold": thr,
        "isotonic_calibration": {"x": cal_x, "y": cal_y},
        "metrics": {"split": "test-dev", "map50": o50, "map50_95": onnx_metrics["map50_95"],
                    "precision": op_test["precision"], "recall": op_test["recall"], "f1": op_test["f1"],
                    "ece_calibrated": after_cal["ece"]},
        "latency": {"threads": latency["threads"], "p50_ms": latency["p50_ms"], "p95_ms": latency["p95_ms"]},
        "parity": {"abs_diff_map50": diff, "tolerance": C.PARITY_TOLERANCE, "ok": parity_ok},
        "capability": "aerial-only",
    }
    card = {
        "schema": 1, "name": "Vigil", "version": manifest["version"], "smoke": smoke,
        "summary": "YOLO11 object detector fine-tuned on VisDrone2019-DET for aerial (drone-view) scenes, "
                   "served through ONNX Runtime on CPU.",
        "task": "object-detection", "classes": VISDRONE_CLASSES, "input": io["input"],
        "intended_use": ["Detecting pedestrians, people, bicycles, motorcycles and road vehicles in aerial imagery.",
                         "Research and evaluation of drone-view surveillance workflows with a human in the loop."],
        "out_of_scope": ["Ground-level CCTV and other non-aerial viewpoints (out-of-distribution; not validated).",
                         "Thermal, night-vision or maritime imagery (not validated).",
                         "Autonomous decisions without human review; commercial use (see license notes)."],
        "limitations": ["Trained and evaluated only on VisDrone2019-DET; performance elsewhere is unknown.",
                        "Accuracy depends on object size; the measured per-bucket values are in the size-bucket table.",
                        "Confidence scores are calibrated on val only; calibration may drift on other domains."],
        "license_notes": [dm.get("notice"),
                          "Ultralytics YOLO11 code and weights are licensed under AGPL-3.0 unless a separate "
                          "Ultralytics enterprise license applies."],
        "training": _load_run_meta(args.weights),
        "data": {"dataset": dm.get("dataset"), "data_manifest_sha256": dm_sha,
                 "splits": {k: {"images": v.get("images"), "boxes": v.get("boxes")}
                            for k, v in dm.get("splits", {}).items()}},
        "evaluation": {"split": "test-dev", "split_note": split_note, "n_images": len(test_samples),
                       "map50": o50, "map50_95": onnx_metrics["map50_95"],
                       "bootstrap_ci": onnx_metrics["bootstrap_ci"], "operating_point": final["onnx"]["operating_point"],
                       "ece_calibrated": after_cal["ece"], "ece_raw": raw_cal["ece"]},
        "reports": ["final.json", "baselines.json", "calibration.json", "robustness.json"],
    }
    C.write_json(reports_dir / "manifest.json", manifest)
    C.write_json(reports_dir / "model_card.json", card)
    print(f"[final] wrote manifest.json, model_card.json, data_manifest.json in {reports_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
