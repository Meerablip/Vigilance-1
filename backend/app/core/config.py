import os
import secrets
from typing import List, Optional


def _env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true")


def _env_opt(name: str) -> Optional[str]:
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    return value.strip()


class Settings:
    PROJECT_NAME: str = "VIGILANCE Defense Fusion Platform"
    API_V1_STR: str = "/api"

    def __init__(self) -> None:
        self.POLICY_VERSION: str = os.getenv("POLICY_VERSION", "VIGILANCE-1.0")
        self.VIGILANCE_ENV: str = os.getenv("VIGILANCE_ENV", "dev").strip().lower()
        self.ALLOW_SQLITE_FALLBACK: bool = _env_bool("ALLOW_SQLITE_FALLBACK")

        # --- Database ---
        db_url = _env_opt("DATABASE_URL")
        if db_url is None:
            if not self.ALLOW_SQLITE_FALLBACK:
                raise ValueError(
                    "DATABASE_URL is not set. Set DATABASE_URL to a PostgreSQL URL "
                    "(VIGILANCE_ENV=%s), or set ALLOW_SQLITE_FALLBACK=1 for local/test use only."
                    % self.VIGILANCE_ENV
                )
            db_url = "sqlite:///./vigilance.db"
        self.DATABASE_URL: str = db_url

        # --- JWT ---
        jwt_secret = _env_opt("JWT_SECRET_KEY") or _env_opt("JWT_SECRET")
        if jwt_secret is None:
            if self.VIGILANCE_ENV != "dev":
                raise ValueError(
                    "JWT_SECRET_KEY (or JWT_SECRET) is not set. It is required when "
                    "VIGILANCE_ENV=%s; an ephemeral key is only generated for VIGILANCE_ENV=dev."
                    % self.VIGILANCE_ENV
                )
            jwt_secret = secrets.token_urlsafe(48)  # ephemeral dev key; tokens invalid after restart
        self.JWT_SECRET_KEY: str = jwt_secret
        self.JWT_ALGORITHM: str = "HS256"
        self.ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))

        # --- Model (Hugging Face) ---
        self.HF_MODEL_REPO: str = os.getenv("HF_MODEL_REPO", "thebenmerlin/Vigil")
        self.HF_MODEL_REVISION: str = os.getenv("HF_MODEL_REVISION", "main")
        self.VIGIL_ONNX_SHA256: Optional[str] = _env_opt("VIGIL_ONNX_SHA256")

        # --- CORS ---
        self.CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "*")
        self.CORS_ORIGINS_LIST: List[str] = [
            o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()
        ] or ["*"]

        # --- Initial admin (no password in config; provisioned out-of-band) ---
        self.INITIAL_ADMIN_EMAIL: str = os.getenv("INITIAL_ADMIN_EMAIL", "admin@example.com")
        self.INITIAL_ADMIN_NAME: str = os.getenv("INITIAL_ADMIN_NAME", "Administrator")
        self.INITIAL_ADMIN_ROLE: str = os.getenv("INITIAL_ADMIN_ROLE", "administrator")
        self.INITIAL_ADMIN_SECTOR: str = os.getenv("INITIAL_ADMIN_SECTOR", "National Command HQ")


settings = Settings()
