#!/usr/bin/env python3
"""Boot local single-origin Vigilance server (FastAPI + frontend/dist + temp SQLite) for Playwright E2E."""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="vigilance_e2e_"))
    db_path = tmp_dir / "e2e.db"

    os.environ.setdefault("VIGILANCE_ENV", "dev")
    os.environ.setdefault("ALLOW_SQLITE_FALLBACK", "1")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    if not os.environ.get("VIGIL_ONNX_PATH") or not Path(os.environ["VIGIL_ONNX_PATH"]).is_file():
        sys.path.insert(0, str(REPO_ROOT))
        from tests.conftest import build_synthetic_yolo_onnx

        os.environ["VIGIL_ONNX_PATH"] = str(build_synthetic_yolo_onnx(tmp_dir / "synthetic_vigil.onnx"))
    os.environ.setdefault("VIGIL_PRELOAD_MODEL", "1")
    os.environ.setdefault("FRONTEND_DIST_DIR", str(REPO_ROOT / "frontend" / "dist"))

    from app.core.database import SessionLocal, init_db
    from app.core.security import hash_password
    from app.main import app, seed_demo_data
    from app.models.entities import User

    init_db()
    seed_demo_data()
    db = SessionLocal()
    try:
        if db.query(User).count() == 0:
            db.add(
                User(
                    id=f"USR-{uuid.uuid4().hex[:8].upper()}",
                    email="e2e@vigilance.local",
                    officer_name="E2E Commander",
                    hashed_password=hash_password("e2e-test-password-123"),
                    role="administrator",
                    sector="National Command HQ",
                    mfa_secret="JBSWY3DPEHPK3PXP",
                    is_mfa_enabled=True,
                    is_active=True,
                )
            )
            db.commit()
    finally:
        db.close()

    port = int(os.environ.get("E2E_PORT", "17860"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
