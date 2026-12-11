"""Hash-chained audit log: append/verify semantics, canonical format (F3 browser parity), API, concurrency."""
import datetime
import hashlib
import json
import threading
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import AuditLog
from app.services.audit_chain import (
    GENESIS_HASH, append_audit_entry, canonical_payload, canonical_timestamp, compute_entry_hash, verify_audit_chain,
)

# Golden vector for the browser (SubtleCrypto) implementation: fields -> exact JSON text -> SHA-256 hex.
GOLDEN_FIELDS = dict(
    id="AUD-000000000001",
    timestamp=datetime.datetime(2026, 12, 2, 10, 15, 30, 123456),
    user_identity="Meera Chaudhari (meera@example.test)",
    action="HITL_DECISION_APPROVED",
    resource_type="AuthorizationRecord",
    resource_id="AUTH-0A1B2C3D",
    details='Décision: approved — "ok" ✓\n/ line2',
    previous_hash="0" * 64,
)
GOLDEN_JSON = (
    '{"action":"HITL_DECISION_APPROVED","details":"Décision: approved — \\"ok\\" ✓\\n/ line2",'
    '"id":"AUD-000000000001","previous_hash":"' + "0" * 64 + '","resource_id":"AUTH-0A1B2C3D",'
    '"resource_type":"AuthorizationRecord","timestamp_iso":"2026-12-02T10:15:30.123456",'
    '"user_identity":"Meera Chaudhari (meera@example.test)"}'
)
GOLDEN_HASH = "985d27715fe0314603f8bf63ec6dfcf624962f84633ed25140da893b3e6e6e8d"
GOLDEN_NULL_HASH = "68c9eb603391b4a2204f328d4220c9390b3ba302c186019d2d069099b1b0807f"


