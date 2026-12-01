"""Incident.source tagging: default operational, demo hidden by default, purge, and the legacy-DB migration."""
import datetime
import uuid

import pytest
from sqlalchemy import create_engine, text

from app.core.database import SessionLocal, migrate_incident_source
from app.models.entities import AuthorizationRecord, ConnectedMessage, Incident
from app.services.threat_engine import ThreatPolicyEngine

EVAL = {"threat_level": "L3", "confidence": 90.0, "location_id": "LOC-NORTH-01", "summary": "src test",
        "description": "d", "sensors_contributing": ["CAM-NORTH-04"]}
TRIGGER = {"feed_id": "UAV-FALCON-02", "threat_level": "L3", "confidence": 90.0, "detections_count": 2}


def _incident_ids(client, **params):
    res = client.get("/api/incidents/", params=params)
    assert res.status_code == 200
    return {i["id"]: i for i in res.json()}


# --------------------------------------------------------------------------- tagging

def test_trigger_incident_defaults_to_operational_and_accepts_demo(client):
    default = client.post("/api/cv/trigger-incident", json=TRIGGER).json()
    demo = client.post("/api/cv/trigger-incident", json={**TRIGGER, "source": "demo"}).json()
    assert default["source"] == "operational" and demo["source"] == "demo"
    assert client.get(f"/api/incidents/{demo['incident_id']}").json()["source"] == "demo"
    assert client.get(f"/api/incidents/{default['incident_id']}").json()["source"] == "operational"


def test_evaluate_defaults_to_operational_and_accepts_demo(client):
    default = client.post("/api/incidents/evaluate", json=EVAL).json()["incident"]
    demo = client.post("/api/incidents/evaluate", json={**EVAL, "source": "demo"}).json()["incident"]
    assert (default["source"], demo["source"]) == ("operational", "demo")


@pytest.mark.parametrize("path,body", [("/api/incidents/evaluate", EVAL), ("/api/cv/trigger-incident", TRIGGER)])
@pytest.mark.parametrize("bad", ["test", "Demo", "", None, 1])
def test_unknown_source_values_are_rejected(client, path, body, bad):
    assert client.post(path, json={**body, "source": bad}).status_code == 422


def test_engine_rejects_unknown_source_before_touching_the_database():
    with pytest.raises(ValueError, match="source must be one of"):
        ThreatPolicyEngine.evaluate_and_route(None, "L1", 99.0, "LOC-NORTH-01", "s", "d", [], source="bogus")


def test_audit_entry_records_the_source(client):
    demo = client.post("/api/cv/trigger-incident", json={**TRIGGER, "source": "demo"}).json()["incident_id"]
    (entry,) = client.get("/api/audit", params={"resource_id": demo}).json()["items"]
    assert entry["details"].endswith("Source: demo.")


# --------------------------------------------------------------------------- listing

def test_list_hides_demo_unless_include_demo(client):
    demo = client.post("/api/incidents/evaluate", json={**EVAL, "source": "demo"}).json()["incident"]["id"]
    op = client.post("/api/incidents/evaluate", json=EVAL).json()["incident"]["id"]
    default = _incident_ids(client)
    assert op in default and demo not in default
    assert all(i["source"] == "operational" for i in default.values())
    assert demo not in _incident_ids(client, include_demo="false")
    both = _incident_ids(client, include_demo="true")
    assert both[demo]["source"] == "demo" and both[op]["source"] == "operational"
    # other filters still compose with the demo filter
    assert demo in _incident_ids(client, include_demo="true", threat_level="L3")
    assert demo not in _incident_ids(client, include_demo="true", threat_level="L1")


def test_seeded_incidents_are_operational(client):
    seeded = _incident_ids(client)["INC-2026-9041"]
    assert seeded["source"] == "operational"


# --------------------------------------------------------------------------- purge

def _insert_demo(age_hours, with_children=True):
    db = SessionLocal()
    iid = f"INC-DEMO-{uuid.uuid4().hex[:8].upper()}"
    ts = datetime.datetime.utcnow() - datetime.timedelta(hours=age_hours)
    try:
        db.add(Incident(id=iid, timestamp=ts, threat_level="L3", confidence=90.0, summary="old demo", source="demo"))
        if with_children:
            db.add(AuthorizationRecord(id=f"AUTH-{uuid.uuid4().hex[:8]}", incident_id=iid, required_role="supervisor",
                                       decision="pending", reason="r"))
            db.add(ConnectedMessage(id=f"MSG-{uuid.uuid4().hex[:8]}", incident_id=iid, destination_system="d", payload="{}"))
        db.commit()
    finally:
        db.close()
    return iid


def _children(iid):
    db = SessionLocal()
    try:
        return (db.query(AuthorizationRecord).filter_by(incident_id=iid).count(),
                db.query(ConnectedMessage).filter_by(incident_id=iid).count(),
                db.query(Incident).filter_by(id=iid).count())
    finally:
        db.close()


