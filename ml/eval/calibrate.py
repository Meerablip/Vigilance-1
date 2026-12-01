"""Confidence calibration on ``val`` -> ``<reports>/calibration.json``.

    python -m ml.eval.calibrate --onnx artifacts/best.onnx --data datasets/visdrone/visdrone.yaml

Correctness of a prediction = one-to-one greedy match to a same-class GT box at IoU >= 0.5. An
``IsotonicRegression(out_of_bounds="clip")`` maps raw score -> P(correct). Only predictions with raw
score >= CALIB_MIN_CONF are used. The calibrated ECE written here is IN-SAMPLE (fit and scored on val);
the out-of-sample number is measured on test-dev by ``evaluate_final``.

``isotonic`` ({x, y}, <= MAX_KNOTS breakpoints) is what goes into ``manifest.json`` and is applied by
the backend with ``np.interp`` (``calibrate_confidence``).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from ml.constants import DEFAULT_IMGSZ
from ml.eval import common as C

MAX_KNOTS = 64


def fit_isotonic(conf: np.ndarray, correct: np.ndarray) -> tuple[list[float], list[float], dict]:
    """Return compact ``(x, y)`` breakpoints (>= 2 points, x strictly increasing, y non-decreasing)."""
    from sklearn.isotonic import IsotonicRegression

    if conf.size < 2:  # nothing to fit: identity, flagged
        return [0.0, 1.0], [0.0, 1.0], {"fitted": False, "reason": f"only {conf.size} usable prediction(s)"}
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, increasing=True, out_of_bounds="clip")
    iso.fit(conf, correct.astype(np.float64))
    xs, ys = np.asarray(iso.X_thresholds_, dtype=np.float64), np.asarray(iso.y_thresholds_, dtype=np.float64)
    if xs.size > MAX_KNOTS:
        keep = np.unique(np.round(np.linspace(0, xs.size - 1, MAX_KNOTS)).astype(int))
        xs, ys = xs[keep], ys[keep]
    xs, ys = np.round(xs, 6), np.round(ys, 6)
    last = {float(x): float(y) for x, y in zip(xs, ys)}  # duplicate x after rounding: keep the last
    x_out, y_out = sorted(last), [last[k] for k in sorted(last)]
    if len(x_out) < 2:  # constant mapping
        x_out, y_out = [0.0, 1.0], [y_out[0], y_out[0]]
    err = float(np.abs(C.apply_calibration(conf, x_out, y_out) - iso.predict(conf)).max())
    return x_out, y_out, {"fitted": True, "max_abs_compaction_error": err}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    C.add_run_args(p)
    p.add_argument("--onnx", type=Path, required=True)
    p.add_argument("--threads", type=int, default=None)
    args = p.parse_args(argv)
    if not args.onnx.is_file():
        p.error(f"onnx not found: {args.onnx}")

    reports_dir, smoke = C.resolve_reports_dir(args.reports_dir, args.smoke_dir)
    samples, _ = C.load_split(args.data, "val")
    gts = C.load_gts(samples)
    det = C.load_detector(args.onnx, DEFAULT_IMGSZ, threads=args.threads)
    preds = C.run_predictions(det, samples, desc="calibrate/val")
    _, m = C.evaluate_predictions(preds, gts, bootstrap_n=0, buckets=False)

    sel = m.conf >= C.CALIB_MIN_CONF
    conf, correct = m.conf[sel], m.tp[sel, 0]
    x, y, fit_info = fit_isotonic(conf, correct)
    raw = C.calibration_stats(m)
    cal = C.calibration_stats(m, x, y)

    out = C.write_json(reports_dir / "calibration.json", {
        "schema": 1, "generated_at_utc": C.utc_now(), "smoke": smoke, "split": "val",
        "onnx_sha256": C.sha256_file(args.onnx), "n_images": len(samples),
        "method": "sklearn IsotonicRegression(out_of_bounds='clip')", "iou_match": 0.5,
        "min_raw_conf": C.CALIB_MIN_CONF, "n_predictions_used": int(sel.sum()),
        "n_correct": int(correct.sum()), "n_bins": len(raw["bins"]),
        "ece_raw": raw["ece"], "ece_calibrated_in_sample": cal["ece"],
        "reliability_raw": raw["bins"], "reliability_calibrated_in_sample": cal["bins"],
        "fit": fit_info, "n_knots": len(x), "isotonic": {"x": x, "y": y},
    })
    print(f"[calibrate] n={int(sel.sum())} ece_raw={raw['ece']} ece_cal_in_sample={cal['ece']} knots={len(x)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
