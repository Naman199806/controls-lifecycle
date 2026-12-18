"""Coverage for api.routes.alerts_rules (brief 267): rules get/put, my alerts, ack, push subscriptions, tenant 404s."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

import store
from store import alerts as real_alerts

from api.routes import alerts_rules as ar
from cov267_api_helpers import READ, client_for, install_session, principal
from v3_harness import TENANT_B, USER_B, USER_A
from unittest.mock import MagicMock

LID, AID, CR = (uuid.uuid4() for _ in range(3))
NOW = datetime(2026, 12, 8, 14, tzinfo=timezone.utc)
EP = "https://push.example.test/send/cov-1"


def _event(kind="line_down", deep_link="/lines/x", **kw):
    d = dict(id=AID, line_id=LID, line_name="Line 4", kind=kind, title="t", detail="d", deep_link=deep_link, escalated_from=None,
             reason_note="n", rule="line_down.v1", source="rules", created_at=NOW, acknowledged_at=None)
    d.update(kw)
    return N(**d)


def _setup(monkeypatch, visible=True):
    install_session(monkeypatch)
    alerts = MagicMock(name="alerts")
    alerts.AlertRuleIn = real_alerts.AlertRuleIn
    monkeypatch.setattr(store, "alerts", alerts, raising=False)

    def require_visible(s, table, id_):
        if not visible:
            raise store.StoreNotFound("line")

    monkeypatch.setattr("store._sql.require_visible", require_visible)
    hub = N(list_stewards=lambda s, lid: [N(user_id=USER_A, role="owner"), N(user_id=USER_B, role="backup")])
    monkeypatch.setattr(store, "line_hub", hub, raising=False)
    c, who = client_for(ar.router, scopes=READ)
    return c, who, alerts


def test_get_and_put_rules_use_my_steward_role(monkeypatch):
    c, who, alerts = _setup(monkeypatch)
    alerts.list_alert_rules.return_value = []
    body = c.get(f"/lines/{LID}/alert-rules").json()
    assert body["role"] == "owner" and len(body["rules"]) == len(ar.alerting.KINDS)
    saved = [N(kind="line_down", threshold=15.0, enabled=True, channel="in_app", quiet_start="22:00", quiet_end="06:00",
               utc_offset_minutes=0, escalate_after_minutes=10, daily_cap=4)]
    alerts.save_alert_rules.return_value = saved
    put = c.put(f"/lines/{LID}/alert-rules", json={"rules": [{"kind": "line_down", "threshold": 15, "channel": "in_app",
                                                               "quiet_start": "22:00", "quiet_end": "06:00"}]})
    assert put.status_code == 200 and put.json()["rules"][0]["saved"] is True
    sent = alerts.save_alert_rules.call_args.args[2]
    assert sent[0].kind == "line_down" and sent[0].threshold == 15
    who.current = principal(user="00000000-0000-0000-0000-0000000000cc", scopes=READ)    # not a steward: reviewer
    assert c.get(f"/lines/{LID}/alert-rules").json()["role"] == "reviewer"
    assert c.put(f"/lines/{LID}/alert-rules", json={"rules": [{"kind": "x"}] }).status_code == 422
    too_many = {"rules": [{"kind": "line_down"}] * (len(ar.alerting.KINDS) + 1)}
    assert c.put(f"/lines/{LID}/alert-rules", json=too_many).status_code == 422


def test_rules_of_another_tenants_line_are_404(monkeypatch):
    c, who, alerts = _setup(monkeypatch, visible=False)
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/lines/{LID}/alert-rules").status_code == 404
    assert c.put(f"/lines/{LID}/alert-rules", json={"rules": []}).status_code == 404
    alerts.save_alert_rules.assert_not_called()


def test_event_out_links_review_and_explains_why():
    legacy = ar.event_out(_event())
    assert legacy.why == "Line down. Rule line_down.v1." and legacy.why_rule_id == "line_down.v1"
    assert legacy.change_request_id is None and legacy.escalated is False and legacy.state == "open"
    review = ar.event_out(_event("review_waiting", f"/lines/{LID}/hub/changes/{CR}", escalated_from=USER_B))
    assert review.change_request_id == CR and review.escalated is True
    other_kind = ar.event_out(_event("line_down", f"/lines/{LID}/hub/changes/{CR}"))
    assert other_kind.change_request_id is None
    fresh = ar.event_out(_event(trip_value=45.0, threshold_value=30.0, state="acknowledged", occurrence_count=3,
                                chattering=True, escalated_to_manager_at=NOW))
    assert fresh.why and fresh.why != legacy.why and fresh.escalated_to_manager and fresh.chattering
    assert fresh.state == "acknowledged" and fresh.occurrence_count == 3


def test_my_alerts_count_one_ack(monkeypatch):
    c, who, alerts = _setup(monkeypatch)
    alerts.list_my_events.return_value = N(items=[_event()], next_cursor="c2")
    alerts.unread_alert_count.return_value = 4
    page = c.get("/me/alerts", params={"open_only": "true", "limit": 10}).json()
    assert page["unread"] == 4 and page["next_cursor"] == "c2" and page["items"][0]["label"] == "Line down"
    assert alerts.list_my_events.call_args.kwargs == {"open_only": True, "limit": 10, "cursor": None}
    assert c.get("/me/alerts", params={"limit": 101}).status_code == 422
    assert c.get("/me/alerts/count").json() == {"unread": 4}
    alerts.get_my_event.return_value = _event()
    assert c.get(f"/me/alerts/{AID}").json()["id"] == str(AID)
    alerts.acknowledge_event.return_value = _event(acknowledged_at=NOW)
    assert c.post(f"/me/alerts/{AID}/ack").json()["acknowledged_at"] is not None
    alerts.get_my_event.side_effect = store.StoreNotFound("alert")
    alerts.acknowledge_event.side_effect = store.StoreNotFound("alert")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)           # not mine: 404
    assert c.get(f"/me/alerts/{AID}").status_code == 404
    assert c.post(f"/me/alerts/{AID}/ack").status_code == 404
    assert c.get("/me/alerts/nope").status_code == 422


def test_push_subscription_add_and_remove(monkeypatch):
    c, _, alerts = _setup(monkeypatch)
    ok = c.post("/me/push-subscriptions", json={"endpoint": EP, "p256dh": "k", "auth": "a", "user_agent": "UA"})
    assert ok.status_code == 201 and ok.json() == {"ok": True}
    assert alerts.add_push_subscription.call_args.kwargs["user_agent"] == "UA"
    alerts.remove_push_subscription.return_value = True
    assert c.request("DELETE", "/me/push-subscriptions", json={"endpoint": EP}).json() == {"ok": True}
    alerts.remove_push_subscription.return_value = False
    assert c.request("DELETE", "/me/push-subscriptions", json={"endpoint": EP}).status_code == 404
    assert c.request("DELETE", "/me/push-subscriptions", json={"endpoint": "short"}).status_code == 422
