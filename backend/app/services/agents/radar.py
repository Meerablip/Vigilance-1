"""Radar agent: 2-D cell-averaging CFAR detection on a range-Doppler map.

The detector is the standard CA-CFAR algorithm (no training). Input maps are SYNTHESISED from a scenario
(exponential clutter plus point targets), because there is no radar hardware or public live feed here.
Target class is a rule on radial speed, not a learned model.
"""
from typing import Any, Dict, List, Optional

import numpy as np

N_RANGE, N_DOPPLER = 64, 64
RANGE_RES_M = 15.0
V_MAX = 32.0  # m/s, Doppler axis spans [-V_MAX, V_MAX)
GUARD, TRAIN = 2, 6
PFA = 1e-5

SCENARIOS: Dict[str, List[Dict[str, float]]] = {
    "clear": [],
    "walker": [{"range_m": 420, "speed_mps": 1.4, "snr_db": 14}],
    "vehicle": [{"range_m": 610, "speed_mps": -11.0, "snr_db": 20}],
    "group": [{"range_m": 300, "speed_mps": 1.2, "snr_db": 12}, {"range_m": 330, "speed_mps": 1.6, "snr_db": 11}],
    "drone": [{"range_m": 250, "speed_mps": 18.0, "snr_db": 16}],
}


def synthesize(targets: List[Dict[str, float]], seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    power = rng.exponential(1.0, size=(N_RANGE, N_DOPPLER))
    r = np.arange(N_RANGE)[:, None]
    d = np.arange(N_DOPPLER)[None, :]
    for t in targets:
        rb = t["range_m"] / RANGE_RES_M
        db = (t["speed_mps"] + V_MAX) / (2 * V_MAX) * N_DOPPLER
        amp = 10 ** (t["snr_db"] / 10)
        power += amp * np.exp(-(((r - rb) / 0.8) ** 2 + ((d - db) / 0.9) ** 2))
    return power


def ca_cfar(power: np.ndarray, guard: int = GUARD, train: int = TRAIN, pfa: float = PFA):
    """Returns (detection mask, threshold map). Cells too close to an edge are never declared."""
    win = guard + train
    k = 2 * win + 1
    g = 2 * guard + 1
    n_train = k * k - g * g
    alpha = n_train * (pfa ** (-1.0 / n_train) - 1.0)
    padded = np.pad(power, win, mode="constant")
    ii = padded.cumsum(0).cumsum(1)
    ii = np.pad(ii, ((1, 0), (1, 0)))

    def box(size, off):
        r0 = np.arange(power.shape[0])[:, None] + off
        c0 = np.arange(power.shape[1])[None, :] + off
        return ii[r0 + size, c0 + size] - ii[r0, c0 + size] - ii[r0 + size, c0] + ii[r0, c0]

    noise = (box(k, 0) - box(g, train)) / n_train
    threshold = alpha * noise
    mask = power > threshold
    mask[:win, :] = mask[-win:, :] = False
    mask[:, :win] = mask[:, -win:] = False
    return mask, threshold


def classify_speed(speed: float) -> str:
    s = abs(speed)
    if s < 0.3:
        return "static clutter"
    if s <= 3.0:
        return "person"
    if s <= 15.0:
        return "vehicle"
    return "fast mover (drone/aircraft)"


def detect(scenario: str = "walker", targets: Optional[List[Dict[str, float]]] = None, seed: int = 7) -> Dict[str, Any]:
    tgts = targets if targets is not None else SCENARIOS.get(scenario)
    if tgts is None:
        raise ValueError(f"unknown scenario {scenario!r}; choose one of {sorted(SCENARIOS)}")
    power = synthesize(tgts, seed)
    mask, threshold = ca_cfar(power)
    noise_floor = float(np.median(power))
    dets = []
    for r, d in zip(*np.nonzero(mask)):
        patch = power[max(r - 1, 0): r + 2, max(d - 1, 0): d + 2]
        if power[r, d] < patch.max():
            continue  # keep local maxima only
        speed = (d + 0.5) / N_DOPPLER * 2 * V_MAX - V_MAX
        dets.append({
            "range_m": round(float(r * RANGE_RES_M), 1),
            "speed_mps": round(float(speed), 2),
            "snr_db": round(float(10 * np.log10(power[r, d] / noise_floor)), 1),
            "class": classify_speed(speed),
        })
    movers = [x for x in dets if x["class"] != "static clutter"]
    db_map = 10 * np.log10(power)
    return {
        "input": "synthesised range-Doppler map (no radar hardware)",
        "algorithm": f"2-D CA-CFAR, guard {GUARD}, training {TRAIN}, Pfa {PFA:g}",
        "scenario": scenario if targets is None else "custom",
        "grid": {"range_bins": N_RANGE, "doppler_bins": N_DOPPLER, "range_res_m": RANGE_RES_M, "v_max_mps": V_MAX},
        "map_db": np.round(db_map, 1).tolist(),
        "detections": dets,
        "present": bool(movers),
        "label": movers[0]["class"] if movers else "no mover",
        "confidence": round(min(0.99, 0.5 + max((m["snr_db"] for m in movers), default=0) / 40), 3) if movers else 0.9,
        "threat_score": round(0.7 if any(m["class"] == "person" for m in movers) else 0.6 if movers else 0.0, 3),
    }
