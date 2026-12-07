"""Alert scan and digest: pure detection, risk via rules, rendering, providers, and the jobs over a
fake store.alerts (the real repository is covered by packages/store/tests/test_alerts_db.py)."""
from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import store
import store.alerts as real
from store.alerts import Alert, DeviceFact, Recipient, ScanFacts, SpareFact
from worker import jobs_alerts as ja

SRC = "https://vendor.example/notices/1756-L73"
PLANT = uuid4()
MACHINE = uuid4()
ROOM = uuid4()
NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)   # a Wednesday


def device(name="PLC", cat="1756-L73", series="B", status="active", crit=3, dev_id=None, src=SRC):
    return DeviceFact(id=dev_id or uuid4(), name=name, machine_id=MACHINE, machine_name="Press 1", plant_id=PLANT,
                      criticality=crit, downtime_cost_per_hour=None, raw_catalog_number=f"{cat}/{series}",
                      catalog_number=cat, series=series, vendor="Rockwell Automation", is_controller=False,
                      lifecycle_status=status, lifecycle_source_url=src if status else None,
                      lifecycle_checked_on=date(2026, 12, 1) if status else None)


def spare(cat="1756-L73", series="B", qty=2):
    return SpareFact(storeroom_id=ROOM, storeroom_name="Main storeroom", plant_id=PLANT,
                     raw_catalog_number=f"{cat}/{series}", catalog_number=cat, series=series,
                     manufacturer="Rockwell Automation", quantity=qty)


def run(previous, devices, spares=(), threshold=50):
    facts = ScanFacts(devices=tuple(devices), spares=tuple(spares))
    return ja.detect(previous, facts, ja.compute_risk(facts), threshold=threshold, weights_version="risk-1.0.0")


# ---- detection ----

def test_first_scan_is_a_silent_baseline():
    d = device(status="end_of_life")
    out = run({}, [d], [spare(qty=0)])
    assert out.baseline and out.alerts == []
    assert out.state[ja.lifecycle_subject(d.id)] == "end_of_life"
    assert out.state[ja.spare_subject(ROOM, "1756-L73", "B")] == "0"
    assert ja.risk_subject(d.id) in out.state


def test_lifecycle_change_alerts_with_source():
    d = device(status="end_of_life")
    first = run({}, [device(status="active", dev_id=d.id)], [spare()])
    out = run(first.state, [d], [spare()])
    [a] = [x for x in out.alerts if x.kind == "lifecycle_change"]
    assert a.old_value == "active" and a.new_value == "end_of_life"
    assert a.source_url == SRC and a.device_id == d.id and a.machine_id == MACHINE
    assert a.title == "1756-L73/B is now End of life"
    assert "Active to End of life" in a.body
    again = run(out.state, [d], [spare()])
    assert [x for x in again.alerts if x.kind == "lifecycle_change"] == []      # no repeat


def test_no_lifecycle_alert_without_confirmed_record_or_to_unknown():
    d = device(status=None)
    out = run({ja.lifecycle_subject(d.id): "active"}, [d])
    assert not [x for x in out.alerts if x.kind == "lifecycle_change"]
    assert ja.lifecycle_subject(d.id) in out.removed
    u = device(status="unknown")
    out = run({ja.lifecycle_subject(u.id): "active"}, [u])
    assert not [x for x in out.alerts if x.kind == "lifecycle_change"]
    nosrc = device(status="discontinued", src=None)
    out = run({ja.lifecycle_subject(nosrc.id): "active"}, [nosrc])
    assert not [x for x in out.alerts if x.kind == "lifecycle_change"]


def test_spare_drop_to_zero_only_for_installed_parts():
    d = device()
    prev = run({}, [d], [spare(qty=2), spare(cat="9999-ZZ", qty=4)]).state
    assert ja.spare_subject(ROOM, "9999-ZZ", "B") not in prev
    out = run(prev, [d], [spare(qty=0), spare(cat="9999-ZZ", qty=0)])
    [a] = [x for x in out.alerts if x.kind == "spare_zero"]
    assert a.old_value == "2" and a.new_value == "0" and a.storeroom_id == ROOM
    assert a.title == "No spare 1756-L73/B left in Main storeroom"
    assert "1 installed device use" in a.body
    assert not [x for x in run(out.state, [d], [spare(qty=0)]).alerts if x.kind == "spare_zero"]
    assert not [x for x in run(prev, [d], [spare(qty=1)]).alerts if x.kind == "spare_zero"]


def test_risk_crossing_threshold_upward_only():
    d = device(status="active", crit=3)
    low = run({}, [d], [spare(qty=2)])
    score_low = int(low.state[ja.risk_subject(d.id)])
    hot = device(status="discontinued", crit=5, dev_id=d.id)
    out = run(low.state, [hot], [spare(qty=0)])
    score_hot = int(out.state[ja.risk_subject(d.id)])
    assert score_low < 50 <= score_hot
    [r] = [x for x in out.alerts if x.kind == "risk_threshold"]
    assert r.old_value == str(score_low) and r.new_value == str(score_hot)
    assert r.source_note == "Rule verdict: risk weights risk-1.0.0" and r.source_url is None
    assert "does not say whether a part is compatible or safe to install" in r.body
    back = run(out.state, [d], [spare(qty=2)])
    assert not [x for x in back.alerts if x.kind == "risk_threshold"]       # falling is not an alert


