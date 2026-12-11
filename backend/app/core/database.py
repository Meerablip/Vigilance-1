import importlib.util
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from app.core.config import settings

SQLITE_FALLBACK_URL = "sqlite:///./vigilance.db"


def normalize_database_url(url: str) -> str:
    """Make Neon/Heroku-style URLs work with psycopg2-binary.

    postgres://...            -> postgresql+psycopg2://...
    postgresql://...          -> postgresql+psycopg2://...
    postgresql+psycopg://...  -> postgresql+psycopg2://... (only if psycopg3 is not installed)
    """
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    elif url.startswith("postgresql+psycopg://") and importlib.util.find_spec("psycopg") is None:
        url = "postgresql+psycopg2://" + url[len("postgresql+psycopg://"):]
    return url


def _make_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


def _build_engine():
    url = normalize_database_url(settings.DATABASE_URL)
    engine = _make_engine(url)
    if url.startswith("sqlite"):
        print("[DATABASE] Using SQLite (local/test).")
        return engine
    try:
        with engine.connect():
            pass
        print("[DATABASE] Connected to PostgreSQL.")
        return engine
    except Exception as e:
        if not settings.ALLOW_SQLITE_FALLBACK:
            raise  # never silently swallow DB errors outside explicit local/test fallback
        print(f"[DATABASE] PostgreSQL connection failed ({type(e).__name__}). "
              "ALLOW_SQLITE_FALLBACK is set; using local SQLite.")
        return _make_engine(SQLITE_FALLBACK_URL)


engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_incident_source(bind) -> bool:
    """Idempotently add `incidents.source` to a pre-existing database. Returns True if it altered the schema.

    Existing rows keep their data and become 'operational'. PostgreSQL supports ADD COLUMN IF NOT EXISTS;
    SQLite does not, so it is guarded with PRAGMA table_info. A fresh database already has the column
    (create_all builds it), in which case this is a no-op.
    """
    if bind.dialect.name == "sqlite":
        with bind.begin() as conn:
            columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(incidents)").fetchall()}
            if not columns or "source" in columns:  # no table yet, or already migrated
                return False
            conn.exec_driver_sql("ALTER TABLE incidents ADD COLUMN source VARCHAR NOT NULL DEFAULT 'operational'")
            return True
    with bind.begin() as conn:
        had_column = conn.exec_driver_sql(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name = 'incidents' AND column_name = 'source' AND table_schema = current_schema()"
        ).first() is not None
        conn.exec_driver_sql(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS source VARCHAR NOT NULL DEFAULT 'operational'"
        )
        return not had_column


# (table, column, sqlite DDL type, postgres DDL type) added after the first release.
LATE_COLUMNS = [
    ("incidents", "sensor_disagreement", "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT false"),
    ("sensors", "lat", "FLOAT", "DOUBLE PRECISION"),
    ("sensors", "lng", "FLOAT", "DOUBLE PRECISION"),
    ("sensors", "modality", "VARCHAR", "VARCHAR"),
]


def migrate_late_columns(bind) -> int:
    """Idempotently add LATE_COLUMNS to an existing database. Returns how many were added."""
    added = 0
    with bind.begin() as conn:
        for table, column, sqlite_type, pg_type in LATE_COLUMNS:
            if bind.dialect.name == "sqlite":
                cols = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}
                if cols and column not in cols:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")
                    added += 1
            else:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {pg_type}")
    return added


def init_db():
    import app.models.entities  # Register all models
    Base.metadata.create_all(bind=engine)
    if migrate_incident_source(engine):
        print("[DATABASE] Migrated incidents.source (existing rows -> 'operational').")
    migrate_late_columns(engine)
    print("[DATABASE] All tables verified/created.")
