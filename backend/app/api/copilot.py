import math
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import copilot_engine

router = APIRouter(prefix="/copilot", tags=["Operator Console (deterministic, read-only)"])

RATE_LIMIT_PER_MIN = 60
RATE_WINDOW_S = 60.0
_MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowLimiter:
    """In-memory per-key sliding-window limiter (single process; state resets on restart)."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window_s = window_s
        self._clock = clock
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, key: str) -> Optional[int]:
        """Record a hit. Returns None if allowed, else the seconds until the oldest hit leaves the window."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window_s:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(1, math.ceil(self.window_s - (now - hits[0])))
            hits.append(now)
            if len(self._hits) > _MAX_TRACKED_CLIENTS:  # bound memory under key churn
                for stale in [k for k, h in self._hits.items() if not h or now - h[-1] >= self.window_s]:
                    del self._hits[stale]
                while len(self._hits) > _MAX_TRACKED_CLIENTS:
                    del self._hits[next(iter(self._hits))]
            return None


_limiter = SlidingWindowLimiter(RATE_LIMIT_PER_MIN, RATE_WINDOW_S)


def _client_key(request: Request) -> str:
    # Behind the Vercel/HF proxies every socket peer is the proxy, so use the first X-Forwarded-For hop.
    # This header is client-settable: the limit is abuse protection for a read-only endpoint, not security.
    # The right-most hop is the one our own proxy appended; earlier hops are client-controlled.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    if forwarded:
        return forwarded[:64]
    return request.client.host if request.client else "unknown"


def enforce_rate_limit(request: Request) -> None:
    retry_after = _limiter.check(_client_key(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded ({RATE_LIMIT_PER_MIN} requests/minute). Retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )


class CopilotQuery(BaseModel):
    query: str = Field(..., max_length=500, description="A slash command (/why, /incidents, /audit, /model, /health) or a short question")

    @field_validator("query")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("query must not be blank")
        return v


class Citation(BaseModel):
    type: Literal["incident", "audit", "model_card"]
    id: str
    label: str


class CopilotResponse(BaseModel):
    query: str
    mode: Literal["deterministic"]
    grounded: bool
    command: Optional[str]
    summary: str
    blocks: List[Dict[str, Any]]
    citations: List[Citation]
    supported_commands: List[str]


@router.post(
    "/query",
    response_model=CopilotResponse,
    responses={404: {"model": CopilotResponse, "description": "/why for an incident id that does not exist"}},
)
def copilot_query(
    req: CopilotQuery,
    request: Request,
    _: None = Depends(enforce_rate_limit),
    db: Session = Depends(get_db),
):
    """
    Read-only, deterministic Operator Console. No LLM, no external calls, no database writes: answers are
    built only from incidents, authorizations, the hash-chained audit log, the live model state and the
    committed model reports. Unanswerable questions return `grounded: false`; unknown ids are never invented.
    """
    state = request.app.state
    started = getattr(state, "start_monotonic", None)
    result = copilot_engine.answer(
        db,
        req.query,
        reports_dir=getattr(state, "reports_dir", None),
        model_card_path=getattr(state, "model_card_path", None),
        uptime_s=(time.monotonic() - started) if started is not None else None,
    )
    if result.not_found:
        return JSONResponse(status_code=404, content=result.body)
    return result.body
