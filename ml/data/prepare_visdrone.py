"""Download VisDrone2019-DET and convert it to YOLO format.

    python -m ml.data.prepare_visdrone --splits train val test-dev --out-dir datasets/visdrone
    python -m ml.data.prepare_visdrone --splits val --max-images 24 --out-dir /tmp/visdrone_smoke

Outputs under ``--out-dir``:
    VisDrone2019-DET-<split>/{images,annotations,labels}/   extracted data + YOLO labels
    visdrone.yaml                                           Ultralytics dataset file
    data_manifest.json                                      counts + SHA256 digests + provenance

Pass every split you need in ONE invocation: the yaml and manifest describe the splits of
the current run. ``test-dev`` is listed in the yaml for later evaluation but never trained on.
If ``train`` is not prepared (smoke runs), the yaml reuses ``val`` for ``train`` and says so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from PIL import Image

from ml.constants import VISDRONE_CLASSES, VISDRONE_RAW_TO_YOLO

URL_TEMPLATE = "https://github.com/ultralytics/assets/releases/download/v0.0.0/VisDrone2019-DET-{split}.zip"
SPLITS = ("train", "val", "test-dev")
COMPLETE_MARKER = ".complete"
NOTICE = (
    "VisDrone is provided by the AISKYEYE team (Tianjin University) for non-commercial academic "
    "research. Models trained on it may inherit that restriction; verify the dataset terms "
    "before any commercial use."
)


def split_dirname(split: str) -> str:
    return f"VisDrone2019-DET-{split}"


# --------------------------------------------------------------------------- download / extract
def download(url: str, dest: Path, retries: int = 3) -> None:
    if dest.is_file():
        print(f"[skip] {dest.name} already downloaded")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            print(f"[download] {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "vigil-prepare-visdrone"})
            with urllib.request.urlopen(req, timeout=60) as resp, part.open("wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                done, next_report = 0, 0.1
                while chunk := resp.read(1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    if total and done / total >= next_report:
                        print(f"  {done / total:4.0%} of {total / 1e6:.0f} MB", file=sys.stderr)
                        next_report += 0.1
            if total and part.stat().st_size != total:
                raise OSError(f"truncated download: {part.stat().st_size} of {total} bytes")
            part.replace(dest)
            return
        except OSError as exc:  # URLError and timeouts are OSError subclasses
            part.unlink(missing_ok=True)
            if attempt == retries:
                raise RuntimeError(f"failed to download {url}: {exc}") from exc
            print(f"  attempt {attempt} failed ({exc}); retrying", file=sys.stderr)
            time.sleep(2 * attempt)


def extract_split(zip_path: Path, split_dir: Path, max_images: int | None) -> None:
    """Extract a split. With ``max_images`` only the first N (sorted) images + annotations."""
    if (split_dir / COMPLETE_MARKER).is_file():
        print(f"[skip] {split_dir.name} already extracted")
        return
    prefix = split_dir.name + "/"
    with zipfile.ZipFile(zip_path) as zf:
        members = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(prefix):] if info.filename.startswith(prefix) else info.filename
            parts = PurePosixPath(rel).parts
            if not parts or rel.startswith("/") or ".." in parts:
                continue  # never write outside split_dir
            members[rel] = info
        wanted = sorted(rel for rel in members if rel.startswith("images/") and rel.endswith(".jpg"))
        if max_images is not None:
            wanted = wanted[:max_images]
            keep = set(wanted) | {f"annotations/{Path(r).stem}.txt" for r in wanted}
            members = {rel: info for rel, info in members.items() if rel in keep}
        print(f"[extract] {zip_path.name}: {len(members)} files -> {split_dir}")
        for rel, info in members.items():
            target = split_dir / rel
            if target.is_file() and target.stat().st_size == info.file_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    if max_images is None:
        (split_dir / COMPLETE_MARKER).touch()


# --------------------------------------------------------------------------- conversion
def convert_annotation(text: str, width: int, height: int, stats: dict) -> list[str]:
    """VisDrone rows ``left,top,w,h,score,category,truncation,occlusion`` -> YOLO label lines."""
    lines = []
    for raw in text.splitlines():
        parts = raw.strip().strip(",").split(",")
        if len(parts) < 6:
            if raw.strip():
                stats["malformed_rows"] += 1
            continue
        try:
            left, top, w, h = (float(v) for v in parts[:4])
        except ValueError:
            stats["malformed_rows"] += 1
            continue
        cls = VISDRONE_RAW_TO_YOLO.get(parts[5].strip())
        if cls is None:  # category 0 (ignored regions), 11 (others) or anything outside 1..10
            stats["dropped_class"] += 1
            continue
        x1, y1 = min(max(left, 0.0), width), min(max(top, 0.0), height)
        x2, y2 = min(max(left + w, 0.0), width), min(max(top + h, 0.0), height)
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            stats["dropped_area"] += 1
            continue
        cx, cy = (x1 + x2) / 2 / width, (y1 + y2) / 2 / height
        bw, bh = (x2 - x1) / width, (y2 - y1) / height
        lines.append(f"{cls} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
        stats["per_class"][VISDRONE_CLASSES[cls]] += 1
    return lines


def convert_split(split_dir: Path, root: Path, max_images: int | None) -> tuple[dict, list[Path]]:
    images = sorted((split_dir / "images").glob("*.jpg"))
    if max_images is not None:
        images = images[:max_images]
    labels_dir = split_dir / "labels"
    labels_dir.mkdir(exist_ok=True)

    stats = {
        "images": len(images),
        "boxes": 0,
        "per_class": dict.fromkeys(VISDRONE_CLASSES, 0),
        "dropped_class": 0,
        "dropped_area": 0,
        "malformed_rows": 0,
        "missing_annotations": 0,
    }
    paths, ann_digest = [], hashlib.sha256()
    for img in images:
        with Image.open(img) as im:
            width, height = im.size
        ann = split_dir / "annotations" / f"{img.stem}.txt"
        if ann.is_file():
            data = ann.read_bytes()
            ann_digest.update(ann.name.encode() + b"\0" + data)
            lines = convert_annotation(data.decode("utf-8", "replace"), width, height, stats)
        else:
            stats["missing_annotations"] += 1
            lines = []
        label = labels_dir / f"{img.stem}.txt"
        label.write_text("".join(line + "\n" for line in lines))
        paths += [img, label]
        stats["boxes"] += len(lines)

    rel = sorted(p.relative_to(root).as_posix() for p in paths)
    stats["sha256_paths"] = hashlib.sha256("\n".join(rel).encode()).hexdigest()
    stats["sha256_annotations"] = ann_digest.hexdigest()
    return stats, images


# --------------------------------------------------------------------------- yaml / manifest
def write_yaml(root: Path, entries: dict[str, str]) -> Path:
    """``entries`` maps yaml key (train/val/test) -> path relative to ``root``."""
    lines = [
        "# Generated by ml/data/prepare_visdrone.py. VisDrone is non-commercial research data.",
        f"path: {json.dumps(str(root))}",
    ]
    if "train" not in entries:
        entries = {"train": entries["val"], **entries}
        lines.append("# SMOKE ONLY: train split not prepared, 'train' reuses 'val'.")
    lines += [f"{key}: {json.dumps(value)}" for key, value in entries.items()]
    lines.append("names:")
    lines += [f"  {i}: {name}" for i, name in enumerate(VISDRONE_CLASSES)]
    out = root / "visdrone.yaml"
    out.write_text("\n".join(lines) + "\n")
    return out


def prepare(out_dir: Path, splits: list[str], max_images: int | None) -> Path:
    root = out_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "dataset": "VisDrone2019-DET",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "classes": VISDRONE_CLASSES,
        "max_images": max_images,
        "source_urls": {s: URL_TEMPLATE.format(split=s) for s in splits},
        "notice": NOTICE,
        "splits": {},
    }
    entries: dict[str, str] = {}
    for split in splits:
        zip_path = root / f"{split_dirname(split)}.zip"
        split_dir = root / split_dirname(split)
        download(URL_TEMPLATE.format(split=split), zip_path)
        extract_split(zip_path, split_dir, max_images)
        stats, images = convert_split(split_dir, root, max_images)
        manifest["splits"][split] = stats
        print(f"[convert] {split}: {stats['images']} images, {stats['boxes']} boxes")

        if max_images is None:
            entry = f"{split_dir.name}/images"
        else:  # the images dir may hold more than N images; list exactly the N we converted
            entry = f"{split}.txt"
            (root / entry).write_text("".join(f"{p}\n" for p in images))
        entries["test" if split == "test-dev" else split] = entry

    if "val" not in entries:
        raise SystemExit("the 'val' split is required to write visdrone.yaml")
    yaml_path = write_yaml(root, entries)
    (root / "data_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"[done] {yaml_path}\n       {root / 'data_manifest.json'}")
    return yaml_path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out-dir", type=Path, default=Path("datasets/visdrone"))
    p.add_argument("--splits", nargs="+", choices=SPLITS, default=list(SPLITS))
    p.add_argument("--max-images", type=int, default=None, help="use only the first N sorted images per split (smoke tests)")
    args = p.parse_args(argv)
    if args.max_images is not None and args.max_images < 1:
        p.error("--max-images must be >= 1")
    prepare(args.out_dir, list(dict.fromkeys(args.splits)), args.max_images)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
