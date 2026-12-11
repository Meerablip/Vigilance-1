"""Ground-signal agent: Hotelling T-squared statistical process control on the public SKAB dataset.

SKAB (Skoltech Anomaly Benchmark, waico/SKAB, GPL-3.0) is a water-circulation testbed with 8 sensors;
it stands in for SWaT, which is access-by-request. Following SKAB practice, mean and covariance are
calibrated on the first CAL_ROWS (anomaly-free) samples of the run; the control limit is their 99.5th
percentile. Nothing is trained.
"""
import csv
import threading
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "skab"
FEATURES = ["Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure", "Temperature",
            "Thermocouple", "Voltage", "Volume Flow RateRMS"]
DATASETS = {"other-9": "other-9.csv", "valve1-1": "valve1-1.csv"}
PERSIST = 3  # consecutive samples over the limit before an alarm
CAL_ROWS = 400


def _load(name: str):
    rows = list(csv.DictReader(open(DATA_DIR / name), delimiter=";"))
    x = np.array([[float(r[f]) for f in FEATURES] for r in rows])
    y = np.array([float(r.get("anomaly") or 0) for r in rows]) if rows and "anomaly" in rows[0] else np.zeros(len(rows))
    t = [r["datetime"] for r in rows]
    return x, y, t


class GroundAgent:
    def __init__(self):
        self._lock = threading.Lock()
        self._model = None

    def _ensure(self, dataset: str):
        with self._lock:
            if self._model is None:
                self._model = {}
            if dataset not in self._model:
                x, _, _ = _load(DATASETS[dataset])
                cal = x[:CAL_ROWS]
                mu = cal.mean(0)
                inv = np.linalg.pinv(np.cov(cal, rowvar=False))
                self._model[dataset] = (mu, inv, float(np.percentile(self._t2(cal, mu, inv), 99.5)), len(cal))
        return self._model[dataset]

    @staticmethod
    def _t2(x, mu, inv):
        d = x - mu
        return np.einsum("ij,jk,ik->i", d, inv, d)

    def run(self, dataset: str = "other-9", start: int = 0, length: int = 300) -> Dict[str, Any]:
        if dataset not in DATASETS:
            raise ValueError(f"unknown dataset {dataset!r}; choose one of {sorted(DATASETS)}")
        mu, inv, ucl, n_cal = self._ensure(dataset)
        x, y, t = _load(DATASETS[dataset])
        start = max(0, min(start, len(x) - 1))
        end = min(len(x), start + max(10, min(length, 2000)))
        t2_all = self._t2(x, mu, inv)
        over = t2_all > ucl
        run_len = np.zeros(len(over), dtype=int)
        for i, o in enumerate(over):
            run_len[i] = run_len[i - 1] + 1 if o and i else int(o)
        alarm = run_len >= PERSIST

        def prf(pred, truth):
            tp = int((pred & (truth > 0)).sum()); fp = int((pred & (truth == 0)).sum()); fn = int((~pred & (truth > 0)).sum())
            p = tp / (tp + fp) if tp + fp else 0.0; r = tp / (tp + fn) if tp + fn else 0.0
            return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0}

        w = slice(start, end)
        peak = start + int(np.argmax(t2_all[w]))
        d = x[peak] - mu
        contrib = d * (inv @ d)
        order = np.argsort(-contrib)[:3]
        win_alarm = bool(alarm[w].any())
        return {
            "dataset": f"SKAB {dataset}",
            "method": f"Hotelling T-squared, UCL = 99.5th percentile of the first {n_cal} (anomaly-free) samples, {PERSIST} consecutive",
            "ucl": round(ucl, 3),
            "start": start, "end": end, "total": len(x),
            "t": t[start:end:max(1, (end - start) // 300)],
            "t2": np.round(t2_all[w][:: max(1, (end - start) // 300)], 3).tolist(),
            "labels": y[w][:: max(1, (end - start) // 300)].astype(int).tolist(),
            "alarm_in_window": win_alarm,
            "peak": {"index": peak, "t2": round(float(t2_all[peak]), 2), "time": t[peak],
                     "top_features": [{"feature": FEATURES[i], "contribution": round(float(contrib[i]), 2)} for i in order]},
            "window_metrics": prf(alarm[w], y[w]),
            "dataset_metrics": prf(alarm, y),
            "present": win_alarm,
            "label": "process anomaly" if win_alarm else "normal",
            "confidence": round(float(min(0.99, t2_all[peak] / (ucl * 3))), 3) if win_alarm else round(float(1 - min(0.99, t2_all[w].mean() / ucl)), 3),
            "threat_score": round(float(min(1.0, t2_all[peak] / (ucl * 4))), 3) if win_alarm else 0.0,
        }


agent = GroundAgent()
