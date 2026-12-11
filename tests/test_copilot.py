"""Deterministic read-only Operator Console: golden queries, never-fabricate, no writes, rate limit."""
import contextlib
import datetime
import json
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import event, func, select

from app.api import copilot as copilot_api
from app.core.database import SessionLocal, engine
from app.main import app
from app.models.entities import AuditLog, AuthorizationRecord, Incident
from app.services.copilot_engine import SUPPORTED_COMMANDS

REPORTS = Path(__file__).resolve().parents[1] / "ml" / "reports"
RESPONSE_KEYS = {"query", "mode", "grounded", "command", "summary", "blocks", "citations", "supported_commands"}


@pytest.fixture(autouse=True)
def _fresh_limiter():
    copilot_api._limiter.reset()
    yield
    copilot_api._limiter.reset()


@pytest.fixture()
def grounding():
    """Point the console at other report files for one test. (pytest's monkeypatch cannot restore Starlette
    `State` attributes: it deletes them on undo, which would break every later test.)"""
    saved = (app.state.reports_dir, app.state.model_card_path)
    yield app.state
    app.state.reports_dir, app.state.model_card_path = saved


def ask(client, query, **kwargs):
    return client.post("/api/copilot/query", json={"query": query}, **kwargs)


def block(body, title_prefix):
    return next(b for b in body["blocks"] if b["title"].startswith(title_prefix))


def kv(body, title_prefix):
    return {r["key"]: r["value"] for r in block(body, title_prefix)["rows"]}


def make_incident(client, level="L3", confidence=90.0, **extra):
    res = client.post("/api/incidents/evaluate", json={
        "threat_level": level, "confidence": confidence, "location_id": "LOC-NORTH-01", "summary": "copilot test",
        "description": "d", "sensors_contributing": ["CAM-NORTH-04"], **extra})
    assert res.status_code == 200, res.text
    return res.json()["incident"]["id"]


@contextlib.contextmanager
def raw_incident(**overrides):
    """Insert an incident straight into the DB (e.g. with an old timestamp or inconsistent routing), then remove it."""
    fields = dict(id=f"INC-TEST-{uuid.uuid4().hex[:8].upper()}", threat_level="L3", confidence=90.0,
                  summary="raw", workflow_status="pending_authorization", authorization_status="pending")
    fields.update(overrides)
    db = SessionLocal()
    try:
        db.add(Incident(**fields))
        db.commit()
        yield fields["id"]
    finally:
        db.query(Incident).filter(Incident.id == fields["id"]).delete()
        db.commit()
        db.close()


# --------------------------------------------------------------------------- contract

def test_response_contract_and_supported_commands(client):
    res = ask(client, "/health")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == RESPONSE_KEYS
    assert body["mode"] == "deterministic" and body["grounded"] is True and body["command"] == "/health"
    assert body["supported_commands"] == SUPPORTED_COMMANDS and len(SUPPORTED_COMMANDS) == 5
    assert all(c["type"] in {"incident", "audit", "model_card"} for c in body["citations"])


@pytest.mark.parametrize("payload", [{"query": "   "}, {"query": "x" * 501}, {}, {"query": 5}])
def test_invalid_request_bodies_are_rejected(client, payload):
    assert client.post("/api/copilot/query", json=payload).status_code == 422


# --------------------------------------------------------------------------- /why

def test_why_human_review_cites_incident_and_audit_entry(client):
    incident_id = make_incident(client, "L3", 90.0)
    body = ask(client, f"/why {incident_id}").json()
    assert body["grounded"] is True and body["command"] == f"/why {incident_id}"
    policy = kv(body, "Policy evaluation")
    assert policy["rule_applied"] == "human_review" and policy["policy_expected_workflow"] == "pending_authorization"
    assert policy["consistent_with_policy"] is True and policy["confidence_threshold_pct"] == 70.0  # LOC-NORTH-01 zone threshold
    assert policy["recorded_from"].startswith("audit entry AUD-")
    assert "L3-L5" in policy["explanation"] and "supervisor" in policy["explanation"]
    assert kv(body, "Incident")["source"] == "operational"
    cites = body["citations"]
    assert cites[0] == {"type": "incident", "id": incident_id, "label": f"{incident_id} L3 pending_authorization"}
    audit_cites = [c for c in cites if c["type"] == "audit"]
    assert len(audit_cites) == 1 and audit_cites[0]["id"].startswith("AUD-")
    assert len(block(body, "Authorization records")["rows"]) == 1


