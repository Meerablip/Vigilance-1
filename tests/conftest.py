"""Test bootstrap: env MUST be set before any `app.*` import (settings/engine are built at import)."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper
import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "backend", ROOT):  # `app.*` lives in backend/, `ml.*` at the repo root
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

TMP_DIR = Path(tempfile.mkdtemp(prefix="vigilance_tests_"))
SAMPLE_IMAGE = ROOT / "frontend" / "public" / "videos" / "visdrone_sample.jpg"


def build_synthetic_yolo_onnx(dest: Path) -> Path:
    """Create a tiny self-contained [1,3,320,320]->[1,14,2100] ONNX fixture (zero downloads)."""
    out = np.zeros((1, 14, 2100), dtype=np.float32)
    # Anchor 0: high-confidence car inside [0,1] normalized bounds -> passes 0.25 & 0.9
    out[0, :4, 0] = [100.0, 100.0, 50.0, 50.0]
    out[0, 4 + 3, 0] = 0.95
    # Anchor 1: medium-confidence pedestrian -> passes 0.25, filtered out at 0.9
    out[0, :4, 1] = [220.0, 200.0, 40.0, 40.0]
    out[0, 4 + 0, 1] = 0.55

    scale_arr = np.zeros((1, 14, 2100), dtype=np.float32)
    scale_arr[0, 0, 0] = 15.0  # slight brightness-dependent shift on anchor 0 cx (keeps conf exact)
    scale_tensor = helper.make_tensor("scale_mask", TensorProto.FLOAT, [1, 14, 2100], scale_arr.ravel().tolist())
    const_out = helper.make_tensor("const_dets", TensorProto.FLOAT, [1, 14, 2100], out.ravel().tolist())
    graph = helper.make_graph(
        [
            helper.make_node("GlobalAveragePool", ["images"], ["gap"]),  # [1, 3, 1, 1]
            helper.make_node("ReduceMean", ["gap"], ["mean_3d"], axes=[1], keepdims=0),  # [1, 1, 1]
            helper.make_node("Mul", ["mean_3d", "scale_mask"], ["shifted"]),
            helper.make_node("Add", ["shifted", "const_dets"], ["output0"]),
        ],
        "synthetic_vigil_test",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 320, 320])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, [1, 14, 2100])],
        initializer=[scale_tensor, const_out],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.save(model, str(dest))
    return dest


SMOKE_ONNX = str(build_synthetic_yolo_onnx(TMP_DIR / "synthetic_vigil.onnx"))

os.environ["VIGILANCE_ENV"] = "dev"
os.environ["ALLOW_SQLITE_FALLBACK"] = "1"
os.environ["VIGIL_ONNX_PATH"] = SMOKE_ONNX
# Never let the dev shell point tests at a real database or a different model/integrity pin.
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DIR / 'vigilance_test.db'}"
for var in ("VIGIL_ONNX_SHA256", "JWT_SECRET_KEY", "JWT_SECRET"):
    os.environ.pop(var, None)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(TMP_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def client():
    """TestClient with lifespan (creates + seeds the isolated sqlite DB)."""
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def sample_image_bytes() -> bytes:
    return SAMPLE_IMAGE.read_bytes()


@pytest.fixture(scope="session")
def officer(client):
    """officer(role, name) -> Authorization headers for a real user row of that role (created once)."""
    import uuid
    from app.core.database import SessionLocal
    from app.core.security import create_access_token, hash_password
    from app.models.entities import User

    cache = {}

    def make(role: str = "supervisor", name: str = "Cmdr Test", email: str = None):
        key = (role, name, email)
        if key not in cache:
            db = SessionLocal()
            try:
                user = User(id=f"USR-{uuid.uuid4().hex[:8]}", email=email or f"{role}.{uuid.uuid4().hex[:6]}@test.mil",
                            officer_name=name, hashed_password=hash_password("x"), role=role)
                db.add(user)
                db.commit()
                cache[key] = ({"Authorization": f"Bearer {create_access_token({'sub': user.id, 'role': role})}"}, user.email)
            finally:
                db.close()
        return cache[key][0]

    make.email = lambda role="supervisor", name="Cmdr Test", email=None: (make(role, name, email), cache[(role, name, email)][1])[1]
    return make
