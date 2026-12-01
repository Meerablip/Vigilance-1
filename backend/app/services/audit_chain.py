"""Tamper-evident, hash-chained audit log.

Every `AuditLog` row stores `previous_hash` (the `entry_hash` of the preceding row, or GENESIS_HASH for
the first) and `entry_hash` (SHA-256 over the canonical payload below). Editing, deleting or reordering any
row breaks verification at that row (edit) or the row after it (delete).

CANONICAL PAYLOAD (the exact algorithm; a browser `SubtleCrypto` verifier must reproduce it byte for byte)
------------------------------------------------------------------------------------------------------
A JSON object with EXACTLY these 8 keys, serialised with keys sorted alphabetically, no whitespace, and
non-ASCII characters left unescaped (this is what `JSON.stringify` emits for an object whose keys were
inserted in sorted order):

    id, timestamp_iso, user_identity, action, resource_type, resource_id, details, previous_hash

    Python : json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    JS     : JSON.stringify(Object.fromEntries(Object.entries(p).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))))

  * `timestamp_iso` is the entry timestamp as naive UTC with ALWAYS six fractional digits and no zone
    suffix, e.g. "2026-12-02T10:15:30.123456" (`datetime.isoformat(timespec="microseconds")`). The API
    returns this exact string as `timestamp`, so a client hashes the string it received.
  * `resource_id` and `details` are JSON `null` when absent; every other field is a string.
  * `entry_hash` = lowercase hex SHA-256 of the UTF-8 bytes of that JSON text:
        hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(json)))
  * `previous_hash` of the first entry is GENESIS_HASH ("0" * 64).

Chronological order is `(timestamp ASC, id ASC)`. `append_audit_entry` guarantees timestamps strictly
increase along the chain (it never reuses or goes below the head timestamp), so the order is unambiguous.
"""
import datetime
import hashlib
import json
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.entities import AuditLog

GENESIS_HASH = "0" * 64
QUICK_CHECK_TAIL = 500  # newest entries covered by the cheap check used in /api/health and /health

_PG_ADVISORY_LOCK_KEY = 7_203_410_001  # arbitrary app-wide constant; serialises chain appends on PostgreSQL


def canonical_timestamp(ts: datetime.datetime) -> str:
    """Naive-UTC ISO-8601 with microseconds, e.g. 2026-12-02T10:15:30.123456."""
    if ts.tzinfo is not None:
        ts = ts.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return ts.isoformat(timespec="microseconds")


def canonical_payload(
    *,
    id: str,
    timestamp: datetime.datetime,
    user_identity: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str],
    details: Optional[str],
    previous_hash: str,
) -> str:
    """The exact JSON text that is hashed. See the module docstring for the cross-language contract."""
    return json.dumps(
        {
            "id": id,
            "timestamp_iso": canonical_timestamp(timestamp),
            "user_identity": user_identity,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": details,
            "previous_hash": previous_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _hash_payload(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_entry_hash(entry: AuditLog) -> str:
    """Recompute an entry's hash from its stored fields (including its stored `previous_hash`)."""
    return _hash_payload(
        canonical_payload(
            id=entry.id,
            timestamp=entry.timestamp,
            user_identity=entry.user_identity,
            action=entry.action,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id,
            details=entry.details,
            previous_hash=entry.previous_hash,
        )
    )


def entry_to_dict(entry: AuditLog) -> Dict[str, Any]:
    """API shape of an entry; `timestamp` is the canonical `timestamp_iso` string that gets hashed."""
    return {
        "id": entry.id,
        "timestamp": canonical_timestamp(entry.timestamp),
        "user_identity": entry.user_identity,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "details": entry.details,
        "previous_hash": entry.previous_hash,
        "entry_hash": entry.entry_hash,
    }


def _lock_chain(db: Session) -> None:
    """Serialise concurrent appends so two writers can never extend the same head (a forked chain).

    PostgreSQL: a transaction-scoped advisory lock, released by the caller's commit/rollback.
    SQLite: a no-op UPDATE takes the database write lock for the rest of the transaction.
    """
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PG_ADVISORY_LOCK_KEY})
    elif dialect == "sqlite":
        db.execute(text("UPDATE audit_log SET id = id WHERE 1 = 0"))


def _head(db: Session) -> Optional[AuditLog]:
    return db.execute(
        select(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(1)
    ).scalar_one_or_none()


def append_audit_entry(
    db: Session,
    user_identity: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str],
    details: Optional[str],
) -> AuditLog:
    """Append one entry to the chain inside the caller's transaction.

    Flushes (so the next append in the same transaction sees it) but never commits: the entry is atomic
    with the business change that caused it, and rolls back with it.
    """
    db.flush()  # SessionLocal has autoflush off; make earlier pending entries visible to the head query
    _lock_chain(db)
    head = _head(db)
    previous_hash = head.entry_hash if head is not None else GENESIS_HASH

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    if head is not None and now <= head.timestamp:  # clock skew / same-microsecond: keep strictly increasing
        now = head.timestamp + datetime.timedelta(microseconds=1)

    entry = AuditLog(
        id=f"AUD-{uuid.uuid4().hex[:12].upper()}",
        timestamp=now,
        user_identity=user_identity,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        previous_hash=previous_hash,
    )
    entry.entry_hash = compute_entry_hash(entry)
    db.add(entry)
    db.flush()
    return entry


def verify_audit_chain(db: Session, tail: Optional[int] = None) -> Dict[str, Any]:
    """Recompute every SHA-256 and `previous_hash` link in chronological order.

    Returns `{valid, count, head_hash, broken_at_id, broken_reason}`. `count` and `head_hash` describe
    the whole stored log even when a break is found. `broken_at_id` is the first row that fails: an edited
    row fails its own hash; a deleted or reordered row makes the NEXT row's `previous_hash` fail.

    `tail=N` verifies only the newest N entries (plus the link into that window) for cheap health checks;
    full verification (`tail=None`) is what GET /api/audit/verify runs.
    """
    count = db.execute(select(func.count()).select_from(AuditLog)).scalar_one()
    head_hash = db.execute(
        select(AuditLog.entry_hash).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(1)
    ).scalar_one_or_none()

    result: Dict[str, Any] = {
        "valid": True, "count": count, "head_hash": head_hash, "broken_at_id": None, "broken_reason": None,
    }
    if count == 0:
        return result

    ordered = select(AuditLog).order_by(AuditLog.timestamp.asc(), AuditLog.id.asc())
    if tail is not None and count > tail:
        window = list(db.scalars(
            select(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(tail + 1)
        ))
        window.reverse()
        expected_prev = window[0].entry_hash  # anchor: only its hash is used, to check the first link
        entries = window[1:]
    else:
        expected_prev = GENESIS_HASH
        entries = db.scalars(ordered.execution_options(yield_per=500))

    for entry in entries:
        if entry.previous_hash != expected_prev:
            result.update(
                valid=False,
                broken_at_id=entry.id,
                broken_reason=f"previous_hash mismatch: expected {expected_prev}, found {entry.previous_hash}",
            )
            break
        recomputed = compute_entry_hash(entry)
        if entry.entry_hash != recomputed:
            result.update(
                valid=False,
                broken_at_id=entry.id,
                broken_reason=f"entry_hash mismatch: stored {entry.entry_hash}, recomputed {recomputed}",
            )
            break
        expected_prev = entry.entry_hash
    return result