def test_why_low_confidence_fallback(client):
    incident_id = make_incident(client, "L2", 60.0)
    body = ask(client, f"/why {incident_id}").json()
    policy = kv(body, "Policy evaluation")
    assert policy["rule_applied"] == "confidence_fallback" and policy["policy_expected_workflow"] == "fallback_held"
    assert "below the 70% fallback threshold" in policy["explanation"]
    assert "fallback_held" in body["summary"]


def test_why_auto_dispatch_for_l1_l2(client):
    incident_id = make_incident(client, "L1", 95.0)
    policy = kv(ask(client, f"/why {incident_id}").json(), "Policy evaluation")
    assert policy["rule_applied"] == "auto_dispatch" and policy["recorded_initial_workflow"] == "automated_dispatched"
    assert "auto-dispatched" in policy["explanation"]


def test_why_sensor_disagreement_is_inferred_only_from_recorded_routing(client):
    incident_id = make_incident(client, "L4", 95.0, sensor_disagreement=True)
    policy = kv(ask(client, f"/why {incident_id}").json(), "Policy evaluation")
    assert policy["rule_applied"] == "sensor_disagreement" and policy["recorded_initial_workflow"] == "fallback_held"
    assert "flag stored on the incident" in policy["explanation"]


def test_why_after_a_decision_still_explains_the_original_routing_and_cites_the_decision(client, officer):
    incident_id = make_incident(client, "L3", 88.0)
    auth_id = next(q["auth_id"] for q in client.get("/api/authorizations/queue").json() if q["incident_id"] == incident_id)
    assert client.post(f"/api/authorizations/{auth_id}/decide", json={
        "decision": "dismissed", "reason": "false positive confirmed"}, headers=officer("supervisor")).status_code == 200
    body = ask(client, f"/why {incident_id}").json()
    assert kv(body, "Incident")["workflow_status"] == "authorized_dismissed"
    policy = kv(body, "Policy evaluation")
    assert policy["recorded_initial_workflow"] == "pending_authorization" and policy["rule_applied"] == "human_review"
    assert block(body, "Authorization records")["rows"][0][2] == "dismissed"
    assert {"INCIDENT_CLASSIFIED_AND_ROUTED", "HITL_DECISION_DISMISSED"} <= {r[2] for r in block(body, "Audit entries")["rows"]}
    assert sum(c["type"] == "audit" for c in body["citations"]) == 2


def test_why_seeded_incident_without_audit_history_is_explained_from_the_policy(client):
    body = ask(client, "/why INC-2026-9041").json()
    policy = kv(body, "Policy evaluation")
    assert body["grounded"] is True and policy["rule_applied"] == "human_review"
    assert policy["recorded_from"].startswith("current incident record")
    assert not [c for c in body["citations"] if c["type"] == "audit"]


def test_why_never_explains_a_record_that_contradicts_the_policy(client):
    with raw_incident(threat_level="L5", confidence=90.0, workflow_status="automated_dispatched",
                      authorization_status="not_required") as incident_id:
        body = ask(client, f"/why {incident_id}").json()
    policy = kv(body, "Policy evaluation")
    assert policy["rule_applied"] == "unexplained" and policy["consistent_with_policy"] is False
    assert "cannot be explained" in policy["explanation"]


