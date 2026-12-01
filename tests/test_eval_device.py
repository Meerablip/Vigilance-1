"""ml.eval.common device selection: GPU is opt-in and CUDA-only; latency is always CPU (no model download, no GPU)."""
from pathlib import Path

import numpy as np
import pytest

from ml.eval import common as C

SAMPLE_IMAGE = Path(__file__).resolve().parents[1] / "frontend" / "public" / "videos" / "visdrone_sample.jpg"


@pytest.fixture
def tiny_onnx(tmp_path):
    """Static [1,3,28,28] -> Reshape -> [1,14,168]: the raw YOLO layout [1, 4+nc(10), N] ``decode`` expects."""
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper, numpy_helper

    shape = numpy_helper.from_array(np.array([1, 14, 168], dtype=np.int64), name="shape")
    node = helper.make_node("Reshape", ["images", "shape"], ["output0"])
    graph = helper.make_graph(
        [node], "tiny", [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 28, 28])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, [1, 14, 168])], initializer=[shape])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    path = tmp_path / "tiny.onnx"
    onnx.save(model, path)
    return path


def test_default_is_cpu(monkeypatch):
    monkeypatch.delenv(C.EVAL_DEVICE_ENV, raising=False)
    assert C.requested_device() == "cpu"
    monkeypatch.setattr(C, "_cuda_available", lambda backend: pytest.fail("cpu must not even probe CUDA"))
    assert C.resolve_device(None, "onnx") == "cpu" and C.resolve_device(None, "torch") == "cpu"


def test_env_and_argument_resolution(monkeypatch):
    monkeypatch.setenv(C.EVAL_DEVICE_ENV, "auto")
    monkeypatch.setattr(C, "_cuda_available", lambda backend: backend == "torch")
    assert C.resolve_device(None, "torch") == "cuda"
    assert C.resolve_device(None, "onnx") == "cpu"          # auto falls back per backend
    assert C.resolve_device("cpu", "torch") == "cpu"        # an explicit argument beats the env
    with pytest.raises(SystemExit, match="not available for onnx"):
        C.resolve_device("cuda", "onnx")                    # explicit cuda must not silently fall back
    with pytest.raises(SystemExit, match="invalid eval device"):
        C.requested_device("tpu")


def test_onnx_detector_stays_on_cpu_by_default(tiny_onnx, monkeypatch):
    monkeypatch.delenv(C.EVAL_DEVICE_ENV, raising=False)
    det = C.load_detector(tiny_onnx)
    assert (det.device, det.providers, det.input_hw) == ("cpu", ["CPUExecutionProvider"], (28, 28))
    out = det.forward(np.zeros((1, 3, 28, 28), dtype=np.float32))
    assert out.shape == (1, 14, 168)


def test_latency_benchmark_ignores_gpu_request(tiny_onnx, monkeypatch):
    monkeypatch.setenv(C.EVAL_DEVICE_ENV, "auto")
    monkeypatch.setattr(C, "_cuda_available", lambda backend: pytest.fail("latency must never probe/use CUDA"))
    res = C.benchmark_onnx_latency(tiny_onnx, [C.Sample(SAMPLE_IMAGE, SAMPLE_IMAGE.with_suffix(".txt"))],
                                   runs=3, warmup=1, threads=2)
    assert res["provider"] == "CPUExecutionProvider" and res["threads"] == 2 and res["runs"] == 3
