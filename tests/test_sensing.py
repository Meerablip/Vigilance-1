"""Sensor agents, bus, fusion/arbitrator, role enforcement and analytics (no audio model download here)."""
from app.services import fusion


def test_shapley_values_sum_to_the_fused_score_and_arbitrator_flags_conflict():
    r = {"vision": {"present": True, "threat_score": 0.8, "confidence": 0.8, "label": "person"},
         "radar": {"present": False, "threat_score": 0.0, "confidence": 0.9, "label": "no mover"}}
    phi = fusion.shapley(r)
    assert abs(sum(phi.values()) - fusion.fused_score(r)) < 1e-9
    assert fusion.arbitrate(r)["disagreement"] is True


def test_radar_ground_and_fusion_commit_store_the_disagreement_flag(client):
    client.delete("/api/fusion/LOC-NORTH-01")
    radar = client.post("/api/agents/radar", json={"scenario": "clear"}).json()
    assert radar["present"] is False and radar["event"]["topic"] == "sensor.radar"
    ground = client.post("/api/agents/ground", json={"dataset": "other-9", "start": 600, "length": 400}).json()
    assert ground["alarm_in_window"] is True and ground["peak"]["top_features"]
    state = client.get("/api/fusion/LOC-NORTH-01").json()
    assert {r["modality"] for r in state["readings"]} == {"radar", "ground"}
    assert state["arbitration"]["disagreement"] is True
    committed = client.post("/api/fusion/LOC-NORTH-01/commit", json={"source": "demo"}).json()
    assert committed["sensor_disagreement"] is True and committed["workflow_status"] == "fallback_held"
    assert any(e["topic"] == "fusion.decision" for e in client.get("/api/bus/events").json())


def test_decisions_need_a_signed_in_officer_with_enough_rank_and_l5_needs_a_second_officer(client, officer):
    res = client.post("/api/incidents/evaluate", json={
        "threat_level": "L5", "confidence": 95.0, "location_id": "LOC-NORTH-01", "summary": "l5",
        "description": "d", "sensors_contributing": ["CAM-NORTH-04"]})
    inc = res.json()["incident"]["id"]
    auth_id = next(q["auth_id"] for q in client.get("/api/authorizations/queue").json() if q["incident_id"] == inc)
    body = {"decision": "approved", "reason": "confirmed on two sensors"}
    url = f"/api/authorizations/{auth_id}/decide"
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, json=body, headers=officer("operator", "Op")).status_code == 403
    admin = officer("administrator", "Admin One")
    assert client.post(url, json=body, headers=admin).status_code == 403  # no second officer
    second_email = officer.email("commander", "Cdr Two")
    ok = client.post(url, json={**body, "second_reviewer_identity": second_email}, headers=admin)
    assert ok.status_code == 200 and ok.json()["dual_authorized"] is True


def test_dismissal_is_auto_labelled_and_clusters_and_retraining_respond(client, officer):
    res = client.post("/api/incidents/evaluate", json={
        "threat_level": "L3", "confidence": 90.0, "location_id": "LOC-NORTH-01", "summary": "bird",
        "description": "d", "sensors_contributing": ["CAM-NORTH-04"]})
    inc = res.json()["incident"]["id"]
    auth_id = next(q["auth_id"] for q in client.get("/api/authorizations/queue").json() if q["incident_id"] == inc)
    assert client.post(f"/api/authorizations/{auth_id}/decide", json={"decision": "dismissed", "reason": "a bird on the fence"},
                       headers=officer("supervisor")).status_code == 200
    labels = client.get("/api/analytics/labels").json()
    assert any(l["incident_id"] == inc and l["pattern"] == "wildlife" for l in labels)
    assert inc in client.get("/api/analytics/labels/export").text
    assert isinstance(client.get("/api/analytics/clusters").json(), list)
    assert [s["id"] for s in client.get("/api/analytics/retraining").json()["steps"]][:2] == ["label", "export"]
    sensors = {s["id"]: s for s in client.get("/api/sensors").json()}
    assert sensors["GND-NORTH-05"]["modality"] == "ground" and sensors["CAM-NORTH-04"]["lat"] is not None
