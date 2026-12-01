"""scripts/record_demo.py: record against the in-process app, verify offline, and catch tampering."""
import datetime
import json

import pytest

from app.services import model_loader
from app.services.audit_chain import compute_entry_hash
from app.models.entities import AuditLog
from app.core.database import SessionLocal
from scripts import record_demo


def frames(data):
    return [("visdrone_sample.jpg", data)]


@pytest.fixture()
def caller(client):
    """The recorder's HTTP seam, bound to the in-process app (identical routes, no sockets)."""
    def call(method, path, body=None):
        res = client.request(method, path, json=body)
        return res.status_code, res.json()
    return call


@pytest.fixture()
def recorded(caller, sample_image_bytes, tmp_path):
    doc = record_demo.record(caller, frames(sample_image_bytes), smoke=True, base_url="http://127.0.0.1:1", manifest_sha256=None)
    path = tmp_path / "run.json"
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc, path


def test_recording_runs_the_real_pipeline_and_verifies(recorded):
    doc, path = recorded
    (run,) = doc["runs"]
    assert run["incident"]["source"] == "demo"
    detect = run["detect"]
    assert detect["detections_recorded"] == len(detect["detections"]) == min(detect["detections_count"], record_demo.MAX_DETECTIONS_RECORDED)
    assert detect["detections_count"] > 0 and run["frame"]["sha256"] and run["incident"]["incident_id"].startswith("INC-")
    assert run["why"]["grounded"] is True and run["why"]["command"] == f"/why {run['incident']['incident_id']}"
    assert doc["audit_verify"]["valid"] is True and doc["schema"] == 1
    assert record_demo.verify_run(path) == []


def test_smoke_runs_are_never_labelled_live(recorded):
    doc, _ = recorded
    assert doc["provenance"]["kind"] == "smoke" and "synthetic fixture" in doc["provenance"]["warning"]
    assert doc["provenance"]["target"] == "local" and doc["provenance"]["model_matches_manifest"] is False


def test_live_requires_loaded_model_sha_to_equal_the_manifest_sha(caller, sample_image_bytes):
    # test_model_loader resets the loader singleton while the global detector keeps its cached session, so
    # /api/model can read "not loaded" even though detection works. Production never resets; populate it here.
    model_loader.get_model()
    doc = record_demo.record(caller, frames(sample_image_bytes), smoke=False, base_url="https://example.test", manifest_sha256="f" * 64)
    assert doc["provenance"]["kind"] == "smoke" and doc["provenance"]["target"] == "https://example.test"
    loaded_sha = doc["model"]["sha256"]
    assert loaded_sha and len(loaded_sha) == 64 and loaded_sha != "f" * 64  # model is loaded after the first detect
    live = record_demo.record(caller, frames(sample_image_bytes), smoke=False, base_url="https://example.test", manifest_sha256=loaded_sha)
    assert live["provenance"]["kind"] == "live" and "warning" not in live["provenance"]


def test_script_hashing_is_an_independent_match_for_the_service(recorded):
    doc, _ = recorded
    entries = doc["runs"][0]["audit_entries"]
    assert entries
    db = SessionLocal()
    try:
        for entry in entries:
            assert record_demo.audit_entry_hash(entry) == entry["entry_hash"]
            assert record_demo.audit_entry_hash(entry) == compute_entry_hash(db.get(AuditLog, entry["id"]))
    finally:
        db.close()


def _edited(path, mutate):
    doc = json.loads(path.read_text(encoding="utf-8"))
    mutate(doc)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return record_demo.verify_run(path)


def test_verify_detects_a_forged_audit_entry_even_if_the_digest_is_recomputed(recorded):
    _, path = recorded

    def forge(doc):
        doc["runs"][0]["audit_entries"][0]["details"] = "forged"
        doc["integrity"]["digest"] = record_demo.integrity_digest(doc)  # attacker also fixes the file digest

    errors = _edited(path, forge)
    assert any("SHA-256 does not recompute" in e for e in errors)


def test_verify_detects_edits_without_a_matching_digest(recorded):
    _, path = recorded
    assert any("integrity digest" in e for e in _edited(path, lambda d: d["runs"][0]["detect"].update(summary="edited")))


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d["runs"][0]["incident"].update(source="operational"), "source='demo'"),
    (lambda d: d["runs"][0]["why"].update(grounded=False), "grounded deterministic"),
    (lambda d: d["audit_verify"].update(valid=False), "audit chain was not valid"),
    (lambda d: d["runs"][0]["why"]["citations"][0].update(id="INC-2026-OTHER"), "do not equal the recorded incident"),
    (lambda d: d.update(runs=[]), "no runs recorded"),
])
def test_verify_flags_inconsistent_runs(recorded, mutate, needle):
    _, path = recorded

    def apply(doc):
        mutate(doc)
        doc["integrity"]["digest"] = record_demo.integrity_digest(doc)

    assert any(needle in e for e in _edited(path, apply))


def test_verify_only_cli_exit_codes(recorded, capsys):
    _, path = recorded
    assert record_demo.main(["--verify-only", "--output", str(path)]) == 0
    out = capsys.readouterr().out
    assert "VERIFIED" in out and "provenance: smoke" in out
    path.write_text("{}", encoding="utf-8")
    assert record_demo.main(["--verify-only", "--output", str(path)]) == 1
    assert record_demo.main(["--verify-only", "--output", str(path.parent / "missing.json")]) == 1


def test_non_http_base_urls_are_refused():
    with pytest.raises(record_demo.RecorderError):
        record_demo.http_caller("file:///etc/passwd")


def test_quadrant_crops_are_deterministic_and_decodable(sample_image_bytes):
    first = record_demo.make_crops("visdrone_sample.jpg", sample_image_bytes)
    assert [n for n, _ in first] == [f"visdrone_sample.crop_{t}.jpg" for t in ("tl", "tr", "bl", "br")]
    assert first == record_demo.make_crops("visdrone_sample.jpg", sample_image_bytes)
    assert all(data[:2] == b"\xff\xd8" for _, data in first)


def test_generated_at_is_utc_iso(recorded):
    doc, _ = recorded
    parsed = datetime.datetime.fromisoformat(doc["generated_at_utc"])
    assert parsed.utcoffset() == datetime.timedelta(0)
