"""Exercise 5 (SAMPLE data): outgoing webhook events. Edit this file, then run `make first-week N=5`.

An event has a name, a fixed list of required fields and a signature the receiver can verify. Unknown events are refused.
"""
import hashlib
import hmac
import json

EVENTS = {          # event name -> required payload fields
    "ticket.created": ("ticket_id", "title", "machine_id"),
    "alert.raised": ("alert_id", "machine_id", "severity"),
}


class UnknownEvent(ValueError):
    pass


class BadPayload(ValueError):
    pass


def build_event(name: str, data: dict, secret: str) -> dict:
    if name not in EVENTS:
        raise UnknownEvent(name)
    missing = [f for f in EVENTS[name] if f not in data]
    if missing:
        raise BadPayload(f"{name} needs {', '.join(missing)}")
    body = json.dumps({"event": name, "data": {f: data[f] for f in EVENTS[name]}}, sort_keys=True, separators=(",", ":"))
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"body": body, "signature": f"sha256={sig}"}