def test_detection_is_deterministic():
    ds = [device(name=f"D{i}", status="end_of_life") for i in range(5)]
    prev = {ja.lifecycle_subject(d.id): "active" for d in ds}
    a, b = run(prev, ds), run(prev, list(reversed(ds)))
    assert [x.subject for x in a.alerts] == [x.subject for x in b.alerts]
    assert a.state == b.state


def test_risk_uses_rules_engine():
    from parser import Device
    from rules import score_device

    d = device(status="discontinued", crit=4)
    got = ja.compute_risk(ScanFacts(devices=(d,), spares=()))[str(d.id)]
    want = score_device(Device(name="x", catalog_number="1756-L73", series="B", raw_catalog_number="1756-L73/B",
                               vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None,
                               keying=None), "discontinued", None, 4)
    assert (got.score, got.band) == (want.score, want.band)
    assert ja.risk_threshold() == 50


# ---- rendering and providers ----

def stored(kind="lifecycle_change", read=False, url=SRC, title="1756-L73/B is now End of life"):
    return Alert(id=uuid4(), kind=kind, subject="s", title=title, body="PLC on Press 1 changed.", old_value="active",
                 new_value="end_of_life", catalog_number="1756-L73/B", device_id=None, machine_id=None,
                 storeroom_id=None, source_url=url, source_note=None, created_at=NOW, read=read)


def test_week_start_is_monday():
    assert ja.week_start_for(NOW) == date(2026, 12, 7)


def test_render_digest_lists_alerts_with_sources_and_opt_out():
    msg = ja.render_digest(to="a@example.test", tenant_name="Acme <Foods>", week_start=date(2026, 12, 7),
                           alerts=[stored(), stored("spare_zero", read=True, url=None, title="No spare <x>")],
                           app_url="https://app.example/")
    assert msg.subject == "Acme <Foods>: 2 alerts this week"
    assert "2 alerts, 1 unread: lifecycle change 1, spare at zero 1." in msg.text
    assert f"Source: {SRC}" in msg.text and "https://app.example/alerts#digest" in msg.text
    assert "Acme &lt;Foods&gt;" in msg.html and "No spare &lt;x&gt;" in msg.html
    assert "compatible or safe to install" in msg.text


def test_render_empty_and_capped_digest():
    empty = ja.render_digest(to="a@x.test", tenant_name="Acme", week_start=date(2026, 12, 7), alerts=[],
                             app_url="https://app.example")
    assert empty.subject == "Acme: no new alerts this week" and "Nothing changed" in empty.text
    many = ja.render_digest(to="a@x.test", tenant_name="Acme", week_start=date(2026, 12, 7),
                            alerts=[stored() for _ in range(25)], app_url="https://app.example")
    assert "and 5 more" in many.text and many.text.count("- Lifecycle change:") == ja.DIGEST_SHOWN


def test_console_provider_prints_and_unknown_provider_fails(monkeypatch):
    buf = io.StringIO()
    ja.ConsoleEmailProvider(buf).send(ja.EmailMessage("a@x.test", "Subj", "Body", "<p>Body</p>"))
    assert "a@x.test" in buf.getvalue() and "Subject: Subj" in buf.getvalue()
    ja.configure()
    monkeypatch.delenv("ALERTS_EMAIL_PROVIDER", raising=False)
    assert isinstance(ja.email_provider(), ja.ConsoleEmailProvider)
    monkeypatch.setenv("ALERTS_EMAIL_PROVIDER", "smtp")
    with pytest.raises(ja.PermanentJobError) as e:
        ja.email_provider()
    assert e.value.code == "ALERTS_EMAIL_NOT_CONFIGURED"


# ---- jobs over a fake store ----

class FakeAlerts:
    """Just enough of store.alerts for the jobs: state, alerts, receipts, digests."""
    AlertIn = real.AlertIn

    def __init__(self, facts):
        self.facts = facts
        self.state: dict = {}
        self.alerts: list[Alert] = []
        self.digests: set = set()
        self.recipients = [Recipient(UUID(int=1), "one@example.test"), Recipient(UUID(int=2), None)]

    def scan_facts(self, s):
        return self.facts

    def load_state(self, s):
        return dict(self.state)

    def commit_scan(self, s, state, alerts, removed=()):
        for k in removed:
            self.state.pop(k, None)
        self.state.update(state)
        made = []
        for a in alerts:
            real.validate(a)
            made.append(Alert(id=real.uuid7(), kind=a.kind, subject=a.subject, title=a.title, body=a.body,
                              old_value=a.old_value, new_value=a.new_value, catalog_number=a.catalog_number,
                              device_id=a.device_id, machine_id=a.machine_id, storeroom_id=a.storeroom_id,
                              source_url=a.source_url, source_note=a.source_note, created_at=NOW, read=False))
        self.alerts += made
        return made

    def digest_recipients(self, s, tenant_id):
        return self.recipients

    def digest_alerts(self, s, since):
        return [a for a in self.alerts if a.created_at >= since]

    def claim_digest(self, s, week, n):
        key = (str(s.user_id), week)
        if key in self.digests:
            return False
        self.digests.add(key)
        return True


