"""Persistence filter: a breach only counts when it is seen in N of the last M frames of a feed."""
import threading
from collections import deque
from typing import Deque, Dict

N_REQUIRED, M_WINDOW = 3, 5
_lock = threading.Lock()
_history: Dict[str, Deque[bool]] = {}


def observe(feed_id: str, breach: bool) -> Dict[str, object]:
    with _lock:
        h = _history.setdefault(feed_id, deque(maxlen=M_WINDOW))
        h.append(bool(breach))
        hits = sum(h)
        return {"hits": hits, "window": len(h), "required": N_REQUIRED, "of": M_WINDOW, "persistent": hits >= N_REQUIRED}


def reset(feed_id: str = None) -> None:
    with _lock:
        if feed_id:
            _history.pop(feed_id, None)
        else:
            _history.clear()
