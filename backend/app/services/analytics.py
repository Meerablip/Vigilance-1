"""Auto-labelling of dismissals, recurring-event clustering and the retraining-loop status."""
import datetime
import json
import uuid
from collections import defaultdict
from typing import Any, Dict, List

from app.models.entities import Incident, LabelRecord

PATTERNS = [
    ("wildlife", ("bird", "animal", "dog", "cattle", "deer", "wildlife")),
    ("weather", ("wind", "rain", "fog", "weather", "storm", "glare")),
    ("friendly_traffic", ("friendly", "patrol", "own troops", "convoy", "scheduled", "maintenance")),
    ("sensor_fault", ("fault", "glitch", "noise", "malfunction", "calibration")),
]
RETRAIN_TRIGGER = 25
GAP_HOURS = 6.0


def pattern_for(reason: str) -> str:
    low = (reason or "").lower()
    for name, keys in PATTERNS:
        if any(k in low for k in keys):
            return name
    return "unspecified_false_positive"


def label_dismissal(db, incident: Incident, reason: str) -> LabelRecord:
    pattern = pattern_for(reason)
    rec = LabelRecord(id=f"LBL-{uuid.uuid4().hex[:8].upper()}", incident_id=incident.id,
                      label=f"false_positive:{pattern}", pattern=pattern, reason=reason,
                      sensors=incident.sensors_contributing or "[]", location_id=incident.location_id)
    db.add(rec)
    return rec


def _modality(sensor_id: str) -> str:
    p = sensor_id.split("-")[0].upper()
    return {"CAM": "vision", "RAD": "radar", "ACS": "acoustic", "GND": "ground"}.get(p, "vision")


def clusters(incidents: List[Incident]) -> List[Dict[str, Any]]:
    """Single-linkage in time per sector (gap <= GAP_HOURS); approach path = order sensors reported in."""
    by_loc: Dict[str, List[Incident]] = defaultdict(list)
    for i in incidents:
        by_loc[i.location_id or "UNKNOWN"].append(i)
    out = []
    for loc, items in by_loc.items():
        items.sort(key=lambda i: i.timestamp)
        groups: List[List[Incident]] = []
        for i in items:
            if groups and (i.timestamp - groups[-1][-1].timestamp).total_seconds() <= GAP_HOURS * 3600:
                groups[-1].append(i)
            else:
                groups.append([i])
        for g in groups:
            path: List[str] = []
            for i in g:
                for s in json.loads(i.sensors_contributing or "[]"):
                    m = _modality(str(s))
                    if m not in path:
                        path.append(m)
            out.append({
                "location_id": loc,
                "count": len(g),
                "start": g[0].timestamp.isoformat(),
                "end": g[-1].timestamp.isoformat(),
                "hour_bucket": f"{(g[0].timestamp.hour // 3) * 3:02d}:00-{(g[0].timestamp.hour // 3) * 3 + 3:02d}:00",
                "approach_path": " -> ".join(path) or "unknown",
                "levels": sorted({i.threat_level for i in g}),
                "incident_ids": [i.id for i in g][:12],
            })
    # A pattern recurs when the same sector, time-of-day bucket and approach path appear in 2+ clusters.
    sig = defaultdict(int)
    for c in out:
        sig[(c["location_id"], c["hour_bucket"], c["approach_path"])] += 1
    for c in out:
        c["recurring"] = sig[(c["location_id"], c["hour_bucket"], c["approach_path"])] >= 2 or c["count"] >= 3
    return sorted(out, key=lambda c: (-c["count"], c["start"]))


def retraining_status(db, model_info: Dict[str, Any]) -> Dict[str, Any]:
    labels = db.query(LabelRecord).count()
    by_pattern = defaultdict(int)
    for (p,) in db.query(LabelRecord.pattern).all():
        by_pattern[p] += 1
    ready = labels >= RETRAIN_TRIGGER
    return {
        "labels": labels,
        "by_pattern": dict(by_pattern),
        "trigger_at": RETRAIN_TRIGGER,
        "ready": ready,
        "model": {k: model_info.get(k) for k in ("repo", "revision", "sha256", "sha256_verified")},
        "steps": [
            {"id": "label", "title": "Auto-label dismissals", "state": "done" if labels else "waiting", "detail": f"{labels} labels"},
            {"id": "export", "title": "Export labels (JSONL)", "state": "available", "detail": "GET /api/analytics/labels/export"},
            {"id": "train", "title": "Fine-tune (ml/train.py)", "state": "ready" if ready else "waiting",
             "detail": "Runs offline on a Kaggle/Colab GPU; the Space does not train"},
            {"id": "eval", "title": "Evaluate + robustness gate", "state": "manual", "detail": "ml/eval, one look at test-dev"},
            {"id": "pin", "title": "Pin SHA-256 in manifest", "state": "done", "detail": "Loaded model is checked against its pin"},
            {"id": "deploy", "title": "Deploy to Space", "state": "manual", "detail": "scripts/deploy_space.py"},
        ],
        "generated_at": datetime.datetime.utcnow().isoformat(),
    }
