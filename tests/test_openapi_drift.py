"""Contract guard: the generated OpenAPI schema must equal the committed snapshot.

An intentional API change must be accepted explicitly:
    UPDATE_OPENAPI_SNAPSHOT=1 .venv/bin/pytest tests/test_openapi_drift.py
"""
import json
import os
from pathlib import Path

from app.main import app

SNAPSHOT = Path(__file__).resolve().parents[1] / "backend" / "openapi.snapshot.json"


def _canonical(schema: dict) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_openapi_matches_snapshot():
    current = json.loads(_canonical(app.openapi()))  # JSON round-trip: same types the snapshot has
    if os.getenv("UPDATE_OPENAPI_SNAPSHOT") == "1":
        SNAPSHOT.write_text(_canonical(current), encoding="utf-8")
    assert SNAPSHOT.is_file(), f"{SNAPSHOT} missing; generate it with UPDATE_OPENAPI_SNAPSHOT=1"
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert current == expected, (
        "OpenAPI schema drifted from backend/openapi.snapshot.json. If the change is intentional, "
        "regenerate with UPDATE_OPENAPI_SNAPSHOT=1."
    )


def test_snapshot_covers_the_p4_endpoints():
    paths = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["paths"]
    for path in ("/api/health", "/api/model", "/api/cv/status", "/api/cv/feeds", "/api/cv/detect",
                 "/api/cv/trigger-incident"):
        assert path in paths, path
    assert set(paths["/api/cv/detect"]["post"]["requestBody"]["content"]) == {"multipart/form-data", "application/json"}


def test_snapshot_covers_the_f1_endpoints():
    paths = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["paths"]
    assert set(paths["/api/audit"]) == {"get"} and set(paths["/api/audit/verify"]) == {"get"}
    assert set(paths["/api/copilot/query"]) == {"post"}
    assert {"404", "422"} <= set(paths["/api/copilot/query"]["post"]["responses"])
    assert "delete" in paths["/api/incidents/demo"]
    schemas = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["components"]["schemas"]
    for name in ("TriggerIncidentRequest", "EvaluateThreatRequest"):
        assert schemas[name]["properties"]["source"]["enum"] == ["operational", "demo"]
        assert schemas[name]["properties"]["source"]["default"] == "operational"
