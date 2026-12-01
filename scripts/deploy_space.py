#!/usr/bin/env python3
"""Stage and optionally push the Vigilance single-origin Docker app to Hugging Face Spaces.

Ensures zero binary model weights (.pt/.onnx) and zero secrets are included in Space git.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_SUFFIXES = {".pt", ".onnx", ".engine", ".bin", ".safetensors", ".db", ".sqlite3"}
FORBIDDEN_NAMES = {".env", ".env.local", ".env.production", "vigilance.db"}
SECRET_PATTERNS = [
    re.compile(r"neondb_owner:npg_"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
]

FRONTEND_EXCLUDE = {
    "node_modules",
    "dist",
    "e2e",
    "playwright-report",
    "test-results",
    ".vite",
}
BACKEND_EXCLUDE = {"__pycache__", ".pytest_cache", ".mypy_cache"}
# Read-only grounding for the Operator Console `/model` command: real report JSON + the rendered model card.
GROUNDING_REQUIRED = ("ml/reports/manifest.json", "ml/reports/final.json", "docs/MODEL_CARD.md")


def copy_filtered(src: Path, dst: Path, exclude_names: set[str]) -> None:
    def _ignore(directory: str, entries: list[str]) -> set[str]:
        ignored: set[str] = set()
        for entry in entries:
            p = Path(directory) / entry
            if entry in exclude_names or entry in FORBIDDEN_NAMES or entry == ".DS_Store":
                ignored.add(entry)
            elif p.suffix.lower() in FORBIDDEN_SUFFIXES or entry.endswith(".pyc"):
                ignored.add(entry)
        return ignored

    shutil.copytree(src, dst, ignore=_ignore)


def audit_bundle(stage_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(stage_dir.rglob("*")):
        if path.is_dir():
            continue
        if path.name in FORBIDDEN_NAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES:
            raise RuntimeError(f"Forbidden artifact in Space bundle: {path.relative_to(stage_dir)}")
        if path.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".json", ".md", ".txt", ".yml", ".yaml"} or path.name == "Dockerfile":
            text = path.read_text(errors="ignore")
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    raise RuntimeError(f"Potential secret pattern {pat.pattern!r} in {path.relative_to(stage_dir)}")
        files.append(path)
    return files


def stage_grounding(stage_dir: Path) -> None:
    """Copy ml/reports/*.json and docs/MODEL_CARD.md so copilot_engine cites real metrics inside the Space."""
    for required in GROUNDING_REQUIRED:
        if not (REPO_ROOT / required).is_file():
            raise FileNotFoundError(f"Missing Operator Console grounding file: {required}")
    reports_dst = stage_dir / "ml" / "reports"
    reports_dst.mkdir(parents=True)
    for report in sorted((REPO_ROOT / "ml" / "reports").glob("*.json")):
        shutil.copy2(report, reports_dst / report.name)
    (stage_dir / "docs").mkdir()
    shutil.copy2(REPO_ROOT / "docs" / "MODEL_CARD.md", stage_dir / "docs" / "MODEL_CARD.md")


def stage_space(stage_dir: Path) -> list[Path]:
    for required in ("Dockerfile", ".dockerignore", "SPACE_README.md", "backend", "frontend"):
        if not (REPO_ROOT / required).exists():
            raise FileNotFoundError(f"Missing required path: {required}")

    shutil.copy2(REPO_ROOT / "Dockerfile", stage_dir / "Dockerfile")
    shutil.copy2(REPO_ROOT / ".dockerignore", stage_dir / ".dockerignore")
    shutil.copy2(REPO_ROOT / "SPACE_README.md", stage_dir / "README.md")
    copy_filtered(REPO_ROOT / "backend", stage_dir / "backend", BACKEND_EXCLUDE)
    copy_filtered(REPO_ROOT / "frontend", stage_dir / "frontend", FRONTEND_EXCLUDE)
    stage_grounding(stage_dir)
    return audit_bundle(stage_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage or deploy Vigilance Docker Space.")
    parser.add_argument("--space-repo", default=os.getenv("HF_SPACE_REPO", "thebenmerlin/Vigilance"))
    parser.add_argument("--dry-run", action="store_true", help="Stage and audit bundle without pushing (default)")
    parser.add_argument("--push", action="store_true", help="Upload staged Space to Hugging Face")
    parser.add_argument("--private", action="store_true", help="Create Space as private if creating for the first time")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="vigilance_space_") as tmp:
        stage_dir = Path(tmp) / "space"
        stage_dir.mkdir()
        files = stage_space(stage_dir)
        total_kb = sum(f.stat().st_size for f in files) / 1024.0
        grounding = sum(1 for f in files if f.relative_to(stage_dir).parts[:2] == ("ml", "reports")) + 1
        print(f"STAGED PASS | files={len(files)} | size={total_kb:.1f} KiB | grounding={grounding} "
              f"(ml/reports/*.json + docs/MODEL_CARD.md) | target={args.space_repo}")

        if not args.push:
            print("DRY RUN: pass --push to upload to Hugging Face Spaces.")
            return 0

        from huggingface_hub import HfApi

        api = HfApi()
        api.create_repo(
            repo_id=args.space_repo,
            repo_type="space",
            space_sdk="docker",
            private=args.private,
            exist_ok=True,
        )
        info = api.upload_folder(
            folder_path=str(stage_dir),
            repo_id=args.space_repo,
            repo_type="space",
            commit_message="Deploy Vigilance single-origin FastAPI + ONNX Space",
            delete_patterns=["*"],
        )
        print(f"DEPLOYED | repo={args.space_repo} | commit={getattr(info, 'oid', info)}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
