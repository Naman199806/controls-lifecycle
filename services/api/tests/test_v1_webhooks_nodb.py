"""Webhook delivery without a database: the real HTTP post against a local receiver, and the dispatcher with the store scripted."""
from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace as NS

import pytest

from api.core import webhooks as hooks
from api.core import webhooks_dispatch as dispatch
from api.core.webhooks import PostResult


class Receiver:
    def __init__(self):
        self.answers, self.seen = [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.seen.append((dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                code = outer.answers.pop(0) if outer.answers else 204
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "http://169.254.169.254/")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/in"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def rx():
    r = Receiver()
    yield r
    r.srv.shutdown()
    r.srv.server_close()


def test_post_2xx_5xx_redirect_and_refused(rx):
    ok = hooks.post(rx.url, b"{}", {"X-A": "1"}, allow_private=True)
    assert ok.ok and ok.status == 204 and rx.seen[0][0]["X-A"] == "1"
    rx.answers = [500]
    bad = hooks.post(rx.url, b"{}", {}, allow_private=True)
    assert not bad.ok and bad.status == 500 and bad.error == "HTTP 500"
    rx.answers = [302]
    redirected = hooks.post(rx.url, b"{}", {}, allow_private=True)
    assert not redirected.ok and redirected.status == 302                      # a redirect is never followed
    down = hooks.post("http://127.0.0.1:9/never", b"{}", {}, allow_private=True)
    assert not down.ok and down.status is None and down.error
    blocked = hooks.post(rx.url, b"{}", {}, allow_private=False)
    assert not blocked.ok and blocked.status is None and len(rx.seen) == 3


def test_target_edge_cases():
    with pytest.raises(hooks.UnsafeTarget):
        hooks.check_target("https://x.example.com", allow_private=False, resolve=lambda h: (_ for _ in ()).throw(OSError()))
    hooks.check_target("https://93.184.216.34/x", allow_private=False)
    assert hooks.build_body(event_id=1, event_type="t", occurred_at=datetime(2026, 1, 1, tzinfo=timezone.utc), payload={"d": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    assert hooks.headers_for("s" * 20, delivery_id=1, event_type="t", body=b"{}", now=5)["X-Racklore-Timestamp"] == "5"


# ---- the dispatcher with the store scripted ------------------------------------------------------------------

class Store:
    def __init__(self, due):
        self.due, self.attempts = due, []

    def tenants_with_subscriptions(self, s):
        return [uuid.UUID(int=1), uuid.UUID(int=2)]

    def scan_tenant(self, s, tenant):
        return 2

    def claim_due(self, s, limit, tenant_id=None):
        return self.due

    def record_attempt(self, s, d, *, ok, status, error):
        self.attempts.append((d.delivery_id, ok, status, error))
        return "delivered" if ok else ("failed" if d.attempts >= 5 else "pending")


def _due(i, attempts=0):
    from store.webhooks import DueDelivery

    return DueDelivery(delivery_id=uuid.UUID(int=100 + i), tenant_id=uuid.UUID(int=1), url="https://hooks.example.com/in", secret="whsec_" + "k" * 30,
                       event_id=uuid.UUID(int=200 + i), event_type="stop.ended", occurred_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
                       payload={"stop_id": "x"}, attempts=attempts)


def test_run_once_counts_and_signs(monkeypatch):
    import store
    import store.webhooks  # noqa: F401  (a submodule: monkeypatch needs it loaded)

    st = Store([_due(1), _due(2, attempts=5), _due(3)])
    for name in ("tenants_with_subscriptions", "scan_tenant", "claim_due", "record_attempt"):
        monkeypatch.setattr(store.webhooks, name, getattr(st, name))

    @contextmanager
    def fake_session(engine):
        yield NS(conn=None)

    monkeypatch.setattr(store, "service_session", fake_session)
    posted = []

    def poster(url, body, headers):
        posted.append((url, body, headers))
        return PostResult(len(posted) == 1, 200 if len(posted) == 1 else 503, None if len(posted) == 1 else "HTTP 503")

    res = dispatch.run_once("ENGINE", poster=poster)
    assert (res.events, res.sent, res.delivered, res.retrying, res.failed) == (4, 3, 1, 1, 1)
    url, body, headers = posted[0]
    assert hooks.verify_signature("whsec_" + "k" * 30, headers["X-Racklore-Timestamp"], body, headers["X-Racklore-Signature"])
    one = dispatch.run_once("ENGINE", poster=poster, tenant_id=str(uuid.UUID(int=1)))
    assert one.events == 2
    monkeypatch.setattr(hooks, "post", lambda url, body, headers: PostResult(True, 200))
    assert dispatch.run_once("ENGINE").sent == 3                                # default poster is the real one


def test_a_name_that_answers_private_after_the_check_gets_nothing(rx, monkeypatch):
    """The address is looked up again to connect: what counts is where the connection really went."""
    monkeypatch.setattr(hooks, "check_target", lambda *a, **k: None)       # it looked public a moment ago
    got = hooks.post(rx.url, b"{}", {}, allow_private=False)
    assert not got.ok and got.status is None and "private" in got.error
    assert rx.seen == []


def test_an_ipv4_address_written_as_ipv6_is_the_same_address():
    with pytest.raises(hooks.UnsafeTarget):
        hooks.check_target("https://[::ffff:10.0.0.5]/x", allow_private=False)
