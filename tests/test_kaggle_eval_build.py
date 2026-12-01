"""scripts/build_kaggle_eval.py + the generated ml/kaggle kernel: packing, dry run, and the Kaggle control flow.

The control-flow tests import the generated script (in its temp-dir DRY layout) and stub the three things that cannot
run here - pip, the Hugging Face Hub and the `python -m ml...` subprocesses - so they check ordering, flags, the
test-dev guard, weight reuse/download and output collection without any network, GPU, or large file.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
STEP_ORDER = ["prepare_visdrone", "calibrate", "run_baselines", "evaluate_final", "robustness", "render_docs",
              "render_docs --check", "publish_hub"]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def builder():
    return _load("build_kaggle_eval_under_test", ROOT / "scripts" / "build_kaggle_eval.py")


@pytest.fixture(scope="module")
def built(builder, tmp_path_factory):
    out = tmp_path_factory.mktemp("kaggle_out")
    script, meta, n_files, _ = builder.build(out_dir=out)
    return SimpleNamespace(script=script, meta=meta, n_files=n_files, dir=out)


# --------------------------------------------------------------------------- the builder
def test_payload_excludes_junk_and_is_deterministic(builder, tmp_path):
    ml = tmp_path / "ml"
    for rel in ("__init__.py", "sub/m.py", "sub/reports/keep.txt", "sub/__pycache__/m.cpython-311.pyc", "stale.pyc",
                "kaggle/k.py", "reports/r.json", ".DS_Store"):
        (ml / rel).parent.mkdir(parents=True, exist_ok=True)
        (ml / rel).write_text(rel)
    tar1, names = builder.build_tar(ml)
    assert names == ["ml/__init__.py", "ml/sub/m.py", "ml/sub/reports/keep.txt"]
    assert builder.build_tar(ml)[0] == tar1 and builder.compress(tar1) == builder.compress(tar1)


def test_real_payload_has_the_pipeline_and_no_artifacts(builder):
    _, names = builder.build_tar()
    for needed in ("ml/eval/calibrate.py", "ml/eval/run_baselines.py", "ml/eval/evaluate_final.py",
                   "ml/eval/robustness.py", "ml/tools/render_docs.py", "ml/publish_hub.py", "ml/data/prepare_visdrone.py"):
        assert needed in names
    assert not [n for n in names if n.startswith(("ml/reports/", "ml/kaggle/")) or n.endswith((".pyc", ".pt", ".onnx"))]


def test_metadata_and_freshness(builder, built, tmp_path):
    assert json.loads(built.meta.read_text()) == {
        "id": "gajananbarve/vigil-visdrone-eval", "title": "Vigil VisDrone Eval", "code_file": "kaggle_eval_publish.py",
        "language": "python", "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True}
    assert builder.is_current(built.dir)
    ml = tmp_path / "ml"
    ml.mkdir()
    (ml / "a.py").write_text("x = 1\n")
    builder.build(out_dir=tmp_path / "k", ml_dir=ml)
    assert builder.is_current(tmp_path / "k", ml)
    (ml / "a.py").write_text("x = 2\n")
    assert not builder.is_current(tmp_path / "k", ml)


def test_generated_script_dry_run(built, tmp_path):
    """The documented local gate: unpack + compile + validate every CLI flag, touching nothing outside a temp dir."""
    res = subprocess.run([sys.executable, str(built.script)], cwd=tmp_path, capture_output=True, text=True, timeout=240,
                         env={**os.environ, "VIGIL_EVAL_DRY": "1"})
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"unpacked {built.n_files} files" in res.stdout and "DRY RUN OK" in res.stdout
    assert list(tmp_path.iterdir()) == []  # nothing written next to the caller


# --------------------------------------------------------------------------- the Kaggle control flow (stubbed)
@pytest.fixture
def gen(built, monkeypatch, tmp_path):
    monkeypatch.setenv("VIGIL_EVAL_DRY", "1")  # temp-dir roots instead of /kaggle
    mod = _load("kaggle_eval_publish_under_test", built.script)
    monkeypatch.chdir(tmp_path)                # main() chdirs into WORK; restored on teardown
    monkeypatch.setenv("HF_TOKEN", "tok-from-env")
    monkeypatch.setenv("HF_MODEL_REPO", "org/repo")
    monkeypatch.delenv("VIGIL_EVAL_FORCE", raising=False)
    yield mod
    shutil.rmtree(mod.DRY_ROOT, ignore_errors=True)


def _fakes(mod, monkeypatch, tmp_path, hub_guard=False, fail_at=None):
    hf = pytest.importorskip("huggingface_hub")
    from huggingface_hub.errors import EntryNotFoundError

    class Missing(EntryNotFoundError):
        def __init__(self):
            Exception.__init__(self, "missing")

    h = SimpleNamespace(steps=[], downloads=[])

    def fake_download(repo, filename, token=None, cache_dir=None, **kw):
        h.downloads.append(filename)
        assert (repo, token) == ("org/repo", "tok-from-env")
        if filename == "reports/test_touched.json":
            if not hub_guard:
                raise Missing()
            p = tmp_path / "hub_guard.json"
            p.write_text(json.dumps({"touched_at_utc": "2026-01-01T00:00:00+00:00", "forced": False}))
            return str(p)
        if filename.endswith("results.csv"):  # optional metadata may be absent on the Hub
            raise Missing()
        p = tmp_path / "hub" / filename
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return str(p)

    def fake_run(name, module, args, env):
        h.steps.append((name, [str(a) for a in args]))
        assert env["VIGIL_EVAL_DEVICE"] == "auto" and str(mod.WORK) in env["PYTHONPATH"]
        if name == fail_at:
            raise subprocess.CalledProcessError(1, module)
        if name == "prepare_visdrone":
            mod.DATA_DIR.mkdir(parents=True, exist_ok=True)
            (mod.DATA_DIR / "visdrone.yaml").write_text("path: x\n")
        elif name == "evaluate_final":
            (mod.WORK / "ml" / "reports").mkdir(parents=True, exist_ok=True)
            (mod.WORK / "ml" / "reports" / "final.json").write_text("{}")
        elif name == "render_docs":
            (mod.WORK / "docs").mkdir(parents=True, exist_ok=True)
            (mod.WORK / "docs" / "RUNBOOK.md").write_text("# runbook\n")

    monkeypatch.setattr(hf, "hf_hub_download", fake_download)
    monkeypatch.setattr(mod, "install", lambda: None)
    monkeypatch.setattr(mod, "run", fake_run)
    return h


def _outputs(mod):
    return sorted(p.relative_to(mod.OUT_DIR).as_posix() for p in mod.OUT_DIR.rglob("*") if p.is_file())


def test_main_runs_the_full_pipeline_in_order(gen, monkeypatch, tmp_path):
    h = _fakes(gen, monkeypatch, tmp_path)
    gen.main()
    assert [n for n, _ in h.steps] == STEP_ORDER
    args = dict(h.steps)
    s_onnx = str(gen.ART_DOWNLOAD / "yolo11s" / "best.onnx")
    for step in ("calibrate", "evaluate_final", "robustness", "publish_hub"):  # one ONNX end to end
        assert args[step][args[step].index("--onnx") + 1] == s_onnx
    assert args["run_baselines"][args["run_baselines"].index("--ft-n") + 1] == str(gen.ART_DOWNLOAD / "yolo11n" / "best.pt")
    assert str(gen.COCO_WEIGHTS) in args["run_baselines"]       # outside /kaggle/working
    assert "--force" not in args["evaluate_final"]
    assert args["prepare_visdrone"][:4] == ["--splits", "train", "val", "test-dev"]
    assert {"runs/yolo11s/best.onnx", "runs/yolo11n/best.pt", "runs/yolo11s/run_meta.json"} <= set(h.downloads)
    assert (gen.ART_DOWNLOAD / "yolo11s" / "best.pt").is_file() and (gen.ART_DOWNLOAD / "yolo11n" / "best.onnx").is_file()
    assert _outputs(gen) == ["docs/RUNBOOK.md", "ml/reports/final.json"]  # text only, repo layout
    assert os.environ["HF_TOKEN"] == "tok-from-env" and Path.cwd() == gen.WORK.resolve()


def test_existing_weights_and_dataset_are_reused(gen, monkeypatch, tmp_path):
    h = _fakes(gen, monkeypatch, tmp_path)
    for name in gen.MODELS:
        for f in gen.REQUIRED_MODEL_FILES:
            (gen.ART_WORKING / name / f).parent.mkdir(parents=True, exist_ok=True)
            (gen.ART_WORKING / name / f).write_bytes(b"x")
    gen.DATA_DIR.mkdir(parents=True)
    (gen.DATA_DIR / "visdrone.yaml").write_text("path: x\n")
    gen.main()
    assert [n for n, _ in h.steps] == STEP_ORDER[1:]            # no prepare_visdrone
    assert [d for d in h.downloads if d.startswith("runs/")] == []
    assert dict(h.steps)["calibrate"][1] == str(gen.ART_WORKING / "yolo11s" / "best.onnx")


def test_second_test_dev_look_is_refused_unless_forced(gen, monkeypatch, tmp_path):
    h = _fakes(gen, monkeypatch, tmp_path, hub_guard=True)
    with pytest.raises(SystemExit, match="already evaluated at 2026-01-01"):
        gen.main()
    assert h.steps == [] and not [d for d in h.downloads if d.startswith("runs/")]  # failed before any real work

    monkeypatch.setenv("VIGIL_EVAL_FORCE", "1")
    gen.main()
    assert "--force" in dict(h.steps)["evaluate_final"]
    assert json.loads((gen.WORK / "ml" / "reports" / "test_touched.json").read_text())["touched_at_utc"].startswith("2026")


def test_failed_step_stops_the_run_but_keeps_reports(gen, monkeypatch, tmp_path):
    h = _fakes(gen, monkeypatch, tmp_path, fail_at="robustness")
    with pytest.raises(subprocess.CalledProcessError):
        gen.main()
    assert [n for n, _ in h.steps][-1] == "robustness" and "publish_hub" not in dict(h.steps)
    assert _outputs(gen) == ["ml/reports/final.json"]


def test_missing_token_aborts_before_any_work(gen, monkeypatch, tmp_path):
    h = _fakes(gen, monkeypatch, tmp_path)
    monkeypatch.delenv("HF_TOKEN")
    with pytest.raises(SystemExit, match="HF_TOKEN"):
        gen.main()
    assert h.steps == [] and h.downloads == []
