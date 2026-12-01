"""Robustness of the ONNX model to image degradations -> ``<reports>/robustness.json``.

    python -m ml.eval.robustness --onnx artifacts/best.onnx --data datasets/visdrone/visdrone.yaml

A fixed-seed 500-image slice of test-dev is scored under 8 conditions (clean + 7 perturbations) at the
val-selected ``conf_threshold`` from ``manifest.json``. This is a post-final DESCRIPTIVE analysis: it
requires ``evaluate_final`` to have taken the single look first (``test_touched.json``) and logs itself
there; it must not be used to choose or tune the model.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import cv2
import numpy as np

from ml.constants import SEED
from ml.eval import common as C

N_IMAGES = 500
HAZE_T, HAZE_A = 0.55, 235.0
NOISE_SIGMA, BLUR_SIGMA, JPEG_Q, BRIGHT = 15.0, 2.0, 30, 40


def _shift(delta: int):
    return lambda img, rng: np.clip(img.astype(np.int16) + delta, 0, 255).astype(np.uint8)


def _noise(img, rng):
    return np.clip(img + rng.normal(0.0, NOISE_SIGMA, img.shape), 0, 255).astype(np.uint8)


def _blur(img, rng):
    return cv2.GaussianBlur(img, (0, 0), sigmaX=BLUR_SIGMA)


def _jpeg(img, rng):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])
    if not ok:
        raise RuntimeError("jpeg encode failed")
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _haze(img, rng):  # atmospheric scattering with uniform transmission: I = J*t + A*(1-t)
    return np.clip(img.astype(np.float32) * HAZE_T + HAZE_A * (1.0 - HAZE_T), 0, 255).astype(np.uint8)


def _downscale(img, rng):  # half resolution, then back to the original size (GT stays valid)
    h, w = img.shape[:2]
    small = cv2.resize(img, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


PERTURBATIONS = [
    ("clean", {}, lambda img, rng: img),
    ("brightness_plus", {"beta": BRIGHT}, _shift(BRIGHT)),
    ("brightness_minus", {"beta": -BRIGHT}, _shift(-BRIGHT)),
    ("gaussian_noise", {"sigma": NOISE_SIGMA}, _noise),
    ("gaussian_blur", {"sigma": BLUR_SIGMA}, _blur),
    ("jpeg_q30", {"quality": JPEG_Q}, _jpeg),
    ("haze", {"transmission": HAZE_T, "airlight": HAZE_A}, _haze),
    ("downscale_0.5x", {"factor": 0.5}, _downscale),
]

SCOPE_NOTES = [
    "Ground-level CCTV is out-of-distribution (OOD): the model is trained only on aerial VisDrone imagery and "
    "none of these perturbations simulate a ground camera's viewpoint, scale or occlusion patterns. "
    "Robustness here does NOT transfer to CCTV.",
    "Perturbations are synthetic, single-factor and applied to test-dev images; real degradations combine.",
    "Thermal, night-vision and maritime imagery are not covered.",
]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    C.add_run_args(p)
    p.add_argument("--onnx", type=Path, required=True)
    p.add_argument("--n-images", type=int, default=N_IMAGES)
    p.add_argument("--threads", type=int, default=None)
    args = p.parse_args(argv)
    if not args.onnx.is_file():
        p.error(f"onnx not found: {args.onnx}")

    reports_dir, smoke = C.resolve_reports_dir(args.reports_dir, args.smoke_dir)
    manifest_path = reports_dir / "manifest.json"
    if not manifest_path.is_file():
        p.error(f"{manifest_path} missing: run ml.eval.evaluate_final first")
    manifest = C.read_json(manifest_path)
    onnx_sha = C.sha256_file(args.onnx)
    if manifest["onnx_sha256"] != onnx_sha:
        p.error("manifest.json belongs to a different ONNX (sha256 mismatch)")
    thr = manifest["conf_threshold"]

    samples, split_note = C.load_split(args.data, "test-dev", allow_smoke=smoke)
    n = min(args.n_images, len(samples))
    idx = np.sort(np.random.default_rng(SEED).choice(len(samples), size=n, replace=False))
    samples = [samples[i] for i in idx]
    gts = C.load_gts(samples)
    det = C.load_detector(args.onnx, threads=args.threads)

    C.record_test_use(reports_dir, "robustness", allow_smoke=smoke)

    preds = {name: [] for name, _, _ in PERTURBATIONS}
    for k, (i, s) in enumerate(zip(idx, samples), 1):
        img = cv2.imread(str(s.image), cv2.IMREAD_COLOR)
        if img is None:
            raise SystemExit(f"cannot read image {s.image}")
        for name, _, fn in PERTURBATIONS:
            rng = np.random.default_rng([SEED, int(i)])  # same noise for a given image on every run
            preds[name].append(C.predict_image(det, fn(img, rng)))
        if k % 25 == 0 or k == n:
            print(f"  [robustness] {k}/{n}", file=sys.stderr)

    rows, clean50 = [], None
    for name, params, _ in PERTURBATIONS:
        metrics, m = C.evaluate_predictions(preds[name], gts, bootstrap_n=0, buckets=False)
        op = C.operating_point(m, thr)
        clean50 = metrics["map50"] if name == "clean" else clean50
        delta = None if metrics["map50"] is None or clean50 is None else metrics["map50"] - clean50
        rel = None if delta is None or not clean50 else 100.0 * delta / clean50
        rows.append({"name": name, "params": params, "map50": metrics["map50"], "map50_95": metrics["map50_95"],
                     "precision": op["precision"], "recall": op["recall"], "f1": op["f1"],
                     "delta_map50": delta, "relative_map50_change_pct": rel})

    slice_sha = hashlib.sha256("\n".join(s.image.name for s in samples).encode()).hexdigest()
    out = C.write_json(reports_dir / "robustness.json", {
        "schema": 1, "generated_at_utc": C.utc_now(), "smoke": smoke, "split": "test-dev", "split_note": split_note,
        "onnx_sha256": onnx_sha, "n_images": n, "seed": SEED, "slice_sha256": slice_sha,
        "conf_threshold": thr, "n_gt": int(sum(len(g.boxes) for g in gts)), "perturbations": rows,
        "scope_notes": SCOPE_NOTES, "ground_cctv_ood": True,
    })
    for r in rows:
        print(f"[robustness] {r['name']:<17} map50={r['map50']} delta={r['delta_map50']}")
    print(f"[robustness] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
