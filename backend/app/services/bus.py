"""In-process publish/subscribe event bus.

A stand-in for the designed Kafka topics: same topic names and event shape, but it lives in the API
process (no broker, no persistence across restarts). Subscribers are called synchronously on publish.
"""
import datetime
import itertools
import threading
from collections import deque
from typing import Any, Callable, Deque, Dict, List

Event = Dict[str, Any]
TOPICS = ("sensor.vision", "sensor.radar", "sensor.acoustic", "sensor.ground", "fusion.decision")


class EventBus:
    def __init__(self, history: int = 500):
        self._lock = threading.Lock()
        self._subs: Dict[str, List[Callable[[Event], None]]] = {}
        self._history: Deque[Event] = deque(maxlen=history)
        self._seq = itertools.count(1)

    def subscribe(self, prefix: str, fn: Callable[[Event], None]) -> None:
        with self._lock:
            self._subs.setdefault(prefix, []).append(fn)

    def publish(self, topic: str, payload: Dict[str, Any]) -> Event:
        if topic not in TOPICS:
            raise ValueError(f"unknown topic {topic!r}")
        event = {
            "offset": next(self._seq),
            "topic": topic,
            "ts": datetime.datetime.utcnow().isoformat() + "Z",
            **payload,
        }
        with self._lock:
            self._history.append(event)
            subs = [fn for prefix, fns in self._subs.items() if topic.startswith(prefix) for fn in fns]
        for fn in subs:
            fn(event)
        return event

    def since(self, offset: int = 0, limit: int = 100) -> List[Event]:
        with self._lock:
            return [e for e in self._history if e["offset"] > offset][-limit:]

    def clear(self) -> None:
        with self._lock:
            self._history.clear()


bus = EventBus()
