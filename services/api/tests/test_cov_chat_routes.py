"""Coverage for api.routes.chat (brief 267): request verification, the Slack and Teams senders (urlopen replaced, no
network), the usage log and the link helper. Real RSA tokens for the Bot Framework check; no secrets are real."""
from __future__ import annotations

import io
import json
import time
from types import SimpleNamespace

import pytest

from api.routes import chat as routes


def _settings(monkeypatch, **kw):
    s = routes.ChatSettings(_env_file=None, **kw)
    monkeypatch.setattr(routes, "get_chat_settings", lambda: s)
    return s


# ---- Slack ------------------------------------------------------------------------------------------------------

def test_slack_signature_roundtrip_and_every_refusal():
    body = b'{"type":"event_callback"}'
    ts = str(int(time.time()))
    sig = routes.slack_signature("secret", ts, body)
    assert routes.verify_slack("secret", ts, sig, body) is True
    assert routes.verify_slack("other", ts, sig, body) is False                        # wrong secret
    assert routes.verify_slack("secret", ts, sig, body + b" ") is False                # body changed
    assert routes.verify_slack("", ts, sig, body) is False                            # no secret configured
    assert routes.verify_slack("secret", None, sig, body) is False
    assert routes.verify_slack("secret", ts, None, body) is False
    assert routes.verify_slack("secret", "12ab", sig, body) is False                  # not a timestamp
    old = str(int(time.time()) - 3600)
    assert routes.verify_slack("secret", old, routes.slack_signature("secret", old, body), body) is False
    assert routes.verify_slack("secret", old, routes.slack_signature("secret", old, body), body,
                               now=float(old) + 10) is True


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _urlopen(monkeypatch, payloads):
    seen = []

    def fake(req, timeout=None):
        seen.append(req)
        p = payloads.pop(0)
        if isinstance(p, Exception):
            raise p
        return _Resp(json.dumps(p).encode())

    monkeypatch.setattr(routes.urllib.request, "urlopen", fake)
    return seen


def test_slack_user_name_and_reply(monkeypatch):
    sender = routes.HttpChatSender(_settings(monkeypatch))
    seen = _urlopen(monkeypatch, [{"user": {"profile": {"display_name": "", "real_name": "Dana O"}}},
                                  {"user": {"profile": {"display_name": "dana"}}}, {"user": {}},
                                  {"ok": True, "ts": "1.2"}, {"ok": False, "error": "channel_not_found"}])
    assert sender.slack_user_name("xoxb-fake", "U1") == "Dana O"
    assert sender.slack_user_name("xoxb-fake", "U1") == "dana"
    assert sender.slack_user_name("xoxb-fake", "U1") is None
    assert seen[0].full_url.startswith("https://slack.com/api/users.info?user=U1")
    assert seen[0].headers["Authorization"] == "Bearer xoxb-fake"
    assert sender.slack_reply("xoxb-fake", "C1", "9.9", "hello") == "1.2"
    sent = json.loads(seen[3].data)
    assert sent == {"channel": "C1", "thread_ts": "9.9", "text": "hello", "unfurl_links": False, "unfurl_media": False}
    with pytest.raises(RuntimeError, match="channel_not_found"):
        sender.slack_reply("xoxb-fake", "C1", "9.9", "hello")


def test_teams_reply_gets_a_token_once_and_reuses_it(monkeypatch):
    sender = routes.HttpChatSender(_settings(monkeypatch, TEAMS_APP_ID="app", TEAMS_APP_PASSWORD="pw", TEAMS_APP_TENANT="t1"))
    seen = _urlopen(monkeypatch, [{"access_token": "tok-1", "expires_in": 3600}, {"id": "a1"}, {"id": "a2"}])
    assert sender.teams_reply("https://smba.trafficmanager.net/emea/", "conv/1", "m1", "hi") == "a1"
    assert sender.teams_reply("https://smba.trafficmanager.net/emea/", "conv/1", "m1", "again") == "a2"
    assert len(seen) == 3                                           # one token request, two replies
    assert "login.microsoftonline.com/t1/" in seen[0].full_url
    assert seen[1].headers["Authorization"] == "Bearer tok-1"
    assert "conv%2F1" in seen[1].full_url
    assert json.loads(seen[1].data)["replyToId"] == "m1"


def test_http_sender_is_cached_and_overridable(monkeypatch):
    routes._http_sender.cache_clear()
    monkeypatch.setattr(routes, "get_chat_settings", lambda: routes.ChatSettings(_env_file=None))
    assert routes.get_chat_sender() is routes.get_chat_sender()
    routes._http_sender.cache_clear()


