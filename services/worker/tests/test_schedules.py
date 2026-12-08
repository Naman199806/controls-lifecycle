"""Notification schedules (brief 109) with a frozen clock: each kind, channels, quiet hours, the alert flood rule,
failed webhooks, retries, AI wording and OEM monthly stats. In-memory repo and facts; no database, no network."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from store import notifications as n
from worker.schedules import MemorySinks, Tick, run_oem_tick, run_tick, timing
from worker.schedules import channels as ch
from worker.schedules import content as C

from schedules_fakes import (DAY, LINE1, LINE2, MANAGER, OTHER, OWNER, TECH, TENANT, FakeFacts, MemoryRepo, at,
                             critical, recipient, spare, team)

TUESDAY = DAY
MONDAY = date(2026, 12, 7)
NEXT_MONDAY = date(2026, 12, 14)


def people(**over):
    base = {
        "owner": recipient(OWNER, "engineer", owned=[LINE1]),
        "tech": recipient(TECH, "maintenance", member=[LINE1]),
        "manager": recipient(MANAGER, "manager", role="owner"),
        "other": recipient(OTHER, "engineer", owned=[LINE2]),
    }
    base.update(over)
    return list(base.values())


class World:
    def __init__(self, recipients=None, configs=None, facts=None, fail=None, llm=None):
        self.now = at(0)
        self.repo = MemoryRepo(recipients or people(), configs if configs is not None else team(),
                               clock=lambda: self.now)
        self.facts = facts or FakeFacts()
        self.sinks = MemorySinks(fail=fail)
        self.llm = llm

    def tick(self, when):
        self.now = when
        return run_tick(Tick(tenant_id=TENANT, now=when, repo=self.repo, facts=self.facts, sink_factory=self.sinks,
                             llm=self.llm, app_url="https://app.example"))

    def sent(self, channel):
        return self.sinks.by_channel[channel].sent


# ---- timing -------------------------------------------------------------------------------------------------

def test_timing_daily_weekly_monthly_and_catch_up():
    daily = n.parse_schedule("line_daily", "daily 18:00")
    assert timing.due(daily, "UTC", at(17, 59)) is None
    assert timing.due(daily, "UTC", at(18, 0)) == (at(18), "2026-12-08")
    assert timing.due(daily, "UTC", at(19, 59)) == (at(18), "2026-12-08")
    assert timing.due(daily, "UTC", at(20, 0)) is None                                  # past the catch-up window
    # Berlin is UTC+1 in December: 18:00 local is 17:00 UTC
    assert timing.due(daily, "Europe/Berlin", at(17, 0)) == (at(17), "2026-12-08")
    weekly = n.parse_schedule("plant_weekly", "weekly mon 07:00")
    assert timing.due(weekly, "UTC", at(7, 1, MONDAY)) == (at(7, 0, MONDAY), "2026-W50")
    assert timing.due(weekly, "UTC", at(7, 1, TUESDAY)) is None
    monthly = n.parse_schedule("oem_monthly", "monthly 1 08:00")
    assert timing.due(monthly, "UTC", at(8, 3, date(2027, 1, 1))) == (at(8, 0, date(2027, 1, 1)), "2027-01")
    assert timing.due(monthly, "UTC", at(8, 3, date(2027, 1, 2))) is None


def test_quiet_hours_cross_midnight_in_local_time():
    q = (time(22), time(6))
    assert timing.in_quiet(at(23), *q, "UTC") and timing.in_quiet(at(5, 59), *q, "UTC")
    assert not timing.in_quiet(at(6), *q, "UTC") and not timing.in_quiet(at(12), *q, "UTC")
    assert timing.in_quiet(at(21, 30), *q, "Europe/Berlin")                              # 22:30 in Berlin
    assert not timing.in_quiet(at(12), None, None, "UTC")
    assert timing.in_quiet(at(13), time(12), time(14), "UTC")


# ---- end of shift -------------------------------------------------------------------------------------------

def test_shift_end_report_reaches_owner_and_next_shift_with_rule_numbers():
    w = World()
    assert w.tick(at(13, 59)).get("shift_end_reports", 0) == 0                          # Early still running
    out = w.tick(at(14, 5))
    assert out["shift_end_reports"] == 1
    owner_rows = w.repo.find(user_id=OWNER, kind="shift_end")
    assert {r.channel for r in owner_rows} == {"in_app", "email"}                     # engineer default
    assert {r.channel for r in w.repo.find(user_id=TECH, kind="shift_end")} == {"in_app"}   # maintenance: next shift
    assert w.repo.find(user_id=MANAGER, kind="shift_end") == []                       # manager: off by default
    assert w.repo.find(user_id=OTHER, kind="shift_end") == []                         # not their line
    [mail] = w.sent("email")
    assert mail.to == OWNER.hex[-4:] + "@example.com" or mail.to.endswith("@example.com")
    assert mail.subject == "End of shift: Filler line 1, Early"
    for want in ("Output 3600 good units of 4000 planned (90.0%)", "Unplanned downtime 40 min in 2 stops",
                 "Incidents opened 2, resolved 1, open now 1", "Voice entries 3", "2026-12-08 Early (06:00-14:00 UTC)",
                 "https://app.example/lines/" + str(LINE1) + "/shifts"):
        assert want in mail.text, want
    figs = {f["id"]: f for f in owner_rows[0].data["figures"]}
    assert figs["output"]["value"] == 3600 and figs["voice"]["value"] == 3
    assert "rules.shift.rollup" in figs["downtime"]["source"] and "voice" in figs["voice"]["source"]
    assert all(r.status == "sent" for r in w.repo.rows)
    # an overlapping tick sends nothing new; a tick past the catch-up window neither
    before = len(w.repo.rows)
    assert w.tick(at(14, 10)).get("duplicate", 0) >= 3 and len(w.repo.rows) == before
    w2 = World()
    assert w2.tick(at(16, 30)).get("shift_end_reports", 0) == 0


def test_team_channels_get_one_post_per_report():
    both = {"shift_end": (True, ("in_app", "teams"), "shift_end")}
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], prefs=both),
                     tech=recipient(TECH, "maintenance", member=[LINE1], prefs=both)))
    w.tick(at(14, 5))
    [post] = w.sent("teams")
    assert post.subject == "End of shift: Filler line 1, Early" and "Voice entries 3" in post.text
    [row] = w.repo.find(kind="shift_end", channel="teams")
    assert row.user_id is None and row.status == "sent"


def test_failed_webhook_is_logged_never_blocks_and_can_be_retried():
    prefs = {"shift_end": (True, ("in_app", "email", "slack"), "shift_end")}
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], prefs=prefs)),
              fail={"slack": "slack: HTTP 500"})
    out = w.tick(at(14, 5))
    assert out["failed"] == 1 and out["sent"] >= 3
    [bad] = w.repo.find(channel="slack")
    assert (bad.status, bad.error, bad.attempts) == ("failed", "slack: HTTP 500", 2)
    assert len(w.sent("email")) == 1                                                    # email still went out
    w.repo.request_retry(bad.id)                                                        # an admin asks again
    w.sinks.by_channel["slack"].fail = None
    out = w.tick(at(14, 15))
    assert out["retried"] == 1
    [again] = w.repo.find(channel="slack")
    assert again.status == "sent" and again.attempts == 3 and len(w.sent("slack")) == 1


def test_unconfigured_channel_and_missing_email_are_recorded_as_failed():
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], email="")), configs={})
    w.tick(at(14, 5))
    [row] = w.repo.find(user_id=OWNER, channel="email")
    assert row.status == "failed" and "not configured" in row.error
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], email="")))
    w.tick(at(14, 5))
    assert w.repo.find(user_id=OWNER, channel="email")[0].error == "no email address for this member"


def test_a_failing_step_does_not_stop_the_others():
    w = World(facts=FakeFacts(fail={"critical_faults"}))
    out = w.tick(at(14, 5))
    assert out["error_alerts"] == 1 and out["shift_end_reports"] == 1


# ---- daily / weekly / my work -------------------------------------------------------------------------------

def test_daily_line_digest_at_the_owners_local_time():
    w = World()
    assert not w.repo.find(kind="line_daily") and w.tick(at(17, 59)) is not None
    assert not w.repo.find(kind="line_daily")
    w.tick(at(18, 1))
    rows = w.repo.find(kind="line_daily", user_id=OWNER)
    assert {r.channel for r in rows} == {"in_app", "email"}
    figs = {f["id"]: f["text"] for f in rows[0].data["figures"]}
    # the 24 h window holds Late (Dec 7, 18-22 h), Early and Late until 18:00: plan 2000 + 4000 + 2000
    assert figs["l1-output"] == "Filler line 1: Output 3600 good units of 8000 planned (45.0%)"
    assert figs["l1-voice"] == "Filler line 1: Voice entries 3"
    assert rows[0].data["window"] == [at(18, 0, date(2026, 12, 7)).isoformat(), at(18).isoformat()]
    assert w.repo.find(kind="line_daily", user_id=TECH) == []                          # maintenance: off by default
    # a Berlin owner gets it at 17:00 UTC
    w2 = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], tz="Europe/Berlin")))
    w2.tick(at(17, 1))
    assert w2.repo.find(kind="line_daily", user_id=OWNER)


def test_weekly_plant_story_for_the_manager_on_monday():
    w = World()
    w.tick(at(7, 5, TUESDAY))
    assert not w.repo.find(kind="plant_weekly")
    w.tick(at(7, 5, NEXT_MONDAY))                                                       # the week Dec 7-14
    rows = w.repo.find(kind="plant_weekly", user_id=MANAGER)
    assert {r.channel for r in rows} == {"in_app", "email"}
    r = rows[0]
    assert r.subject == "Weekly plant story: Plant North" and r.data["period"] == "2026-W51"
    figs = {f["id"]: f["text"] for f in r.data["figures"]}
    assert figs["worst-downtime"] == "Most unplanned downtime: Filler line 1, 40 min"
    assert figs["most-incidents"] == "Most incidents opened: Filler line 1, 2"
    assert figs["incidents"] == "Incidents opened 2, resolved 1, open now 1"


def test_my_work_today_for_maintenance_at_six():
    w = World()
    w.tick(at(5, 59))
    assert not w.repo.find(kind="my_work")
    w.tick(at(6, 2))
    rows = w.repo.find(kind="my_work", user_id=TECH)
    assert {r.channel for r in rows} == {"in_app", "email"}
    assert rows[0].subject == "My work today: Filler line 1"
    figs = {f["id"]: f["value"] for f in rows[0].data["figures"]}
    assert figs == {"open-incidents": 1, "due-today": 2, "overdue": 1, "pm-due": 4}
    assert w.repo.find(kind="my_work", user_id=OWNER) == []


# ---- alerts -------------------------------------------------------------------------------------------------

def test_critical_fault_alerts_the_line_and_managers_immediately():
    f = FakeFacts(critical=[critical(started=at(9))])
    w = World(facts=f)
    w.tick(at(9, 1))
    got = {(r.user_id, r.channel) for r in w.repo.find(kind="alert")}
    assert got == {(OWNER, "in_app"), (OWNER, "email"), (TECH, "in_app"), (TECH, "email"), (MANAGER, "in_app")}
    assert w.sent("email")[0].subject == "Critical fault: Filler down"
    w.tick(at(9, 6))                                                                    # once per alert
    assert len(w.repo.find(kind="alert")) == 5


def test_quiet_hours_hold_email_but_not_critical_faults_then_flush():
    quiet = (time(22), time(6))
    f = FakeFacts(spares=[spare()], critical=[critical(started=at(23, 0, date(2026, 12, 7)))])
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], quiet=quiet)), facts=f)
    w.tick(at(23, 30, date(2026, 12, 7)))
    owner = {(r.data["alert_type"], r.channel): r.status for r in w.repo.find(user_id=OWNER, kind="alert")}
    assert owner[("critical_fault", "email")] == "sent"                                 # critical bypasses quiet hours
    assert owner[("spare_below_min", "email")] == "held"
    assert owner[("spare_below_min", "in_app")] == "sent"                               # in-app is silent anyway
    w.tick(at(5, 0))                                                                    # still quiet
    assert w.repo.find(user_id=OWNER, kind="alert_digest") == []
    w.tick(at(6, 1))
    [digest] = w.repo.find(user_id=OWNER, kind="alert_digest")
    assert digest.channel == "email" and digest.status == "sent" and digest.data["reason"] == "quiet"
    assert "Spare below minimum: 1756-L73/B" in digest.body
    assert [r.status for r in w.repo.find(user_id=OWNER, kind="alert", channel="email")
            if r.data["alert_type"] == "spare_below_min"] == ["bundled"]


def test_more_than_five_alerts_in_an_hour_become_one_digest():
    f = FakeFacts(spares=[spare(part=f"PART-{i}") for i in range(8)])
    w = World(people(owner=recipient(OWNER, "engineer", owned=[LINE1], prefs={"alert": (True, ("in_app",), "immediate")})),
              facts=f)
    w.tick(at(10, 0))
    mine = w.repo.find(user_id=OWNER, kind="alert")
    assert sorted(r.status for r in mine) == ["held"] * 3 + ["sent"] * 5
    w.tick(at(10, 30))                                                                  # the hour is not over
    assert w.repo.find(user_id=OWNER, kind="alert_digest") == []
    w.tick(at(11, 1))
    [digest] = w.repo.find(user_id=OWNER, kind="alert_digest")
    assert digest.subject == "3 alerts in the last hour" and digest.data["reason"] == "flood"
    assert sorted(r.status for r in w.repo.find(user_id=OWNER, kind="alert")) == ["bundled"] * 3 + ["sent"] * 5


def test_bulletin_alert_for_lines_running_the_model():
    b = n.Bulletin(id=uuid4(), title="Replace feed roller", severity="urgent", version=2, oem_name="Krones",
                   model="Modulfill", published_at=at(8), line_ids=(LINE2,))
    w = World(facts=FakeFacts(bulletins_=[b]))
    w.tick(at(8, 5))
    users = {r.user_id for r in w.repo.find(kind="alert")}
    assert users == {OTHER, MANAGER}
    assert w.repo.find(kind="alert", user_id=OTHER)[0].subject == "Service bulletin: Replace feed roller"


# ---- AI wording ---------------------------------------------------------------------------------------------

def test_ai_words_the_report_and_cites_figures_numbers_from_rules():
    reply = json.dumps({"lines": [
        {"text": "Early made 3600 good units, 90.0% of the 4000 planned.", "cites": ["F1"]},
        {"text": "Jams cost 45 min.", "cites": ["F3"]},                                   # not the rules' 40
        {"text": "3 entries came in by voice.", "cites": ["F5"]},
    ]})
    llm = FakeLLM([LLMResponse(text=reply, model="fake-digest", usage=Usage(10, 10))])
    w = World(llm=llm)
    w.tick(at(14, 5))
    row = w.repo.find(user_id=OWNER, kind="shift_end", channel="in_app")[0]
    assert row.data["ai_status"] == "ok"
    assert row.data["summary"] == [{"text": "Early made 3600 good units, 90.0% of the 4000 planned.", "cites": ["output"]},
                                   {"text": "3 entries came in by voice.", "cites": ["voice"]}]
    assert "[output]" in row.body and "45 min" not in row.body
    assert len(llm.calls) == 1                                                          # worded once per report


def test_without_ai_the_figures_are_sent_as_they_are():
    w = World()
    w.tick(at(14, 5))
    row = w.repo.find(user_id=OWNER, kind="shift_end", channel="in_app")[0]
    assert row.data["ai_status"] == "not_configured" and row.data["summary"] == []
    assert "Figures (fixed rules)" in row.body


# ---- OEM monthly --------------------------------------------------------------------------------------------

class OemRepo:
    def __init__(self):
        self.repo = MemoryRepo([])
        self.org = uuid4()
        self.user = uuid4()

    def oem_recipients(self):
        return [n.OemRecipient(oem_org_id=self.org, org_name="Krones", user_id=self.user, email="oem@krones.example")]

    def oem_stats(self, org):
        return [n.OemStat(kind="fault_code", key="E-101", model="Modulfill", plant_count=4, event_count=12, value=None),
                n.OemStat(kind="mtbf", key="", model="Modulfill", plant_count=3, event_count=5, value=310.5)]

    def claim(self, d):
        return self.repo.claim(d)

    def finish(self, *a, **k):
        return self.repo.finish(*a, **k)


def test_oem_monthly_stats_on_the_first():
    r = OemRepo()
    sinks = MemorySinks()
    assert run_oem_tick(r, at(8, 5, date(2027, 1, 2)), sink_factory=sinks) == {}
    out = run_oem_tick(r, at(8, 5, date(2027, 1, 1)), sink_factory=sinks,
                       email_config={"host": "smtp.example.com", "port": 587, "sender": "noreply@example.com"})
    assert out == {"sent": 2}
    [mail] = sinks.by_channel["email"].sent
    assert mail.to == "oem@krones.example" and mail.subject == "Monthly field stats: Krones"
    assert "Field events reported 17" in mail.text and "E-101: 12 events across 4 plants" in mail.text
    assert {x.oem_org_id for x in r.repo.rows} == {r.org} and all(x.tenant_id is None for x in r.repo.rows)
    assert run_oem_tick(r, at(8, 10, date(2027, 1, 1)), sink_factory=sinks) == {"duplicate": 2}
    r2 = OemRepo()
    out = run_oem_tick(r2, at(8, 5, date(2027, 1, 1)), sink_factory=sinks)          # no platform SMTP
    assert out == {"sent": 1, "failed": 1}


# ---- channels -----------------------------------------------------------------------------------------------

MSG = ch.OutMessage(channel="teams", subject="End of shift", text="Output 3600", to=None)


def test_payloads():
    p = ch.teams_payload(MSG)
    card = p["attachments"][0]
    assert p["type"] == "message" and card["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert card["content"]["body"][0]["text"] == "End of shift" and "Output 3600" in card["content"]["body"][1]["text"]
    assert ch.slack_payload(MSG)["text"].startswith("*End of shift*")


def test_webhook_sink_posts_to_allowlisted_hosts_only():
    posted = []
    ok = ch.WebhookSink("teams", {"webhook_url": "https://acme.webhook.office.com/x"},
                        post=lambda url, body: posted.append((url, body)) or 200)
    ok.send(MSG)
    assert posted[0][0] == "https://acme.webhook.office.com/x"
    with pytest.raises(ch.SendError, match="not allowed"):
        ch.WebhookSink("teams", {"webhook_url": "https://169.254.169.254/x"}, post=lambda u, b: 200).send(MSG)
    with pytest.raises(ch.SendError, match="HTTP 500"):
        ch.WebhookSink("slack", {"webhook_url": "https://hooks.slack.com/x"}, post=lambda u, b: 500).send(MSG)

    def boom(u, b):
        raise TimeoutError("slow")
    with pytest.raises(ch.SendError, match="TimeoutError"):
        ch.WebhookSink("slack", {"webhook_url": "https://hooks.slack.com/x"}, post=boom).send(MSG)


def test_smtp_sink_uses_tenant_settings_and_env_password():
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            calls.append(("starttls",))

        def login(self, user, pw):
            calls.append(("login", user, pw))

        def send_message(self, m):
            calls.append(("send", m["To"], m["Subject"], m["From"]))

    cfg = {"host": "smtp.example.com", "port": 587, "sender": "plant@example.com", "username": "plant",
           "password_env": "SMTP_PASSWORD", "starttls": True}
    sink = ch.SmtpSink(cfg, smtp_factory=FakeSMTP, env={"SMTP_PASSWORD": "pw"})
    sink.send(ch.OutMessage(channel="email", subject="Hi", text="Body", to="a@example.com"))
    assert calls == [("connect", "smtp.example.com", 587, ch.TIMEOUT_S), ("starttls",), ("login", "plant", "pw"),
                     ("send", "a@example.com", "Hi", "plant@example.com")]
    with pytest.raises(ch.SendError):
        sink.send(ch.OutMessage(channel="email", subject="Hi", text="Body", to=None))

    class Down(FakeSMTP):
        def __init__(self, *a, **k):
            raise ConnectionRefusedError()
    with pytest.raises(ch.SendError, match="ConnectionRefusedError"):
        ch.SmtpSink(cfg, smtp_factory=Down, env={}).send(ch.OutMessage("email", "s", "t", "a@example.com"))


def test_render_text_keeps_figure_ids_and_link():
    rep = C.Report(kind="my_work", title="My work today", period="2026-12-08",
                   figures=(C.Fig("pm-due", "PM due", "PM tasks due 4", 4, "src"),), link="/my-work",
                   lines=(C.Line("Four PM tasks are due.", ("pm-due",)),), ai_status="ok", ai_label="AI wording")
    text = C.render_text(rep, "https://app.example/")
    assert "- Four PM tasks are due. [pm-due]" in text and "[pm-due] PM tasks due 4" in text
    assert text.rstrip().endswith("https://app.example/my-work")
