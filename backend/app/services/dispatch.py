"""Dispatch delivery with a real acknowledgement.

The payload is POSTed to the receiver at DISPATCH_RECEIVER_URL (the Space points it at its own
/api/connected-systems/receiver, a loopback receiver). With no URL set (tests, local scripts) the same
receiver function is called in-process. Either way the ack and the round trip are measured, not invented,
and nothing reaches an external military system.
"""
import datetime
import json
import os
import time
import uuid
from typing import Any, Dict

import requests

from app.models.entities import ConnectedMessage

RECEIVED: Dict[str, Dict[str, Any]] = {}


def receive(system_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """What the receiving system does: validate, store, acknowledge."""
    if not payload.get("incident_id"):
        raise ValueError("payload.incident_id is required")
    ack = {"ack_id": f"ACK-{uuid.uuid4().hex[:8].upper()}", "system_id": system_id,
           "received_at": datetime.datetime.utcnow().isoformat(), "incident_id": payload["incident_id"]}
    RECEIVED[ack["ack_id"]] = {**ack, "payload": payload}
    return ack


def deliver(db, incident_id: str, destination: str, payload: Dict[str, Any]) -> ConnectedMessage:
    url = os.getenv("DISPATCH_RECEIVER_URL", "").strip()
    created = datetime.datetime.utcnow()
    t0 = time.perf_counter()
    transport = "http" if url else "in-process"
    try:
        if url:
            r = requests.post(f"{url.rstrip('/')}/{requests.utils.quote(destination, safe='')}", json=payload, timeout=4)
            r.raise_for_status()
            ack = r.json()
        else:
            ack = receive(destination, payload)
        status, error = "acknowledged", None
    except Exception as exc:  # delivery failure is recorded, never hidden
        ack, status, error = None, "failed", f"{type(exc).__name__}: {exc}"
    rtt_ms = (time.perf_counter() - t0) * 1000.0
    body = {**payload, "transport": transport, "ack": ack, "error": error, "rtt_ms": round(rtt_ms, 2)}
    msg = ConnectedMessage(
        id=f"MSG-{uuid.uuid4().hex[:8].upper()}",
        incident_id=incident_id,
        destination_system=destination,
        payload=json.dumps(body),
        status=status,
        ack_received_at=created + datetime.timedelta(milliseconds=rtt_ms) if ack else None,
        created_at=created,
    )
    db.add(msg)
    return msg
