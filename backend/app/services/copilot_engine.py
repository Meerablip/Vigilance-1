"""Deterministic, read-only Operator Console engine.

No LLM, no external calls, no database writes: every answer is assembled from rows that already exist
(Incident, AuthorizationRecord, ConnectedMessage, AuditLog), the audit-chain verifier, the live model
loader, and the committed `ml/reports/*.json` + `docs/MODEL_CARD.md`. If the records do not contain the
answer, the response says so (`grounded: false`) instead of guessing.

Response body (see `answer`):
    {query, mode: "deterministic", grounded, command, summary, blocks, citations, supported_commands}
Block shapes:
    {"type": "kv",    "title": str, "rows": [{"key": str, "value": Any}, ...]}
    {"type": "table", "title": str, "columns": [str, ...], "rows": [[Any, ...], ...]}
    {"type": "text",  "title": str, "text": str}
Citation: {"type": "incident" | "audit" | "model_card", "id": str, "label": str}
"""
import datetime
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import AuditLog, AuthorizationRecord, ConnectedMessage, Incident
from app.services import model_loader
from app.services.audit_chain import QUICK_CHECK_TAIL, canonical_timestamp, verify_audit_chain
from app.services.threat_engine import ThreatPolicyEngine

SUPPORTED_COMMANDS = [
    "/why <incident_id>",
    "/incidents [level>=L3] [24h] [demo]",
    "/audit [<resource_id>]",
    "/model",
    "/health",
]
MAX_TABLE_ROWS = 25
MAX_FILTER_HOURS = 720
CLASSIFY_ACTION = "INCIDENT_CLASSIFIED_AND_ROUTED"
INITIAL_WORKFLOWS = {"fallback_held", "automated_dispatched", "pending_authorization"}

_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")
_WORKFLOW_RE = re.compile(r"Workflow: ([a-z_]+)\.")
_ID_IN_TEXT_RE = re.compile(r"\b(?:INC|AUTH|MSG|AUD|USR|INV)-[A-Za-z0-9-]+\b", re.I)
_LEVEL_FILTER_RE = re.compile(r"\blevel\s*>=\s*l?([1-5])\b", re.I)
_HOURS_FILTER_RE = re.compile(r"\b(\d{1,4})\s*h\b", re.I)
_DEMO_FILTER_RE = re.compile(r"\bdemo\b", re.I)


@dataclass
class Answer:
    body: Dict[str, Any]
    not_found: bool = False  # /why for an id that does not exist: the API maps this to HTTP 404


# --------------------------------------------------------------------------- builders

