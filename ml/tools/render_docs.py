"""Render docs/{MODEL_CARD,DATASHEET,ROBUSTNESS,RUNBOOK}.md strictly from the JSON reports.

    python -m ml.tools.render_docs                  # write docs/*.md from ml/reports/*.json
    python -m ml.tools.render_docs --check          # exit 1 if any committed doc differs from a fresh render
    python -m ml.tools.render_docs --smoke-dir D    # read D/reports, write/check D/docs

The templates (ml/templates/*.md.j2) contain prose only: every number comes from the reports, so a doc
can never disagree with the measured results. Rendering is deterministic (no clock, no environment).
Inputs: final, baselines, calibration, robustness, manifest, model_card, data_manifest (.json).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import sys
from pathlib import Path

import jinja2

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO_ROOT / "ml" / "templates"
DEFAULT_REPORTS = REPO_ROOT / "ml" / "reports"
DEFAULT_DOCS = REPO_ROOT / "docs"
DOCS = ("MODEL_CARD", "DATASHEET", "ROBUSTNESS", "RUNBOOK")
REPORTS = ("final", "baselines", "calibration", "robustness", "manifest", "model_card", "data_manifest")


def _num(v, nd: int) -> str:
    return "n/a" if v is None else f"{float(v):.{nd}f}"


def _filters() -> dict:
    return {
        "f3": lambda v: _num(v, 3),
        "f4": lambda v: _num(v, 4),
        "ms": lambda v: "n/a" if v is None else f"{float(v):.1f} ms",
        "pct": lambda v: "n/a" if v is None else f"{100.0 * float(v):.1f}%",
        "pct_signed": lambda v: "n/a" if v is None else f"{float(v):+.1f}%",
        "signed4": lambda v: "n/a" if v is None else f"{float(v):+.4f}",
        "ci": lambda d: "n/a" if not d else f"[{d['lo']:.4f}, {d['hi']:.4f}]",
        "count": lambda v: "n/a" if v is None else f"{int(v):,}",
        "short": lambda v: "n/a" if not v else str(v)[:12],
    }


def load_reports(reports_dir: Path) -> dict:
    missing = [n for n in REPORTS if not (reports_dir / f"{n}.json").is_file()]
    if missing:
        raise SystemExit(f"missing reports in {reports_dir}: {', '.join(m + '.json' for m in missing)}")
    return {n: json.loads((reports_dir / f"{n}.json").read_text()) for n in REPORTS}


def render_all(reports_dir: Path, templates_dir: Path = TEMPLATES_DIR) -> dict[str, str]:
    ctx = load_reports(reports_dir)
    # Cross-check: the data manifest the docs describe must be the one the model was evaluated against.
    dm_sha = hashlib.sha256((reports_dir / "data_manifest.json").read_bytes()).hexdigest()
    if dm_sha != ctx["manifest"]["data_manifest_sha256"]:
        raise SystemExit("data_manifest.json does not match manifest.data_manifest_sha256; re-run evaluate_final")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(templates_dir)), undefined=jinja2.StrictUndefined,
                             trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True, autoescape=False)
    env.filters.update(_filters())
    out = {}
    for name in DOCS:
        text = env.get_template(f"{name}.md.j2").render(**ctx, smoke=bool(ctx["manifest"].get("smoke")))
        out[name] = text.rstrip("\n") + "\n"
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reports-dir", type=Path, default=None)
    p.add_argument("--docs-dir", type=Path, default=None)
    p.add_argument("--smoke-dir", type=Path, default=None, help="read <dir>/reports, write/check <dir>/docs")
    p.add_argument("--check", action="store_true", help="do not write; exit 1 if a doc is missing or stale")
    args = p.parse_args(argv)
    if args.smoke_dir is not None:
        if args.reports_dir or args.docs_dir:
            p.error("--smoke-dir excludes --reports-dir/--docs-dir")
        reports_dir, docs_dir = args.smoke_dir / "reports", args.smoke_dir / "docs"
        if args.smoke_dir.resolve() in (REPO_ROOT, REPO_ROOT / "docs"):
            p.error("--smoke-dir must not be the repository root or docs/")
    else:
        reports_dir, docs_dir = args.reports_dir or DEFAULT_REPORTS, args.docs_dir or DEFAULT_DOCS

    rendered = render_all(reports_dir)
    if args.check:
        stale = []
        for name, text in rendered.items():
            path = docs_dir / f"{name}.md"
            current = path.read_text() if path.is_file() else None
            if current != text:
                stale.append(name)
                diff = difflib.unified_diff((current or "").splitlines(), text.splitlines(),
                                            f"{path} (committed)", f"{path} (rendered)", lineterm="", n=1)
                print("\n".join(list(diff)[:40]), file=sys.stderr)
        if stale:
            print(f"[render_docs] STALE: {', '.join(stale)} - run: python -m ml.tools.render_docs", file=sys.stderr)
            return 1
        print(f"[render_docs] check OK: {', '.join(rendered)} match {docs_dir}")
        return 0

    docs_dir.mkdir(parents=True, exist_ok=True)
    for name, text in rendered.items():
        (docs_dir / f"{name}.md").write_text(text)
    print(f"[render_docs] wrote {', '.join(f'{n}.md' for n in rendered)} -> {docs_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