# ---- Teams ------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rsa():
    from cryptography.hazmat.primitives.asymmetric import rsa as _rsa

    return _rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(rsa, **over):
    import jwt

    claims = {"iss": routes.BOTFRAMEWORK_ISSUER, "aud": "app-id", "exp": int(time.time()) + 600,
              "serviceUrl": "https://smba.trafficmanager.net/emea/", **over}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, rsa, algorithm="RS256")


def test_teams_token_check(rsa):
    act = {"serviceUrl": "https://smba.trafficmanager.net/emea/"}
    keys = lambda token: rsa.public_key()                                      # noqa: E731
    ok = f"Bearer {_token(rsa)}"
    assert routes.verify_teams(ok, act, app_id="app-id", keys=keys) is True
    assert routes.verify_teams(ok, act, app_id="", keys=keys) is False                         # no app configured
    assert routes.verify_teams(None, act, app_id="app-id", keys=keys) is False
    assert routes.verify_teams("Basic abc", act, app_id="app-id", keys=keys) is False
    assert routes.verify_teams(ok, act, app_id="someone-else", keys=keys) is False              # wrong audience
    assert routes.verify_teams(f"Bearer {_token(rsa, iss='https://evil.test')}", act, app_id="app-id", keys=keys) is False
    assert routes.verify_teams(f"Bearer {_token(rsa, exp=int(time.time()) - 4000)}", act, app_id="app-id", keys=keys) is False
    assert routes.verify_teams(f"Bearer {_token(rsa, serviceUrl=None)}", act, app_id="app-id", keys=keys) is False
    assert routes.verify_teams(ok, {"serviceUrl": "https://other.test/"}, app_id="app-id", keys=keys) is False
    assert routes.verify_teams("Bearer garbage", act, app_id="app-id", keys=keys) is False

    def broken(token):
        raise RuntimeError("keys unreachable")

    assert routes.verify_teams(ok, act, app_id="app-id", keys=broken) is False
    assert routes.get_teams_keys() is routes._default_keys


def test_service_url_allow_list():
    assert routes.safe_service_url("https://smba.trafficmanager.net/emea") == "https://smba.trafficmanager.net/emea/"
    assert routes.safe_service_url("https://x.botframework.com/a/") == "https://x.botframework.com/a/"
    assert routes.safe_service_url("https://smba.infra.gcc.teams.microsoft.com/x") is not None
    for bad in ("http://smba.trafficmanager.net/", "https://evil.test/", "https://smba.trafficmanager.net.evil.test/",
                "ftp://x.botframework.com/", 12, None, ""):
        assert routes.safe_service_url(bad) is None, bad


# ---- links, usage, queue switch ----------------------------------------------------------------------------------

def test_link_needs_a_base_url_and_adds_the_fault(monkeypatch):
    _settings(monkeypatch)
    assert routes._link("m1", "F214") is None
    _settings(monkeypatch, CHAT_WEB_BASE_URL="https://app.example.test/")
    assert routes._link("m1", None) == "https://app.example.test/machines/m1"
    assert routes._link("m1", "F 214") == "https://app.example.test/machines/m1?fault=F+214"


def test_usage_log_skips_empty_and_never_raises(monkeypatch):
    usage = SimpleNamespace(input_tokens=0, output_tokens=0)
    routes._log_usage("t", "chat_answer", None, SimpleNamespace(input_tokens=5, output_tokens=5))   # no model
    routes._log_usage("t", "chat_answer", "fake", usage)                                              # no tokens
    monkeypatch.setattr(routes, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("no database")))
    routes._log_usage("t", "chat_answer", "fake", SimpleNamespace(input_tokens=5, output_tokens=5))   # logged, not raised


def test_queue_switch_follows_settings_and_registered_kinds(monkeypatch):
    import jobqueue.client as jc

    _settings(monkeypatch, CHAT_ANSWER_QUEUE=False)
    assert routes._queue_on() is False
    _settings(monkeypatch, CHAT_ANSWER_QUEUE=True)
    monkeypatch.setattr(jc, "KINDS", {routes.CHAT_JOB_KIND: object()})
    assert routes._queue_on() is True
    monkeypatch.setattr(jc, "KINDS", {})
    assert routes._queue_on() is False


def test_rate_limit_allows_when_disabled_and_blocks_when_spent(monkeypatch):
    grant = SimpleNamespace(install_id="inst-rl")
    _settings(monkeypatch, CHAT_ASKS_PER_MIN=0)
    assert routes._allowed(grant, "slack") is True
    _settings(monkeypatch, CHAT_ASKS_PER_MIN=1)
    routes._bucket.cache_clear()
    assert routes._allowed(grant, "slack") is True
    assert routes._allowed(grant, "slack") is False
    routes._bucket.cache_clear()