def _kv(title: str, rows: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
    return {"type": "kv", "title": title, "rows": [{"key": k, "value": v} for k, v in rows]}


def _table(title: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
    return {"type": "table", "title": title, "columns": list(columns), "rows": [list(r) for r in rows]}


def _text(title: str, body: str) -> Dict[str, Any]:
    return {"type": "text", "title": title, "text": body}


def _iso(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _response(
    query: str,
    command: Optional[str],
    grounded: bool,
    summary: str,
    blocks: Optional[List[Dict[str, Any]]] = None,
    citations: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    return {
        "query": query,
        "mode": "deterministic",
        "grounded": grounded,
        "command": command,
        "summary": summary,
        "blocks": blocks or [],
        "citations": citations or [],
        "supported_commands": list(SUPPORTED_COMMANDS),
    }


def _usage(query: str, command: str, problem: str) -> Answer:
    return Answer(_response(query, command, False, problem, [_text("Usage", "Supported: " + "; ".join(SUPPORTED_COMMANDS))]))


def _incident_citation(inc: Incident) -> Dict[str, str]:
    return {"type": "incident", "id": inc.id, "label": f"{inc.id} {inc.threat_level} {inc.workflow_status}"}


def _audit_citation(entry: AuditLog) -> Dict[str, str]:
    return {"type": "audit", "id": entry.id, "label": f"{entry.action} @ {canonical_timestamp(entry.timestamp)}"}


def _audit_table(title: str, entries: Sequence[AuditLog]) -> Dict[str, Any]:
    return _table(
        title,
        ["id", "timestamp", "action", "user_identity", "resource_id", "details"],
        [[e.id, canonical_timestamp(e.timestamp), e.action, e.user_identity, e.resource_id, e.details] for e in entries],
    )


# --------------------------------------------------------------------------- /why

def _recorded_initial_workflow(incident: Incident, entries: Sequence[AuditLog]) -> Tuple[Optional[str], Optional[str]]:
    """Workflow the incident was ROUTED to at classification time, and where that fact comes from."""
    for entry in entries:
        if entry.action == CLASSIFY_ACTION and entry.resource_id == incident.id:
            match = _WORKFLOW_RE.search(entry.details or "")
            if match:
                return match.group(1), f"audit entry {entry.id}"
    if incident.workflow_status in INITIAL_WORKFLOWS:  # no decision has changed it yet
        return incident.workflow_status, "current incident record (no later decision recorded)"
    return None, None


def _why(db: Session, query: str, arg: str) -> Answer:
    command = f"/why {arg}" if arg else "/why"
    if not arg or not _TOKEN_RE.match(arg):
        return _usage(query, command, "Usage: /why <incident_id> (for example /why INC-2026-9041).")

    incident = db.get(Incident, arg)
    if incident is None:
        body = _response(
            query, command, False, f"No incident with id '{arg}' exists in the records; nothing to explain.",
            [_text("Not found", f"Incident '{arg}' is not in the incidents table. Use /incidents to list ids.")],
        )
        return Answer(body, not_found=True)

    auths = list(db.scalars(
        select(AuthorizationRecord).where(AuthorizationRecord.incident_id == incident.id)
        .order_by(AuthorizationRecord.created_at.asc(), AuthorizationRecord.id.asc())
    ))
    msg_ids = list(db.scalars(select(ConnectedMessage.id).where(ConnectedMessage.incident_id == incident.id)))
    linked_ids = [incident.id, *[a.id for a in auths], *msg_ids]
    entries = list(db.scalars(
        select(AuditLog).where(AuditLog.resource_id.in_(linked_ids))
        .order_by(AuditLog.timestamp.asc(), AuditLog.id.asc())
    ))

    threshold = ThreatPolicyEngine.threshold_for(incident.location_id)
    level, conf = incident.threat_level, incident.confidence
    flag = bool(getattr(incident, "sensor_disagreement", False))
    expected = ThreatPolicyEngine.decide(level, conf, flag, incident.location_id)
    recorded, recorded_from = _recorded_initial_workflow(incident, entries)

    if recorded is None:
        rule, consistent = expected.rule, None
    elif recorded == expected.workflow_status:
        rule, consistent = expected.rule, True
    elif recorded == "fallback_held" and not flag:
        # Held although neither rule fires now: a record from before the flag was stored, or a changed zone threshold.
        rule, consistent = "sensor_disagreement", True
    else:
        rule, consistent = "unexplained", False

    if rule == "confidence_fallback":
        reason = (f"Confidence {conf}% is below the {threshold:g}% fallback threshold, so automation is overridden: "
                  f"routed to fallback_held and queued for supervisor review.")
    elif rule == "sensor_disagreement":
        reason = (f"Confidence {conf}% meets the {threshold:g}% zone threshold, but the incident was held in fallback_held "
                  f"because the arbitrator flagged a sensor disagreement"
                  + (" (flag stored on the incident)." if flag else " (the flag is not stored on this older record)."))
    elif rule == "auto_dispatch":
        reason = f"Confidence {conf}% meets the {threshold:g}% threshold and level {level} is L1/L2, so it was auto-dispatched without human review."
    elif rule == "human_review":
        reason = (f"Confidence {conf}% meets the {threshold:g}% threshold and level {level} is L3-L5, so it needs human "
                  f"authorization (required role: {expected.required_role}).")
    else:
        reason = (f"The stored initial routing '{recorded}' does not match the policy result '{expected.workflow_status}' "
                  f"for level {level} at {conf}% confidence; the record cannot be explained by the policy.")

    blocks = [
        _kv("Incident", [
            ("id", incident.id), ("source", incident.source), ("threat_level", level), ("confidence_pct", conf),
            ("timestamp", _iso(incident.timestamp)), ("location_id", incident.location_id), ("summary", incident.summary),
            ("workflow_status", incident.workflow_status), ("authorization_status", incident.authorization_status),
            ("communication_status", incident.communication_status), ("policy_version", incident.policy_version),
            ("decision_reason", incident.decision_reason),
        ]),
        _kv("Policy evaluation (ThreatPolicyEngine)", [
            ("confidence_threshold_pct", threshold), ("rule_applied", rule),
            ("policy_expected_workflow", expected.workflow_status),
            ("recorded_initial_workflow", recorded), ("recorded_from", recorded_from),
            ("consistent_with_policy", consistent), ("explanation", reason),
        ]),
        _table("Authorization records", ["id", "required_role", "decision", "reviewer_id", "created_at", "reason"],
               [[a.id, a.required_role, a.decision, a.reviewer_id, _iso(a.created_at), a.reason] for a in auths]),
        _audit_table("Audit entries (incident, its authorizations and dispatches)", entries),
    ]
    citations = [_incident_citation(incident), *[_audit_citation(e) for e in entries]]
    summary = (f"{incident.id} ({level}, {conf}% confidence) was routed to "
               f"{recorded or expected.workflow_status} by rule '{rule}'. {reason}")
    return Answer(_response(query, command, True, summary, blocks, citations))


# --------------------------------------------------------------------------- /incidents

def _parse_incident_filters(rest: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    filters: Dict[str, Any] = {"min_level": None, "hours": None, "demo": False}
    level = _LEVEL_FILTER_RE.search(rest)
    if level:
        filters["min_level"] = int(level.group(1))
    hours = _HOURS_FILTER_RE.search(rest)
    if hours:
        filters["hours"] = int(hours.group(1))
        if not 1 <= filters["hours"] <= MAX_FILTER_HOURS:
            return None, f"Hours filter must be between 1h and {MAX_FILTER_HOURS}h."
    filters["demo"] = bool(_DEMO_FILTER_RE.search(rest))
    leftover = _DEMO_FILTER_RE.sub("", _HOURS_FILTER_RE.sub("", _LEVEL_FILTER_RE.sub("", rest))).split()
    if leftover:
        return None, f"Unrecognised filter(s): {' '.join(leftover)}."
    return filters, None


def _incidents(db: Session, query: str, rest: str) -> Answer:
    filters, error = _parse_incident_filters(rest)
    if filters is None:
        return _usage(query, "/incidents", error or "Invalid filters.")
    parts = ["/incidents"]
    conditions = []
    if filters["min_level"]:
        parts.append(f"level>=L{filters['min_level']}")
        conditions.append(Incident.threat_level.in_([f"L{n}" for n in range(filters["min_level"], 6)]))
    if filters["hours"]:
        parts.append(f"{filters['hours']}h")
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=filters["hours"])
        conditions.append(Incident.timestamp >= cutoff)
    if filters["demo"]:
        parts.append("demo")
    else:
        conditions.append(Incident.source != "demo")
    command = " ".join(parts)

    total = db.execute(select(func.count()).select_from(Incident).where(*conditions)).scalar_one()
    rows = list(db.scalars(
        select(Incident).where(*conditions).order_by(Incident.timestamp.desc(), Incident.id.desc()).limit(MAX_TABLE_ROWS)
    ))
    scope = "operational and demo" if filters["demo"] else "operational (demo hidden)"
    summary = f"{total} {scope} incident(s) match; showing {len(rows)} newest."
    blocks = [_table(
        "Incidents", ["id", "timestamp", "threat_level", "confidence_pct", "workflow_status", "authorization_status", "source"],
        [[i.id, _iso(i.timestamp), i.threat_level, i.confidence, i.workflow_status, i.authorization_status, i.source] for i in rows],
    )]
    return Answer(_response(query, command, True, summary, blocks, [_incident_citation(i) for i in rows]))


# --------------------------------------------------------------------------- /audit

def _audit(db: Session, query: str, arg: str) -> Answer:
    command = f"/audit {arg}" if arg else "/audit"
    if arg and not _TOKEN_RE.match(arg):
        return _usage(query, command, "Usage: /audit [<resource_id>].")

    resource_ids = [arg] if arg else None
    if arg:
        # An incident id also covers the authorizations and dispatches that belong to it.
        resource_ids += list(db.scalars(select(AuthorizationRecord.id).where(AuthorizationRecord.incident_id == arg)))
        resource_ids += list(db.scalars(select(ConnectedMessage.id).where(ConnectedMessage.incident_id == arg)))
    conditions = [AuditLog.resource_id.in_(resource_ids)] if resource_ids else []

    total = db.execute(select(func.count()).select_from(AuditLog).where(*conditions)).scalar_one()
    entries = list(db.scalars(
        select(AuditLog).where(*conditions).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(MAX_TABLE_ROWS)
    ))
    chain = verify_audit_chain(db)
    chain_txt = "valid" if chain["valid"] else f"BROKEN at {chain['broken_at_id']} ({chain['broken_reason']})"
    scope = f" for {arg}" if arg else ""
    summary = f"{total} audit entr{'y' if total == 1 else 'ies'}{scope}; showing {len(entries)} newest. Hash chain over {chain['count']} entries: {chain_txt}."
    blocks = [
        _audit_table("Audit entries", entries),
        _kv("Chain verification (full)", [(k, chain[k]) for k in ("valid", "count", "head_hash", "broken_at_id", "broken_reason")]),
    ]
    return Answer(_response(query, command, True, summary, blocks, [_audit_citation(e) for e in entries]))


# --------------------------------------------------------------------------- /model

def _load_json(directory: Optional[Path], name: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if directory is None:
        return None, None
    path = directory / name
    if not path.is_file():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, f"ml/reports/{name} is unreadable ({type(exc).__name__})"


def _dig(data: Optional[Dict[str, Any]], *keys: str) -> Any:
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _model(query: str, reports_dir: Optional[Path], model_card_path: Optional[Path]) -> Answer:
    status = model_loader.get_model_status()
    manifest, manifest_err = _load_json(reports_dir, "manifest.json")
    final, final_err = _load_json(reports_dir, "final.json")
    card_header: Optional[str] = None
    if model_card_path is not None and model_card_path.is_file():
        for line in model_card_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("Version "):
                card_header = line
                break

    blocks: List[Dict[str, Any]] = []
    citations: List[Dict[str, str]] = []
    notes = [n for n in (manifest_err, final_err) if n]
    if manifest:
        blocks.append(_kv("Model manifest (ml/reports/manifest.json)", [
            ("name", manifest.get("name")), ("version", manifest.get("version")),
            ("onnx_sha256", manifest.get("onnx_sha256")), ("imgsz", manifest.get("imgsz")),
            ("class_count", len(manifest.get("classes") or [])), ("conf_threshold", manifest.get("conf_threshold")),
            ("generated_at_utc", manifest.get("generated_at_utc")), ("smoke", manifest.get("smoke")),
        ]))
        citations.append({"type": "model_card", "id": "ml/reports/manifest.json", "label": "Model manifest"})
    if final:
        blocks.append(_kv("Evaluation (ml/reports/final.json, ONNX)", [
            ("split", final.get("split")), ("n_images", _dig(final, "onnx", "metrics", "n_images")),
            ("map50", _dig(final, "onnx", "metrics", "map50")), ("map50_95", _dig(final, "onnx", "metrics", "map50_95")),
            ("generated_at_utc", final.get("generated_at_utc")), ("smoke", final.get("smoke")),
        ]))
        citations.append({"type": "model_card", "id": "ml/reports/final.json", "label": "Final evaluation report"})
    if card_header:
        blocks.append(_kv("Model card (docs/MODEL_CARD.md)", [("header", card_header)]))
        citations.append({"type": "model_card", "id": "docs/MODEL_CARD.md", "label": "Vigil model card"})

    matches = (manifest.get("onnx_sha256") == status["sha256"]) if manifest and status["sha256"] else None
    blocks.append(_kv("Live model (model_loader)", [
        ("loaded", status["loaded"]), ("source", status["source"]), ("repo", status["repo"]),
        ("revision", status["revision"]), ("sha256_prefix", status["sha256_prefix"]),
        ("sha256_verified", status["sha256_verified"]), ("calibration_available", status["calibration"]["available"]),
        ("manifest_sha256_matches_live", matches),
    ]))
    if notes:
        blocks.append(_text("Notes", "; ".join(notes)))

    if manifest or final:
        bits = []
        if manifest:
            bits.append(f"{manifest.get('name')} {manifest.get('version')}")
        if final:
            smoke = " (smoke run, not a real evaluation)" if final.get("smoke") else ""
            bits.append(f"{final.get('split')} mAP50 {_dig(final, 'onnx', 'metrics', 'map50')} / "
                        f"mAP50-95 {_dig(final, 'onnx', 'metrics', 'map50_95')} over "
                        f"{_dig(final, 'onnx', 'metrics', 'n_images')} images{smoke}")
        bits.append("loaded in this process" if status["loaded"] else "not loaded in this process yet")
        summary = "; ".join(bits) + "."
    else:
        summary = ("ml/reports is not available in this deployment; showing live model loader status only "
                   f"(loaded={status['loaded']}, source={status['source']}).")
    return Answer(_response(query, "/model", True, summary, blocks, citations))


# --------------------------------------------------------------------------- /health

def _health(db: Session, query: str, uptime_s: Optional[float]) -> Answer:
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except SQLAlchemyError:
        db_ok = False
    status = model_loader.get_model_status()
    chain_valid: Optional[bool] = None
    if db_ok:
        chain_valid = verify_audit_chain(db, tail=QUICK_CHECK_TAIL)["valid"]
    rows = [
        ("status", "healthy" if db_ok else "degraded"), ("database", db.get_bind().dialect.name),
        ("database_connected", db_ok), ("uptime_s", round(uptime_s, 2) if uptime_s is not None else None),
        ("model_loaded", status["loaded"]), ("model_repo", settings.HF_MODEL_REPO),
        ("model_sha256_prefix", status["sha256_prefix"]), ("policy_version", settings.POLICY_VERSION),
        (f"audit_chain_valid (newest {QUICK_CHECK_TAIL})", chain_valid),
    ]
    summary = (f"Service {'healthy' if db_ok else 'degraded'}; database {'connected' if db_ok else 'unreachable'}, "
               f"model {'loaded' if status['loaded'] else 'not loaded'}, audit chain "
               f"{'unknown' if chain_valid is None else ('valid' if chain_valid else 'BROKEN')}.")
    return Answer(_response(query, "/health", True, summary, [_kv("Live health", rows)]))


# --------------------------------------------------------------------------- natural-language fallback

def _interpret(text_in: str) -> Optional[str]:
    """Map a free-text question to one of the 5 supported commands by keywords; None if none apply."""
    q = text_in.lower()
    ids = _ID_IN_TEXT_RE.findall(text_in)
    if ids and re.search(r"\b(why|explain|routed|routing|reason|decision|decided)\b", q) and ids[0].upper().startswith("INC-"):
        return f"/why {ids[0].upper()}"
    if re.search(r"\b(audit|ledger|hash chain|chain|tamper\w*)\b", q):
        return f"/audit {ids[0].upper()}" if ids else "/audit"
    if re.search(r"\b(incidents?|alerts?|threats?)\b", q):
        parts = ["/incidents"]
        level = (re.search(r"\bl([1-5])\s*(?:\+|or\s+(?:above|higher|more)|and\s+(?:above|higher|up))", q)
                 or re.search(r"(?:>=|at least)\s*l?([1-5])\b", q))
        if level:
            parts.append(f"level>=L{level.group(1)}")
        hours = re.search(r"\b(\d{1,3})\s*(?:h|hrs?|hours?)\b", q)
        if hours:
            parts.append(f"{hours.group(1)}h")
        elif re.search(r"\b(today|last day|past day)\b", q):
            parts.append("24h")
        if re.search(r"\bdemo\b", q):
            parts.append("demo")
        return " ".join(parts)
    if re.search(r"\b(model|vigil|map|map50|accuracy|metrics?|onnx|checkpoint)\b", q):
        return "/model"
    if re.search(r"\b(health|healthy|uptime|alive|status|running)\b", q):
        return "/health"
    return None


# --------------------------------------------------------------------------- entry point

def answer(
    db: Session,
    query: str,
    *,
    reports_dir: Optional[Path] = None,
    model_card_path: Optional[Path] = None,
    uptime_s: Optional[float] = None,
) -> Answer:
    """Resolve `query` (a slash command or a natural question) to a grounded answer. Read-only."""
    stripped = query.strip()
    resolved = stripped if stripped.startswith("/") else _interpret(stripped)
    if resolved is None:
        return Answer(_response(query, None, False, "Not answerable from records"))

    parts = resolved[1:].split(None, 1)
    name = parts[0].lower() if parts else ""
    rest = parts[1].strip() if len(parts) > 1 else ""
    if name == "why":
        return _why(db, query, rest)
    if name == "incidents":
        return _incidents(db, query, rest)
    if name == "audit":
        return _audit(db, query, rest)
    if name == "model":
        return _model(query, reports_dir, model_card_path)
    if name == "health":
        return _health(db, query, uptime_s)
    return Answer(_response(query, None, False, f"Unknown command '/{name}'."))