@pytest.fixture()
def chain_db():
    """Isolated in-memory DB holding only the audit table (the shared test DB is never touched)."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    try:
        yield db
    finally:
        db.close()
        eng.dispose()


def _append(db, n=1, prefix="ACT"):
    return [append_audit_entry(db, f"user{i}", f"{prefix}_{i}", "Thing", f"RES-{i}", f"detail {i}") for i in range(n)]


def _rehash(entry):
    entry.entry_hash = compute_entry_hash(entry)


# --------------------------------------------------------------------------- canonical format

def test_canonical_payload_matches_golden_vector():
    text = canonical_payload(**GOLDEN_FIELDS)
    assert text == GOLDEN_JSON
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == GOLDEN_HASH


def test_canonical_payload_nulls_for_missing_optional_fields():
    text = canonical_payload(**{**GOLDEN_FIELDS, "resource_id": None, "details": None})
    assert '"details":null' in text and '"resource_id":null' in text
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == GOLDEN_NULL_HASH


def test_canonical_timestamp_is_naive_utc_with_six_fraction_digits():
    assert canonical_timestamp(datetime.datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05.000000"
    aware = datetime.datetime(2026, 1, 2, 5, 4, 5, 7, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))
    assert canonical_timestamp(aware) == "2026-01-02T03:04:05.000007"


# --------------------------------------------------------------------------- append / verify

def test_empty_chain_is_valid(chain_db):
    assert verify_audit_chain(chain_db) == {
        "valid": True, "count": 0, "head_hash": None, "broken_at_id": None, "broken_reason": None,
    }


def test_first_entry_links_to_genesis_and_chain_links_forward(chain_db):
    a, b, c = _append(chain_db, 3)
    assert a.previous_hash == GENESIS_HASH == "0" * 64
    assert b.previous_hash == a.entry_hash and c.previous_hash == b.entry_hash
    assert all(len(e.entry_hash) == 64 and e.entry_hash == compute_entry_hash(e) for e in (a, b, c))
    assert verify_audit_chain(chain_db) == {
        "valid": True, "count": 3, "head_hash": c.entry_hash, "broken_at_id": None, "broken_reason": None,
    }


def test_append_flushes_but_does_not_commit(chain_db):
    (entry,) = _append(chain_db)
    chain_db.rollback()
    assert chain_db.get(AuditLog, entry.id) is None


def test_timestamps_strictly_increase_even_if_the_head_is_in_the_future(chain_db):
    (head,) = _append(chain_db)
    head.timestamp = datetime.datetime.utcnow() + datetime.timedelta(hours=1)
    _rehash(head)
    chain_db.flush()
    (nxt,) = _append(chain_db)
    assert nxt.timestamp == head.timestamp + datetime.timedelta(microseconds=1)
    assert verify_audit_chain(chain_db)["valid"] is True


def test_edited_entry_is_detected_at_that_entry(chain_db):
    a, b, c = _append(chain_db, 3)
    b.details = "tampered"
    chain_db.flush()
    result = verify_audit_chain(chain_db)
    assert result["valid"] is False and result["broken_at_id"] == b.id
    assert result["broken_reason"].startswith("entry_hash mismatch")
    assert result["count"] == 3 and result["head_hash"] == c.entry_hash
    chain_db.rollback()
    assert verify_audit_chain(chain_db)["valid"] is True


def test_deleted_entry_is_detected_at_the_next_entry(chain_db):
    a, b, c = _append(chain_db, 3)
    chain_db.delete(b)
    chain_db.flush()
    result = verify_audit_chain(chain_db)
    assert (result["valid"], result["broken_at_id"]) == (False, c.id)
    assert result["broken_reason"].startswith("previous_hash mismatch")


def test_rehashing_a_tampered_entry_still_breaks_the_next_link(chain_db):
    a, b, c = _append(chain_db, 3)
    b.details = "tampered"
    _rehash(b)
    chain_db.flush()
    assert verify_audit_chain(chain_db)["broken_at_id"] == c.id


def test_first_entry_must_link_to_genesis(chain_db):
    a, b = _append(chain_db, 2)
    a.previous_hash = "f" * 64
    _rehash(a)
    chain_db.flush()
    assert verify_audit_chain(chain_db)["broken_at_id"] == a.id


def test_tail_verification_only_covers_the_newest_window(chain_db):
    entries = _append(chain_db, 6)
    assert verify_audit_chain(chain_db, tail=3)["valid"] is True
    entries[1].details = "old tamper"
    chain_db.flush()
    assert verify_audit_chain(chain_db, tail=3)["valid"] is True      # outside the window
    assert verify_audit_chain(chain_db)["broken_at_id"] == entries[1].id  # full check sees it
    entries[4].details = "recent tamper"
    chain_db.flush()
    result = verify_audit_chain(chain_db, tail=3)
    assert (result["valid"], result["broken_at_id"]) == (False, entries[4].id)


def test_non_ascii_details_roundtrip_through_the_database(chain_db):
    entry = append_audit_entry(chain_db, "ü", "ACT", "T", None, "Décision — ✓  ")
    chain_db.commit()
    chain_db.expire_all()
    assert verify_audit_chain(chain_db)["valid"] is True
    assert chain_db.get(AuditLog, entry.id).entry_hash == compute_entry_hash(entry)


# --------------------------------------------------------------------------- real flows write real chain entries

def _evaluate(client, **overrides):
    body = {
        "threat_level": "L3", "confidence": 90.0, "location_id": "LOC-NORTH-01", "summary": "chain test",
        "description": "d", "sensors_contributing": ["CAM-NORTH-04"], **overrides,
    }
    res = client.post("/api/incidents/evaluate", json=body)
    assert res.status_code == 200, res.text
    return res.json()["incident"]


def _entries_for(client, resource_id):
    res = client.get("/api/audit", params={"resource_id": resource_id, "limit": 500})
    assert res.status_code == 200
    return res.json()["items"]


def test_evaluate_appends_a_chained_entry_and_api_hashes_recompute_from_response_fields(client):
    incident = _evaluate(client)
    (entry,) = _entries_for(client, incident["id"])
    assert entry["action"] == "INCIDENT_CLASSIFIED_AND_ROUTED" and entry["user_identity"] == "SYSTEM_AI_ENGINE"
    assert entry["entry_hash"] != entry["previous_hash"] and len(entry["entry_hash"]) == 64
    assert entry["previous_hash"] != "GENESIS_OR_CHAIN"
    # Browser-parity check: rebuild the hash from ONLY the fields the API returned, per the documented format.
    payload = {
        "id": entry["id"], "timestamp_iso": entry["timestamp"], "user_identity": entry["user_identity"],
        "action": entry["action"], "resource_type": entry["resource_type"], "resource_id": entry["resource_id"],
        "details": entry["details"], "previous_hash": entry["previous_hash"],
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == entry["entry_hash"]
    assert client.get("/api/audit/verify").json()["valid"] is True


def test_every_audit_writing_endpoint_extends_one_valid_chain(client, officer):
    incident = _evaluate(client, threat_level="L3")
    queue = client.get("/api/authorizations/queue").json()
    auth_id = next(q["auth_id"] for q in queue if q["incident_id"] == incident["id"])
    decided = client.post(f"/api/authorizations/{auth_id}/decide", json={
        "decision": "approved", "reason": "verified on thermal"}, headers=officer("supervisor"))
    assert decided.status_code == 200, decided.text
    (decision_entry,) = _entries_for(client, auth_id)
    assert decision_entry["action"] == "HITL_DECISION_APPROVED" and decision_entry["user_identity"] == "Cmdr Test"

    dispatch = client.post("/api/connected-systems/dispatch", json={
        "incident_id": incident["id"], "destination_system": "QRF", "payload_summary": "go"}, headers=officer("supervisor"))
    assert dispatch.status_code == 200
    (dispatch_entry,) = _entries_for(client, dispatch.json()["message_id"])
    assert dispatch_entry["action"] == "CONNECTED_SYSTEM_DISPATCH_TRANSMITTED"

    invite = client.post("/api/auth/invite/create", json={"role": "analyst", "sector": "All Sectors", "expiry_hours": 1},
                         headers=officer("administrator", "Admin Test"))
    assert invite.status_code == 200
    assert client.get("/api/audit", params={"action": "INVITE_TOKEN_ISSUED"}).json()["total"] >= 1

    verify = client.get("/api/audit/verify").json()
    assert verify["valid"] is True and verify["broken_at_id"] is None and verify["count"] >= 4


def test_audit_listing_is_paginated_newest_first_and_filterable(client):
    incident = _evaluate(client)
    _evaluate(client)
    page1 = client.get("/api/audit", params={"limit": 2, "offset": 0}).json()
    page2 = client.get("/api/audit", params={"limit": 2, "offset": 2}).json()
    assert page1["limit"] == 2 and page1["offset"] == 0 and len(page1["items"]) == 2
    assert page1["total"] == page2["total"] >= 2
    assert {e["id"] for e in page1["items"]}.isdisjoint({e["id"] for e in page2["items"]})
    stamps = [e["timestamp"] for e in page1["items"]]
    assert stamps == sorted(stamps, reverse=True)
    by_action = client.get("/api/audit", params={"action": "INCIDENT_CLASSIFIED_AND_ROUTED"}).json()
    assert by_action["total"] >= 2 and {e["action"] for e in by_action["items"]} == {"INCIDENT_CLASSIFIED_AND_ROUTED"}
    assert [e["resource_id"] for e in _entries_for(client, incident["id"])] == [incident["id"]]
    assert client.get("/api/audit", params={"resource_id": "NOPE-DOES-NOT-EXIST"}).json() == {
        "items": [], "total": 0, "limit": 50, "offset": 0}


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 501}, {"offset": -1}])
def test_audit_listing_rejects_bad_paging(client, params):
    assert client.get("/api/audit", params=params).status_code == 422


def test_verify_endpoint_returns_exactly_the_documented_keys(client):
    body = client.get("/api/audit/verify").json()
    assert set(body) == {"valid", "count", "head_hash", "broken_at_id", "broken_reason"}


def test_health_reports_uptime_and_audit_chain_validity(client):
    first = client.get("/api/health").json()
    second = client.get("/api/health").json()
    assert isinstance(first["uptime_s"], float) and first["uptime_s"] >= 0
    assert second["uptime_s"] >= first["uptime_s"]
    assert first["audit_chain_valid"] is True
    for key in ("model_loaded", "database", "model_repo", "model_sha256_prefix"):
        assert key in first


def test_concurrent_appends_never_fork_the_chain(client):
    """Writers in separate sessions/threads serialise on the chain lock: one head, no duplicate links."""
    from app.core.database import SessionLocal

    before = client.get("/api/audit/verify").json()["count"]
    errors = []

    def worker(n):
        db = SessionLocal()
        try:
            for i in range(5):
                append_audit_entry(db, f"thread{n}", "CONCURRENT_APPEND", "Test", f"T{n}-{i}-{uuid.uuid4().hex[:6]}", None)
                db.commit()
        except Exception as exc:  # noqa: BLE001 - surfaced via the assertion below
            errors.append(repr(exc))
        finally:
            db.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    after = client.get("/api/audit/verify").json()
    assert after["valid"] is True and after["count"] == before + 30