def test_why_fabricated_incident_id_is_rejected_with_404_and_nothing_invented(client):
    db = SessionLocal()
    before = db.execute(select(func.count()).select_from(Incident)).scalar_one()
    db.close()
    res = ask(client, "/why INC-2026-FFFFFF")
    assert res.status_code == 404
    body = res.json()
    assert set(body) == RESPONSE_KEYS
    assert body["grounded"] is False and body["citations"] == [] and body["command"] == "/why INC-2026-FFFFFF"
    assert "INC-2026-FFFFFF" in body["summary"] and "exists" in body["summary"]
    assert [b["type"] for b in body["blocks"]] == ["text"]
    natural = ask(client, "why was INC-2026-EEEEEE routed to fallback?")
    assert natural.status_code == 404 and natural.json()["citations"] == []
    db = SessionLocal()
    assert db.execute(select(func.count()).select_from(Incident)).scalar_one() == before
    db.close()


@pytest.mark.parametrize("query", ["/why", "/why a/b", "/why INC-1; DROP TABLE incidents", "/why " + "A" * 200])
def test_why_requires_a_well_formed_id(client, query):
    res = ask(client, query)
    assert res.status_code == 200
    body = res.json()
    assert body["grounded"] is False and body["citations"] == [] and "Usage" in body["summary"]


# --------------------------------------------------------------------------- /incidents

def test_incidents_hides_demo_by_default_and_demo_flag_includes_it(client):
    demo_id = make_incident(client, "L4", 91.0, source="demo")
    op_id = make_incident(client, "L4", 91.0)
    default = ask(client, "/incidents").json()
    ids = {r[0] for r in default["blocks"][0]["rows"]}
    assert op_id in ids and demo_id not in ids and default["command"] == "/incidents"
    assert "demo hidden" in default["summary"]
    with_demo = ask(client, "/incidents demo").json()
    rows = {r[0]: r for r in with_demo["blocks"][0]["rows"]}
    assert demo_id in rows and op_id in rows and rows[demo_id][-1] == "demo" and rows[op_id][-1] == "operational"
    assert with_demo["command"] == "/incidents demo"
    assert {c["id"] for c in with_demo["citations"]} == set(rows) and all(c["type"] == "incident" for c in with_demo["citations"])


def test_incidents_level_filter(client):
    make_incident(client, "L5", 95.0)
    body = ask(client, "/incidents level>=L4").json()
    levels = [r[2] for r in body["blocks"][0]["rows"]]
    assert levels and set(levels) <= {"L4", "L5"} and body["command"] == "/incidents level>=L4"
    spaced = ask(client, "/incidents level >= L5").json()
    assert {r[2] for r in spaced["blocks"][0]["rows"]} == {"L5"}


def test_incidents_time_window_excludes_old_rows(client):
    count = lambda q: int(ask(client, q).json()["summary"].split()[0])  # noqa: E731
    all_before, day_before = count("/incidents"), count("/incidents 24h")
    old = datetime.datetime.utcnow() - datetime.timedelta(hours=72)
    with raw_incident(timestamp=old):
        assert count("/incidents") == all_before + 1
        assert count("/incidents 24h") == day_before
        assert count("/incidents 96h") == day_before + 1  # the 72h-old row falls inside a 96h window


@pytest.mark.parametrize("query", ["/incidents bogus", "/incidents level>=L9", "/incidents 0h", "/incidents 9999h"])
def test_incidents_rejects_unrecognised_filters_instead_of_ignoring_them(client, query):
    body = ask(client, query).json()
    assert body["grounded"] is False and body["blocks"][0]["type"] == "text"


# --------------------------------------------------------------------------- /audit

def test_audit_returns_entries_and_full_chain_verification(client):
    incident_id = make_incident(client, "L3", 90.0)
    body = ask(client, "/audit").json()
    assert body["grounded"] is True and body["command"] == "/audit"
    chain = kv(body, "Chain verification")
    assert chain["valid"] is True and chain["count"] >= 1 and len(chain["head_hash"]) == 64
    assert "Hash chain over" in body["summary"] and "valid" in body["summary"]
    assert 1 <= len(block(body, "Audit entries")["rows"]) <= 25
    scoped = ask(client, f"/audit {incident_id}").json()
    assert [r[2] for r in block(scoped, "Audit entries")["rows"]] == ["INCIDENT_CLASSIFIED_AND_ROUTED"]
    assert scoped["citations"][0]["type"] == "audit" and scoped["citations"][0]["id"].startswith("AUD-")


