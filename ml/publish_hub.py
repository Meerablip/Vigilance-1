"""Publish the Vigil model artifacts to the Hugging Face model repo.

    python -m ml.publish_hub --dry-run         # verify files + sha256, upload nothing, no network
    python -m ml.publish_hub                   # one atomic commit, then re-download and re-hash every file

Uploads best.pt, best.onnx, manifest.json, model_card.json and docs/{MODEL_CARD,DATASHEET,ROBUSTNESS}.md
to ``HF_MODEL_REPO`` (default thebenmerlin/Vigil). Auth: ``HF_TOKEN`` or a cached ``hf auth login``.

It also uploads the tiny text reports so a git checkout can sync them straight from the Hub (no
``kaggle kernels output``): docs/RUNBOOK.md and reports/{final,baselines,calibration,robustness,
data_manifest,test_touched}.json. They are all required for a real upload; a dry run only warns about
missing ones. Every present ``.json`` must parse.

Refuses a real upload when: any file is missing, the ONNX/PT sha256 differs from manifest.json, the docs
are stale versus the reports, or the manifest comes from a smoke run. ``--smoke-dir`` is always a dry run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "thebenmerlin/Vigil"
DOC_FILES = ("MODEL_CARD.md", "DATASHEET.md", "ROBUSTNESS.md")
EXTRA_DOC_FILES = ("RUNBOOK.md",)
EXTRA_REPORTS = ("final", "baselines", "calibration", "robustness", "data_manifest", "test_touched")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def plan(weights: Path, onnx: Path, reports: Path, docs: Path) -> list[tuple[Path, str]]:
    """``[(local_path, path_in_repo)]`` in upload order."""
    return [(weights, "best.pt"), (onnx, "best.onnx"), (reports / "manifest.json", "manifest.json"),
            (reports / "model_card.json", "model_card.json"), *((docs / d, f"docs/{d}") for d in DOC_FILES)]


def extras_plan(reports: Path, docs: Path) -> list[tuple[Path, str]]:
    """Tiny text artifacts mirrored to the Hub: ``docs/RUNBOOK.md`` + ``reports/<name>.json``."""
    return [*((docs / d, f"docs/{d}") for d in EXTRA_DOC_FILES),
            *((reports / f"{n}.json", f"reports/{n}.json") for n in EXTRA_REPORTS)]


def verify_local(files: list[tuple[Path, str]]) -> tuple[dict, dict]:
    missing = [str(p) for p, _ in files if not p.is_file()]
    if missing:
        raise SystemExit("missing files:\n  " + "\n  ".join(missing))
    for p, dest in files:
        if dest.endswith(".json"):
            try:
                json.loads(p.read_text())
            except ValueError as exc:
                raise SystemExit(f"{dest} is not valid JSON ({p}): {exc}") from exc
    digests = {dest: sha256_file(p) for p, dest in files}
    manifest = json.loads(next(p for p, d in files if d == "manifest.json").read_text())
    for dest, key in (("best.onnx", "onnx_sha256"), ("best.pt", "pt_sha256")):
        if digests[dest] != manifest[key]:
            raise SystemExit(f"{dest} sha256 {digests[dest]} != manifest.{key} {manifest[key]}")
    cal = manifest.get("isotonic_calibration") or {}
    if len(cal.get("x", [])) < 2 or len(cal.get("x", [])) != len(cal.get("y", [])):
        raise SystemExit("manifest.isotonic_calibration needs x and y of equal length >= 2")
    return digests, manifest


def verify_remote(token: str | None, repo: str, revision: str, files: list[tuple[Path, str]], digests: dict) -> None:
    """Download every file at the new commit and compare sha256 with the local digest."""
    from huggingface_hub import hf_hub_download

    with tempfile.TemporaryDirectory(prefix="vigil_verify_") as tmp:
        for _, dest in files:
            got = sha256_file(Path(hf_hub_download(repo, dest, revision=revision, cache_dir=tmp, token=token)))
            status = "ok" if got == digests[dest] else "MISMATCH"
            print(f"[verify] {dest}: {status}")
            if got != digests[dest]:
                raise SystemExit(f"post-upload sha256 mismatch for {dest}: remote {got} != local {digests[dest]}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", default=os.getenv("HF_MODEL_REPO", DEFAULT_REPO))
    p.add_argument("--weights", type=Path, default=Path("artifacts/best.pt"))
    p.add_argument("--onnx", type=Path, default=Path("artifacts/best.onnx"))
    p.add_argument("--reports-dir", type=Path, default=REPO_ROOT / "ml" / "reports")
    p.add_argument("--docs-dir", type=Path, default=REPO_ROOT / "docs")
    p.add_argument("--smoke-dir", type=Path, default=None, help="read <dir>/reports and <dir>/docs; forces --dry-run")
    p.add_argument("--dry-run", action="store_true", help="verify only; contact nothing")
    p.add_argument("--message", default="Publish Vigil model artifacts")
    args = p.parse_args(argv)

    dry = args.dry_run
    if args.smoke_dir is not None:
        args.reports_dir, args.docs_dir, dry = args.smoke_dir / "reports", args.smoke_dir / "docs", True

    files = plan(args.weights, args.onnx, args.reports_dir, args.docs_dir)
    extras = extras_plan(args.reports_dir, args.docs_dir)
    missing_extras = [str(p) for p, _ in extras if not p.is_file()]
    if missing_extras and not dry:
        raise SystemExit("missing report/doc files (required for a real upload):\n  " + "\n  ".join(missing_extras))
    if missing_extras:
        print("[publish] WARNING: not in this dry run, but REQUIRED for a real upload:\n  " + "\n  ".join(missing_extras))
    files += [(p, d) for p, d in extras if p.is_file()]
    digests, manifest = verify_local(files)
    print(f"[publish] repo={args.repo} version={manifest['version']} smoke={bool(manifest.get('smoke'))}")
    for path, dest in files:
        print(f"  {dest:<28} {path.stat().st_size:>12} bytes  sha256={digests[dest]}")

    if not dry:
        if manifest.get("smoke"):
            raise SystemExit("refusing to publish: manifest.json comes from a smoke run")
        from ml.tools.render_docs import main as render_main

        if render_main(["--check", "--reports-dir", str(args.reports_dir), "--docs-dir", str(args.docs_dir)]) != 0:
            raise SystemExit("refusing to publish: docs are stale versus the reports")
    if dry:
        print("[publish] DRY RUN OK: all files present, sha256 match manifest.json; nothing uploaded")
        return 0

    from huggingface_hub import CommitOperationAdd, HfApi

    token = os.getenv("HF_TOKEN") or None
    api = HfApi(token=token)
    api.create_repo(args.repo, repo_type="model", exist_ok=True)
    info = api.create_commit(
        args.repo, repo_type="model", commit_message=args.message,
        operations=[CommitOperationAdd(path_in_repo=dest, path_or_fileobj=str(path)) for path, dest in files],
    )
    print(f"[publish] committed {info.oid} -> {info.commit_url}")
    verify_remote(token, args.repo, info.oid, files, digests)
    print("[publish] OK: every uploaded file re-downloaded and matches its local sha256")
    return 0


if __name__ == "__main__":
    sys.exit(main())
