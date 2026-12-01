"""Export a trained ``.pt`` to a static, simplified ONNX and verify it with ONNX Runtime.

    python -m ml.export_onnx --weights artifacts/best.pt --out artifacts/best.onnx
    python -m ml.export_onnx --weights /tmp/vigil_smoke_model/best.pt --imgsz 320 --out /tmp/x/best.onnx

Static shapes (no dynamic axes), opset 17, ``simplify=True``. The export runs on a staged copy of the
weights, so nothing is ever written next to ``--weights`` (Ultralytics would otherwise overwrite a
neighbouring ``best.onnx``). Prints and saves the SHA256 as ``<out>.sha256``.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

import numpy as np

from ml.constants import DEFAULT_IMGSZ, SEED, VISDRONE_CLASSES
from ml.eval.common import sha256_file


def export(weights: Path, out: Path, imgsz: int, opset: int) -> Path:
    from ultralytics import YOLO

    with tempfile.TemporaryDirectory(prefix="vigil_export_") as tmp:
        staged = Path(tmp) / "model.pt"
        shutil.copy2(weights, staged)
        exported = Path(YOLO(str(staged)).export(
            format="onnx", imgsz=imgsz, opset=opset, simplify=True, dynamic=False,
            batch=1, device="cpu", verbose=False,
        ))
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(exported, out)
    return out


def verify(onnx_path: Path, imgsz: int) -> dict:
    """Load with ONNX Runtime (CPU) and run one deterministic forward pass; raise on any mismatch."""
    import onnxruntime as ort

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inp, outp = sess.get_inputs()[0], sess.get_outputs()[0]
    if list(inp.shape) != [1, 3, imgsz, imgsz]:
        raise RuntimeError(f"expected static input [1, 3, {imgsz}, {imgsz}], got {inp.shape}")
    x = np.random.default_rng(SEED).random((1, 3, imgsz, imgsz), dtype=np.float32)
    y = sess.run(None, {inp.name: x})[0]
    rows = 4 + len(VISDRONE_CLASSES)
    if y.ndim != 3 or y.shape[0] != 1 or y.shape[1] != rows:
        raise RuntimeError(f"expected output [1, {rows}, N], got {y.shape}")
    if not np.isfinite(y).all():
        raise RuntimeError("ONNX output contains NaN/inf")
    return {"input": {"name": inp.name, "shape": list(inp.shape)},
            "output": {"name": outp.name, "shape": list(y.shape)}, "ort_version": ort.__version__}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--weights", type=Path, required=True, help="trained .pt")
    p.add_argument("--out", type=Path, default=None, help="default: <weights>.onnx beside the weights")
    p.add_argument("--imgsz", type=int, default=DEFAULT_IMGSZ)
    p.add_argument("--opset", type=int, default=17)
    args = p.parse_args(argv)
    if not args.weights.is_file():
        p.error(f"weights not found: {args.weights}")
    out = args.out or args.weights.with_suffix(".onnx")

    export(args.weights, out, args.imgsz, args.opset)
    info = verify(out, args.imgsz)
    digest = sha256_file(out)
    out.with_name(out.name + ".sha256").write_text(f"{digest}  {out.name}\n")
    print(f"[export] {out} ({out.stat().st_size} bytes) opset={args.opset} imgsz={args.imgsz} simplify=True static")
    print(f"[verify] onnxruntime {info['ort_version']}: {info['input']} -> {info['output']}")
    print(f"sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