def test_audit_for_an_incident_includes_its_authorization_decisions(client, officer):
    incident_id = make_incident(client, "L3", 90.0)
    auth_id = next(q["auth_id"] for q in client.get("/api/authorizations/queue").json() if q["incident_id"] == incident_id)
    client.post(f"/api/authorizations/{auth_id}/decide", json={
        "decision": "approved", "reason": "confirmed visually"}, headers=officer("supervisor"))
    actions = {r[2] for r in block(ask(client, f"/audit {incident_id}").json(), "Audit entries")["rows"]}
    assert actions == {"INCIDENT_CLASSIFIED_AND_ROUTED", "HITL_DECISION_APPROVED"}


def test_audit_unknown_resource_reports_zero_entries_not_invented_ones(client):
    body = ask(client, "/audit NOPE-123").json()
    assert body["grounded"] is True and body["citations"] == [] and body["summary"].startswith("0 audit entries for NOPE-123")


def test_audit_reports_a_broken_chain_instead_of_hiding_it(client):
    db = SessionLocal()
    try:
        head = db.scalars(select(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(1)).one()
        original = head.details
        head.details = "tampered in test"
        db.commit()
        try:
            body = ask(client, "/audit").json()
            chain = kv(body, "Chain verification")
            assert chain["valid"] is False and chain["broken_at_id"] == head.id and "BROKEN" in body["summary"]
        finally:
            head.details = original
            db.commit()
    finally:
        db.close()
    assert kv(ask(client, "/audit").json(), "Chain verification")["valid"] is True


# --------------------------------------------------------------------------- /model

def test_model_cites_real_reports_and_quotes_their_numbers(client):
    manifest = json.loads((REPORTS / "manifest.json").read_text(encoding="utf-8"))
    final = json.loads((REPORTS / "final.json").read_text(encoding="utf-8"))
    body = ask(client, "/model").json()
    assert body["grounded"] is True and body["command"] == "/model"
    assert [(c["type"], c["id"]) for c in body["citations"]] == [
        ("model_card", "ml/reports/manifest.json"), ("model_card", "ml/reports/final.json"), ("model_card", "docs/MODEL_CARD.md")]
    metrics = final["onnx"]["metrics"]
    assert str(metrics["map50"]) in body["summary"] and str(metrics["map50_95"]) in body["summary"]
    assert kv(body, "Model manifest")["onnx_sha256"] == manifest["onnx_sha256"]
    assert kv(body, "Evaluation")["split"] == final["split"]
    assert kv(body, "Model card")["header"].startswith("Version ")
    assert "manifest_sha256_matches_live" in kv(body, "Live model")


def test_model_falls_back_to_live_loader_status_when_reports_are_absent(client, grounding):
    grounding.reports_dir = None
    grounding.model_card_path = None
    body = ask(client, "/model").json()
    assert body["grounded"] is True and body["citations"] == []
    assert body["summary"].startswith("ml/reports is not available in this deployment")
    assert [b["title"] for b in body["blocks"]] == ["Live model (model_loader)"]


def test_model_flags_smoke_reports_and_unreadable_files(client, grounding, tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"name": "Vigil", "version": "abc", "onnx_sha256": "0" * 64, "classes": ["a"]}))
    (tmp_path / "final.json").write_text("{not json")
    grounding.reports_dir = tmp_path
    grounding.model_card_path = None
    body = ask(client, "/model").json()
    assert [c["id"] for c in body["citations"]] == ["ml/reports/manifest.json"]
    assert "unreadable" in block(body, "Notes")["text"]
    (tmp_path / "final.json").write_text(json.dumps({"split": "val", "smoke": True, "onnx": {"metrics": {"map50": 0.5, "map50_95": 0.25, "n_images": 3}}}))
    assert "smoke run, not a real evaluation" in ask(client, "/model").json()["summary"]