@pytest.fixture
def fake(monkeypatch):
    d = device(status="active")
    f = FakeAlerts(ScanFacts(devices=(d,), spares=(spare(qty=2),)))
    for name in ("scan_facts", "load_state", "commit_scan", "digest_recipients", "digest_alerts", "claim_digest"):
        monkeypatch.setattr(real, name, getattr(f, name))

    @contextmanager
    def session(engine, tenant_id=None, user_id=None):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)
    monkeypatch.setattr(store, "tenant_session", session)
    monkeypatch.setattr(store, "service_session", lambda engine: session(engine))
    monkeypatch.setattr(ja, "_store_engine", lambda: object())
    f.device = d
    return f


def job(task, **kw):
    """Run a task eagerly with a tracked job id and return its stored JobStatus."""
    from jobqueue.status import JobStatus, _now, get_store, uuid7

    jid = uuid7()
    get_store().put(JobStatus(job_id=jid, state="queued", request_id="r", created_at=_now(), updated_at=_now(),
                              kind=task.name.split(".")[-1], tenant_id="t1"))
    task.apply(kwargs=dict(request_id="r", tenant_id="t1", job_id=jid, **kw))
    return get_store().get(jid)


def test_scan_job_baseline_then_alerts(fake):
    first = job(ja.scan_alerts, user_id="u").result
    assert first["baseline"] is True and first["alerts_created"] == 0
    assert first["risk_threshold"] == 50 and first["weights_version"] == "risk-1.0.0"
    fake.facts = ScanFacts(devices=(device(status="discontinued", crit=5, dev_id=fake.device.id),),
                           spares=(spare(qty=0),))
    second = job(ja.scan_alerts, user_id="u").result
    assert second["by_kind"] == {"lifecycle_change": 1, "risk_threshold": 1, "spare_zero": 1}
    third = job(ja.scan_alerts, user_id="u").result
    assert third["alerts_created"] == 0


def test_scan_rejects_bad_threshold(fake):
    with pytest.raises(ja.PermanentJobError):
        ja.scan(SimpleNamespace(), threshold=0)
    st = job(ja.scan_alerts, user_id="u", risk_threshold=101)
    assert st.state == "failed" and st.error.code == "ALERTS_INVALID_THRESHOLD"


def test_digest_sends_once_per_week_and_skips_missing_email(fake):
    ja.scan(SimpleNamespace())
    fake.facts = ScanFacts(devices=(device(status="end_of_life", dev_id=fake.device.id),), spares=(spare(qty=2),))
    ja.scan(SimpleNamespace())
    box = ja.MemoryEmailProvider()
    r = ja.send_digests(object(), "t1", "Acme", provider=box, at=NOW)
    assert r == {"week_start": "2026-12-07", "recipients": 2, "sent": 1, "already_sent": 0, "no_email": 1}
    [msg] = box.outbox
    assert msg.to == "one@example.test" and msg.subject == "Acme: 1 alert this week" and SRC in msg.text
    again = ja.send_digests(object(), "t1", "Acme", provider=box, at=NOW + timedelta(hours=2))
    assert again["sent"] == 0 and again["already_sent"] == 1 and len(box.outbox) == 1
    nxt = ja.send_digests(object(), "t1", "Acme", provider=box, at=NOW + timedelta(days=8))
    assert nxt["sent"] == 1 and box.outbox[-1].subject == "Acme: no new alerts this week"


def test_digest_job_uses_configured_provider(fake):
    box = ja.MemoryEmailProvider()
    ja.configure(provider=box, clock=lambda: NOW)
    try:
        st = job(ja.send_alert_digest, tenant_name="Acme")
        out = st.result
    finally:
        ja.configure()
    assert st.state == "succeeded" and out["sent"] == 1 and box.outbox[0].to == "one@example.test"


def test_weekly_run_keeps_going_when_one_tenant_fails(fake, monkeypatch):
    calls = []
    good = SimpleNamespace(tenant_id="t1", tenant_name="Acme", user_id="u1")
    bad = SimpleNamespace(tenant_id="t2", tenant_name="Broken", user_id="u2")
    orig = ja.scan

    def scan(s, threshold=None):
        calls.append(s.tenant_id)
        if s.tenant_id == "t2":
            raise RuntimeError("boom")
        return orig(s, threshold=threshold)
    monkeypatch.setattr(ja, "scan", scan)
    box = ja.MemoryEmailProvider()
    out = ja.weekly_run(object(), provider=box, at=NOW, targets=[bad, good])
    assert out == {"tenants": 1, "failed": 1} and calls == ["t2", "t1"] and len(box.outbox) == 1
