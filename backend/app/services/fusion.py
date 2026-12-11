"""Fusion engine, arbitrator and exact Shapley attribution.

Subscribes to `sensor.*` on the in-process bus, keeps the latest reading per modality per sector for
WINDOW_S seconds, and fuses them with a reliability-weighted noisy-OR. The arbitrator is rule-based: it
flags a disagreement when one modality reports a threat and another modality that covers the same sector
confidently reports nothing. Shapley values are computed exactly over the (at most four) modalities.
"""
import datetime
import itertools
import json
import math
import threading
from typing import Any, Dict, List, Optional

from app.services.bus import bus

WINDOW_S = 600
RELIABILITY = {"vision": 0.9, "radar": 0.85, "acoustic": 0.6, "ground": 0.5}
PRESENT_MIN = 0.35   # threat score above which a modality "sees something"
ABSENT_CONF = 0.6    # confidence above which a "nothing here" reading counts against the others


def _now() -> datetime.datetime:
    return datetime.datetime.utcnow()


def fused_score(readings: Dict[str, Dict[str, Any]]) -> float:
    miss = 1.0
    for m, r in readings.items():
        if r.get("present"):
            miss *= 1.0 - RELIABILITY.get(m, 0.5) * float(r.get("threat_score", 0.0))
    return 1.0 - miss


def shapley(readings: Dict[str, Dict[str, Any]]) -> Dict[str, float]:
    mods = list(readings)
    n = len(mods)
    out = {}
    for m in mods:
        others = [o for o in mods if o != m]
        phi = 0.0
        for k in range(len(others) + 1):
            for subset in itertools.combinations(others, k):
                w = math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n)
                with_m = {o: readings[o] for o in subset + (m,)}
                without = {o: readings[o] for o in subset}
                phi += w * (fused_score(with_m) - fused_score(without))
        out[m] = round(phi, 4)
    return out


def arbitrate(readings: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    seen = [m for m, r in readings.items() if r.get("present") and r.get("threat_score", 0) >= PRESENT_MIN]
    denied = [m for m, r in readings.items() if not r.get("present") and r.get("confidence", 0) >= ABSENT_CONF]
    pairs = [[a, b] for a in seen for b in denied]
    if pairs:
        reason = "; ".join(
            f"{a} reports {readings[a].get('label')} ({readings[a].get('threat_score')}) while {b} reports "
            f"{readings[b].get('label')} at confidence {readings[b].get('confidence')}" for a, b in pairs)
    else:
        reason = "all reporting modalities agree" if readings else "no readings in window"
    return {"disagreement": bool(pairs), "pairs": pairs, "reason": reason}


def level_for(score: float) -> str:
    for limit, level in ((0.3, "L1"), (0.5, "L2"), (0.7, "L3"), (0.85, "L4")):
        if score < limit:
            return level
    return "L5"


class FusionEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._window: Dict[str, Dict[str, Dict[str, Any]]] = {}
        bus.subscribe("sensor.", self.on_event)

    def on_event(self, event: Dict[str, Any]) -> None:
        loc = event.get("location_id")
        if not loc:
            return
        with self._lock:
            self._window.setdefault(loc, {})[event["modality"]] = {**event, "_at": _now()}

    def readings(self, location_id: str) -> Dict[str, Dict[str, Any]]:
        cutoff = _now() - datetime.timedelta(seconds=WINDOW_S)
        with self._lock:
            win = self._window.get(location_id, {})
            return {m: r for m, r in win.items() if r["_at"] >= cutoff}

    def assess(self, location_id: str) -> Dict[str, Any]:
        r = self.readings(location_id)
        score = fused_score(r)
        return {
            "location_id": location_id,
            "window_s": WINDOW_S,
            "readings": [{k: v for k, v in x.items() if k != "_at"} for x in r.values()],
            "fused_score": round(score, 4),
            "threat_level": level_for(score),
            "confidence_pct": round(score * 100, 1),
            "shapley": shapley(r),
            "arbitration": arbitrate(r),
            "method": "reliability-weighted noisy-OR; exact Shapley over modalities; rule-based arbitrator",
        }

    def clear(self, location_id: Optional[str] = None) -> None:
        with self._lock:
            if location_id:
                self._window.pop(location_id, None)
            else:
                self._window.clear()

    def commit(self, db, location_id: str, source: str = "demo"):
        from app.services.threat_engine import ThreatPolicyEngine

        a = self.assess(location_id)
        if not a["readings"]:
            raise ValueError("no sensor readings in the fusion window for this sector")
        sensors: List[str] = [x["sensor_id"] for x in a["readings"]]
        mods = ", ".join(f"{x['modality']}={x['label']}" for x in a["readings"])
        phi = ", ".join(f"{m} {v:+.2f}" for m, v in sorted(a["shapley"].items(), key=lambda kv: -kv[1]))
        incident = ThreatPolicyEngine.evaluate_and_route(
            db=db,
            threat_level=a["threat_level"],
            confidence=a["confidence_pct"],
            location_id=location_id,
            summary=f"Fused multi-sensor alert: {mods}",
            description=(f"Fused score {a['fused_score']} from {len(sensors)} modalities. Shapley: {phi}. "
                         f"Arbitrator: {a['arbitration']['reason']}."),
            sensors_contributing=sensors,
            sensor_disagreement=a["arbitration"]["disagreement"],
            source=source,
        )
        bus.publish("fusion.decision", {
            "location_id": location_id, "incident_id": incident.id, "threat_level": incident.threat_level,
            "workflow_status": incident.workflow_status, "disagreement": a["arbitration"]["disagreement"],
            "shapley": a["shapley"],
        })
        return incident, a


engine = FusionEngine()


def publish_reading(modality: str, sensor_id: str, location_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
    """Publish an agent result to the bus in the shared event shape."""
    return bus.publish(f"sensor.{modality}", {
        "modality": modality,
        "sensor_id": sensor_id,
        "location_id": location_id,
        "label": result.get("label"),
        "present": bool(result.get("present")),
        "confidence": float(result.get("confidence") or 0.0),
        "threat_score": float(result.get("threat_score") or 0.0),
    })


def dumps(obj) -> str:
    return json.dumps(obj, default=str)