# --------------------------------------------------------------------------- /health

def test_health_command_reports_live_state(client):
    body = ask(client, "/health").json()
    rows = kv(body, "Live health")
    assert rows["status"] == "healthy" and rows["database_connected"] is True
    assert isinstance(rows["uptime_s"], float) and rows["uptime_s"] >= 0
    assert [v for k, v in rows.items() if k.startswith("audit_chain_valid")] == [True]
    assert body["grounded"] is True and body["citations"] == []


# --------------------------------------------------------------------------- natural language + unsupported

@pytest.mark.parametrize("query,command", [
    ("why was INC-2026-9041 routed this way?", "/why INC-2026-9041"),
    ("Show me demo incidents from the last 24 hours at L3 or above", "/incidents level>=L3 24h demo"),
    ("list alerts today", "/incidents 24h"),
    ("what incidents are there", "/incidents"),
    ("is the audit chain intact?", "/audit"),
    ("show the audit trail for AUTH-1A2B3C4D", "/audit AUTH-1A2B3C4D"),
    ("what is the model accuracy?", "/model"),
    ("how long has the system been up, uptime?", "/health"),
])
def test_natural_queries_resolve_to_a_supported_command(client, query, command):
    body = ask(client, query).json()
    assert body["command"] == command and body["mode"] == "deterministic"


@pytest.mark.parametrize("query", ["what is the weather in Delhi", "write me a poem", "/shell ls -la", "/"])
def test_anything_else_is_not_answerable_from_records(client, query):
    body = ask(client, query).json()
    assert body["grounded"] is False and body["citations"] == [] and body["blocks"] == []
    assert body["supported_commands"] == SUPPORTED_COMMANDS
    if not query.startswith("/"):
        assert body["summary"] == "Not answerable from records" and body["command"] is None


# --------------------------------------------------------------------------- read-only guarantee

def test_every_command_is_read_only(client):
    incident_id = make_incident(client, "L3", 90.0)
    db = SessionLocal()
    counts = lambda: tuple(db.execute(select(func.count()).select_from(m)).scalar_one() for m in (Incident, AuditLog, AuthorizationRecord))  # noqa: E731
    before = counts()
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        for q in (f"/why {incident_id}", "/why INC-2026-000000", "/incidents demo", "/audit", f"/audit {incident_id}",
                  "/model", "/health", "is the audit chain intact?", "what is the weather"):
            ask(client, q)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert statements, "listener did not observe any SQL"
    writes = [s for s in statements if re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP|CREATE|TRUNCATE)\b", s, re.I)]
    assert writes == []
    assert counts() == before
    db.close()


# --------------------------------------------------------------------------- rate limit

def test_rate_limit_blocks_after_the_limit_and_recovers(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(copilot_api, "_limiter", copilot_api.SlidingWindowLimiter(3, 60.0, clock=lambda: now[0]))
    assert [ask(client, "/health").status_code for _ in range(3)] == [200, 200, 200]
    blocked = ask(client, "/health")
    assert blocked.status_code == 429 and "Rate limit exceeded" in blocked.json()["detail"]
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert ask(client, "/health", headers={"X-Forwarded-For": "203.0.113.5"}).status_code == 200  # separate client bucket
    now[0] += 61.0
    assert ask(client, "/health").status_code == 200


def test_default_limit_is_60_requests_per_minute_per_client(client):
    assert copilot_api.RATE_LIMIT_PER_MIN == 60
    headers = {"X-Forwarded-For": "198.51.100.7, 10.0.0.1"}
    statuses = [ask(client, "/model", headers=headers).status_code for _ in range(61)]
    assert statuses[:60] == [200] * 60 and statuses[60] == 429
    assert ask(client, "/model").status_code == 200  # other clients are unaffected