def test_delete_demo_removes_only_demo_rows_and_records_it_in_the_chain(client):
    client.delete("/api/incidents/demo")  # start from a clean slate
    d1 = client.post("/api/incidents/evaluate", json={**EVAL, "source": "demo"}).json()["incident"]["id"]  # L3 -> has an authorization
    d2 = client.post("/api/cv/trigger-incident", json={**TRIGGER, "source": "demo"}).json()["incident_id"]
    op = client.post("/api/incidents/evaluate", json=EVAL).json()["incident"]["id"]
    assert _children(d1)[0] == 1

    res = client.delete("/api/incidents/demo")
    assert res.status_code == 200 and res.json() == {"deleted": 2, "older_than_hours": None}
    assert _children(d1) == (0, 0, 0) and _children(d2) == (0, 0, 0)
    assert op in _incident_ids(client)                      # operational untouched
    assert d1 not in _incident_ids(client, include_demo="true")

    (purge,) = client.get("/api/audit", params={"action": "DEMO_INCIDENTS_PURGED", "limit": 1}).json()["items"]
    assert "Deleted 2 demo incident(s)" in purge["details"] and d1 in purge["details"]
    # the audit rows for the purged incidents remain (append-only) and the chain is still valid
    assert client.get("/api/audit", params={"resource_id": d1}).json()["total"] == 1
    assert client.get("/api/audit/verify").json()["valid"] is True


def test_delete_demo_with_nothing_to_delete_writes_no_audit_entry(client):
    client.delete("/api/incidents/demo")
    before = client.get("/api/audit", params={"action": "DEMO_INCIDENTS_PURGED"}).json()["total"]
    assert client.delete("/api/incidents/demo").json()["deleted"] == 0
    assert client.get("/api/audit", params={"action": "DEMO_INCIDENTS_PURGED"}).json()["total"] == before


def test_delete_demo_older_than_is_a_ttl_cleanup(client):
    client.delete("/api/incidents/demo")
    old, fresh = _insert_demo(age_hours=48), _insert_demo(age_hours=1)
    res = client.delete("/api/incidents/demo", params={"older_than_hours": 24})
    assert res.json() == {"deleted": 1, "older_than_hours": 24.0}
    assert _children(old) == (0, 0, 0) and _children(fresh) == (1, 1, 1)
    assert client.delete("/api/incidents/demo").json()["deleted"] == 1  # the rest, no age limit


@pytest.mark.parametrize("hours", ["0", "-1", "abc", "99999"])
def test_delete_demo_validates_the_age_parameter(client, hours):
    assert client.delete("/api/incidents/demo", params={"older_than_hours": hours}).status_code == 422


# --------------------------------------------------------------------------- migration

def _legacy_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with eng.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE incidents (id VARCHAR PRIMARY KEY, timestamp DATETIME, threat_level VARCHAR NOT NULL, "
            "confidence FLOAT NOT NULL, summary VARCHAR NOT NULL)")
        conn.exec_driver_sql("INSERT INTO incidents (id, threat_level, confidence, summary) VALUES ('INC-OLD-1', 'L4', 91.4, 'legacy row')")
    return eng


def test_migration_adds_source_to_a_legacy_sqlite_db_without_losing_rows(tmp_path):
    eng = _legacy_engine(tmp_path)
    try:
        assert migrate_incident_source(eng) is True
        with eng.connect() as conn:
            row = conn.execute(text("SELECT id, threat_level, confidence, summary, source FROM incidents")).one()
            assert tuple(row) == ("INC-OLD-1", "L4", 91.4, "legacy row", "operational")
            columns = {r[1]: r for r in conn.exec_driver_sql("PRAGMA table_info(incidents)")}
            assert columns["source"][3] == 1 and columns["source"][4] == "'operational'"  # NOT NULL DEFAULT 'operational'
        with eng.begin() as conn:  # inserts that omit the column still work
            conn.exec_driver_sql("INSERT INTO incidents (id, threat_level, confidence, summary) VALUES ('INC-NEW', 'L1', 99, 'n')")
            assert conn.execute(text("SELECT source FROM incidents WHERE id = 'INC-NEW'")).scalar_one() == "operational"
        assert migrate_incident_source(eng) is False  # idempotent
    finally:
        eng.dispose()


def test_migration_is_a_noop_on_fresh_or_missing_schemas(tmp_path):
    from app.core.database import Base
    import app.models.entities  # noqa: F401 - registers the tables on Base

    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    try:
        assert migrate_incident_source(empty) is False  # no incidents table at all
        Base.metadata.create_all(fresh)
        assert migrate_incident_source(fresh) is False  # create_all already built the column
        with fresh.connect() as conn:
            assert "source" in {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(incidents)")}
    finally:
        empty.dispose()
        fresh.dispose()
