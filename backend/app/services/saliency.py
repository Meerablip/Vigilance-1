"""Occlusion saliency for the Vigil detector: grey out each grid cell, re-run the real model and record
how much total detection confidence drops. Model-agnostic and exact for the shown frame; GRID*GRID+1 runs."""
from typing import Any, Dict

import cv2
import numpy as np

from app.services import vigil_detector

GRID = 4


def _score(img: np.ndarray) -> float:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    res = vigil_detector.detect_image_bytes(buf.tobytes(), feed_id="SALIENCY", tripwire_armed=False)
    return float(sum(d["confidence"] for d in res["detections"]))


def occlusion_map(image_bytes: bytes, grid: int = GRID) -> Dict[str, Any]:
    img = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise vigil_detector.InvalidImageError("payload is not a decodable image")
    h, w = img.shape[:2]
    base = _score(img)
    cells = []
    for gy in range(grid):
        row = []
        for gx in range(grid):
            occ = img.copy()
            occ[gy * h // grid:(gy + 1) * h // grid, gx * w // grid:(gx + 1) * w // grid] = 127
            row.append(max(0.0, base - _score(occ)))
        cells.append(row)
    peak = max(max(r) for r in cells) or 1.0
    return {
        "method": f"occlusion, {grid}x{grid} grid, {grid * grid + 1} real model runs",
        "baseline_confidence_sum": round(base, 3),
        "grid": grid,
        "drop": [[round(v, 4) for v in r] for r in cells],
        "normalized": [[round(v / peak, 3) for v in r] for r in cells],
    }
