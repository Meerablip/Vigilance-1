"""ml.publish_hub: the Hub release also carries docs/RUNBOOK.md + reports/*.json (no network in these tests)."""
import hashlib
import json

import pytest

from ml import publish_hub as P

EXTRA_DESTS = ["docs/RUNBOOK.md", "reports/final.json", "reports/baselines.json", "reports/calibration.json",
               "reports/robustness.json", "reports/data_manifest.json", "reports/test_touched.json"]


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def release(tmp_path):
    reports, docs = tmp_path / "reports", tmp_path / "docs"
    reports.mkdir()
    docs.mkdir()
    (tmp_path / "best.pt").write_bytes(b"pt-bytes")
    (tmp_path / "best.onnx").write_bytes(b"onnx-bytes")
    manifest = {"version": "t", "onnx_sha256": _sha(b"onnx-bytes"), "pt_sha256": _sha(b"pt-bytes"),
                "isotonic_calibration": {"x": [0.0, 1.0], "y": [0.0, 1.0]}}
    (reports / "manifest.json").write_text(json.dumps(manifest))
    (reports / "model_card.json").write_text("{}")
    for d in P.DOC_FILES:
        (docs / d).write_text("# doc\n")
    argv = ["--weights", str(tmp_path / "best.pt"), "--onnx", str(tmp_path / "best.onnx"),
            "--reports-dir", str(reports), "--docs-dir", str(docs)]
    return reports, docs, argv


def _add_extras(reports, docs):
    (docs / "RUNBOOK.md").write_text("# runbook\n")
    for n in P.EXTRA_REPORTS:
        (reports / f"{n}.json").write_text("{}")


def test_extras_plan_destinations(tmp_path):
    plan = P.extras_plan(tmp_path / "r", tmp_path / "d")
    assert [dest for _, dest in plan] == EXTRA_DESTS
    assert plan[0][0] == tmp_path / "d" / "RUNBOOK.md" and plan[1][0] == tmp_path / "r" / "final.json"


def test_dry_run_lists_every_release_file(release, capsys):
    reports, docs, argv = release
    _add_extras(reports, docs)
    assert P.main([*argv, "--dry-run"]) == 0
    out = capsys.readouterr().out
    for dest in ["best.pt", "best.onnx", "manifest.json", "model_card.json", *EXTRA_DESTS]:
        assert dest in out
    assert "WARNING" not in out and "DRY RUN OK" in out


def test_dry_run_only_warns_about_missing_extras(release, capsys):
    _, _, argv = release
    assert P.main([*argv, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "WARNING" in out and "REQUIRED for a real upload" in out and "RUNBOOK.md" in out


def test_real_upload_refuses_missing_extras_before_any_network(release):
    _, _, argv = release
    with pytest.raises(SystemExit, match="required for a real upload"):
        P.main(argv)


def test_invalid_json_report_is_rejected(release):
    reports, docs, argv = release
    _add_extras(reports, docs)
    (reports / "final.json").write_text("{not json")
    with pytest.raises(SystemExit, match="reports/final.json is not valid JSON"):
        P.main([*argv, "--dry-run"])
