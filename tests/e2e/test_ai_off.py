"""E2E (brief 321): switch AI off, call every AI route and worker job, and the model is never called.

The real app, real Postgres and the real ``get_llm``: only the provider client underneath it is a fake, so every route
and job goes through the same guard production uses. The route list is read from the app itself, so a new AI route
fails this test until it is listed here. Synthetic sample data only. No network.
"""
from __future__ import annotations

import os
import re
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
for extra in ("services/api/tests", "packages/parser/tests/documents"):
    sys.path.insert(0, str(ROOT / extra))

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused
ASSETS = (ROOT / "packages" / "parser" / "tests" / "fixtures" / "assets_maximo.csv").read_bytes()  # synthetic
STOPS = b"Zork,Qux,Blip\nSample press,12,jam\nSample press,7,sensor\n"


@pytest.fixture(scope="module")
def engine():
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


class Recorder:
    """Stands where the provider client would be. Answers nothing useful; remembers that it was asked."""

    def __init__(self):
        self.calls: list = []

    def complete(self, messages, **kw):
        from ai.core.llm import LLMResponse, Usage

        self.calls.append(messages)
        return LLMResponse(text="{}", usage=Usage(1, 1), model="fake")


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from api.core.auth import Authenticator, AuthConfig, Principal, get_authenticator
    from api.main import create_app
    from jobqueue import LocalDocumentStore, set_dispatcher
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, local

    url = os.environ["STORE_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url if "+psycopg" in url else url.replace("postgresql://", "postgresql+psycopg://"))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    model = Recorder()
    monkeypatch.setattr("ai.core.config._build", lambda provider: model)

    tid, owner, member = None, uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values ('Sample Foods') returning id")).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # a company that turned AI on (new ones start off, 0323)
        for uid, role in ((owner, "owner"), (member, "member")):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})

    scopes = frozenset({"plant:read", "plant:write", "ingest:write", "ai:use", "review:read", "review:write",
                        "jobs:read", "inventory:write", "rules:read", "admin"})
    who = {"current": Principal("user", str(owner), str(tid), scopes)}

    class Fixed(Authenticator):
        def authenticate(self, request):
            return who["current"]

    set_store(MemoryJobStore())
    deps.configure(documents=LocalDocumentStore(tmp_path))
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Fixed(AuthConfig(app_env="prod"))
    set_dispatcher(local.run_inline)
    client = TestClient(app, raise_server_exceptions=False)
    yield {"app": app, "c": client, "model": model, "who": who, "tid": str(tid), "owner": str(owner),
           "member": str(member), "scopes": scopes, "engine": lambda: engine}
    deps.configure()
    set_dispatcher(None)
    set_store(None)


def _ai_routes(app) -> dict:
    """Every route whose dependencies can hand out a model client, or that asks for ai:use."""
    from inventory_files import flat_routes

    def walk(d):
        yield d
        for sub in d.dependencies:
            yield from walk(sub)

    out = {}
    for route in flat_routes(app.routes):
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        deps_, scopes = [], []
        for d in walk(dependant):
            name = getattr(d.call, "__name__", "")
            if re.search("llm|chat_backend", name):
                deps_.append(d.call)
            if name == "dependency" and d.call.__closure__:
                scopes += [c.cell_contents for c in d.call.__closure__ if isinstance(c.cell_contents, str)]
        if deps_ or "ai:use" in scopes:
            for method in route.methods - {"HEAD"}:
                out[f"{method} {route.path}"] = deps_
    return out


#: Routes that reach a model only through a queued job (no model dependency on the route itself).
JOB_ROUTES = ("POST /jobs/nameplate", "POST /machines/{machine_id}/manuals",
              "POST /machines/{machine_id}/fault-codes/manuals", "POST /machines/{machine_id}/fault-codes/extract",
              "POST /integrations/{integration_id}/sync")


def _seed(c) -> dict:
    """A small sample plant, made through the API."""
    def made(r):
        assert r.status_code == 201, r.text
        return r.json()["id"]

    ids = {}
    ids["plant_id"] = made(c.post("/plants", json={"name": "Sample plant"}))
    ids["line_id"] = made(c.post(f"/plants/{ids['plant_id']}/lines", json={"name": "Sample line"}))
    ids["machine_id"] = made(c.post(f"/lines/{ids['line_id']}/machines", json={"name": "Sample press"}))
    ids["incident_id"] = made(c.post("/incidents", json={"title": "Sample press stopped",
                                                         "machine_id": ids["machine_id"], "fault_code": "F214"}))
    return ids


def _requests(ids: dict) -> dict:
    """route -> keyword arguments for the test client."""
    from fault_pdfs import sp200_fault_manual
    from manual_pdfs import servo_press_manual

    pdf = ("sample-manual.pdf", servo_press_manual(), "application/pdf")
    faults = ("sample-faults.pdf", sp200_fault_manual(), "application/pdf")
    nothing: dict = {"json": {}}
    bodies = {
        "POST /copilot/ask": {"json": {"question": "Which devices have no spare?", "devices": []}},
        "POST /nameplate": {"files": {"file": ("sample.png", PNG, "image/png")}},
        "POST /jobs/nameplate": {"files": {"file": ("sample.png", PNG, "image/png")}},
        "POST /cad/suggest": {"json": {"request": "bracket for an M18 prox sensor, 40 mm standoff"}},
        "POST /selection/requirement": {"json": {"text": "a sensor that sees clear bottles at 100 mm"}},
        "POST /assets/import": {"files": {"file": ("sample-assets.csv", ASSETS, "text/csv")}},
        "POST /lines/{line_id}/table-import/preview": {"files": {"file": ("sample.csv", STOPS, "text/csv")},
                                                       "data": {"target": "stops"}},
        "POST /machines/{machine_id}/manuals": {"files": {"file": pdf}},
        "POST /machines/{machine_id}/fault-codes/manuals": {"files": {"file": faults}},
        "POST /machines/{machine_id}/fault-codes/extract": {"json": {"document_id": str(uuid.uuid4())}},
        "POST /machines/{machine_id}/troubleshoot": {"json": {"question": "why does the press stop?"}},
        "POST /lines/{line_id}/ask": {"json": {"question": "why was the sample line down last week?"}},
        "POST /lines/{line_id}/voice": {"json": {"text": "the thing over there is making a funny noise again"}},
        "POST /incidents/{incident_id}/summary/generate": nothing,
        "POST /incidents/{incident_id}/status": {"json": {"status": "resolved", "resolution": "sample reset"}},
        "POST /incidents/{incident_id}/job-summary/draft": nothing,
        "POST /incidents/{incident_id}/reports": {"json": {"kind": "8d", "draft": True}},
        "POST /incidents/{incident_id}/sops": {"json": {"kind": "one_point", "draft": True}},
    }
    return bodies


def _call(c, key: str, ids: dict, bodies: dict):
    method, path = key.split(" ", 1)
    url = re.sub(r"\{(\w+)\}", lambda m: ids.get(m.group(1), str(uuid.uuid4())), path)
    return c.request(method, url, **bodies.get(key, {"json": {}}))


def _sweep(w, ids) -> tuple[dict, dict]:
    """Call every AI route once. Returns ({route: status}, {route: model calls it made})."""
    bodies = _requests(ids)
    keys = sorted(set(_ai_routes(w["app"])) | set(JOB_ROUTES), key=lambda k: (k.endswith("/status"), k))
    statuses, reached = {}, {}
    for key in keys:
        if key.startswith("POST /chat/"):
            continue                                    # signed by Slack / Teams: their own test, at the end
        before = len(w["model"].calls)
        r = _call(w["c"], key, ids, bodies)
        statuses[key], reached[key] = r.status_code, len(w["model"].calls) - before
    return statuses, reached


#: With AI on, these reach the model with the sample plant above. Proof that the sweep's requests are real ones.
REACHES_WHEN_ON = {
    "POST /copilot/ask", "POST /nameplate", "POST /jobs/nameplate", "POST /cad/suggest",
    "POST /selection/requirement", "POST /assets/import", "POST /lines/{line_id}/table-import/preview",
    "POST /machines/{machine_id}/manuals", "POST /machines/{machine_id}/fault-codes/manuals",
}


def test_ai_off_nothing_reaches_the_model_and_rules_still_work(world):
    c, model = world["c"], world["model"]
    ids = _seed(c)
    assert c.get("/settings/ai").json()["ai_off"] is False

    _, reached = _sweep(world, ids)
    missing = sorted(k for k in REACHES_WHEN_ON if not reached.get(k))
    assert missing == [], f"these requests should reach the model while AI is on: {missing}"

    off = c.put("/settings/ai", json={"ai_off": True})
    assert off.status_code == 200 and off.json()["ai_off"] is True and off.json()["updated_by"] == world["owner"]
    model.calls.clear()
    ids = _seed(c)                                      # fresh records, so no cached or stored answer stands in
    statuses, reached = _sweep(world, ids)
    assert model.calls == [] and set(reached.values()) == {0}, {k: v for k, v in reached.items() if v}
    # (the founder pipeline is Racklore's own sales list, not company data: it needs the platform database setting)
    assert [k for k, s in statuses.items() if s >= 500 and "/admin/pipeline/" not in k] == [], statuses

    for key in ("POST /copilot/ask", "POST /nameplate", "POST /jobs/nameplate"):
        r = _call(c, key, ids, _requests(ids))
        assert r.status_code == 403 and r.json()["error"]["code"] == "AI_OFF", (key, r.text)
        assert "AI is off" in r.json()["detail"]

    # rules-based results keep working
    imp = c.post("/assets/import", files={"file": ("more.csv", ASSETS.replace(b"CMP-", b"NEW-"), "text/csv")})
    assert imp.status_code == 200 and imp.json()["ai_status"] == "not_configured"
    from manual_pdfs import servo_press_manual

    job = c.post(f"/machines/{_seed(c)['machine_id']}/manuals",              # a machine with no manual yet
                 files={"file": ("m.pdf", servo_press_manual(), "application/pdf")}).json()
    done = c.get(f"/jobs/{job['job_id']}").json()
    assert done["state"] == "succeeded" and done["result"]["ai_status"] == "ai_off", done
    assert done["result"]["rule_rows"] >= 1, done["result"]
    assert model.calls == []

    actions = [e["action"] for e in c.get("/audit", params={"action": "ai_switch."}).json()["items"]]
    assert actions == ["ai_switch.turned_off"]
    assert c.put("/settings/ai", json={"ai_off": False}).json()["ai_off"] is False
    actions = [e["action"] for e in c.get("/audit", params={"action": "ai_switch."}).json()["items"]]
    assert actions == ["ai_switch.turned_on", "ai_switch.turned_off"]


def test_every_model_dependency_refuses_an_off_company(world):
    """Structural: whatever a route does, its dependency cannot hand it a client that sends."""
    from ai.core import switch
    from fastapi import HTTPException

    assert world["c"].put("/settings/ai", json={"ai_off": True}).status_code == 200
    seen = {dep for deps_ in _ai_routes(world["app"]).values() for dep in deps_}
    assert len(seen) >= 20
    with switch.company(world["tid"]):
        for dep in seen:
            if dep.__name__ in ("optional_llm", "get_chat_llm", "get_chat_backend"):
                continue                                # thin wrappers over the dependencies checked here
            try:
                got = dep()
            except HTTPException as e:
                assert e.status_code == 403, dep.__name__
            else:
                assert got is None, f"{dep.__name__} handed out a client"
    assert world["model"].calls == []


def test_without_ai_use_the_same_routes_send_nothing(world):
    """The per-person gate: asset clean-up, the manual readers and every other AI route check ai:use."""
    from api.core.auth import Principal

    c, model = world["c"], world["model"]
    ids = _seed(c)
    world["who"]["current"] = Principal("user", world["owner"], world["tid"], world["scopes"] - {"ai:use", "admin"})
    _, reached = _sweep(world, ids)
    assert model.calls == [], {k: v for k, v in reached.items() if v}


def test_a_new_company_starts_with_ai_off(world, engine):
    """Brief 323: however a company is created it starts off; the sample sandbox starts on."""
    from ai.core import switch
    from ai.core.config import get_llm
    from store import ai_switch, sandbox, service_session, tenants

    owner = world["owner"]
    with service_session(engine) as s:
        made = tenants.create(s, "Sample new company", owner).id
        demo = sandbox.create(s).tenant_id
        assert ai_switch.is_off(s, made) is True and ai_switch.is_off(s, demo) is False
    with switch.company(str(made)), pytest.raises(switch.AiOffError):
        get_llm()
    assert world["model"].calls == []


def test_only_an_admin_turns_it_off_or_on(world):
    from api.core.auth import Principal

    world["who"]["current"] = Principal("user", world["member"], world["tid"], world["scopes"] - {"admin"})
    assert world["c"].put("/settings/ai", json={"ai_off": True}).status_code == 403
    assert world["c"].get("/settings/ai").json()["ai_off"] is False
    world["who"]["current"] = Principal("service", world["owner"], world["tid"], world["scopes"])
    assert world["c"].put("/settings/ai", json={"ai_off": True}).status_code == 403


def test_one_company_off_leaves_another_on(world, engine):
    from ai.core import switch
    from ai.core.config import get_llm
    from ai.core.llm import Message

    assert world["c"].put("/settings/ai", json={"ai_off": True}).status_code == 200
    with engine.begin() as conn:
        other = conn.execute(text("insert into tenant (name) values ('Other sample') returning id")).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": other})  # a company that turned AI on (new ones start off, 0323)
    with switch.company(str(other)):
        get_llm().complete([Message("user", "x")])
    with switch.company(world["tid"]), pytest.raises(switch.AiOffError):
        get_llm()
    assert len(world["model"].calls) == 1


def test_a_slack_question_is_answered_without_the_model_when_off(world, monkeypatch):
    """Chat requests are signed by Slack rather than by a signed-in person, so the company comes from the install."""
    import json

    import test_chat_routes as chat_fixtures
    from api.routes import chat

    monkeypatch.setenv("SLACK_SIGNING_SECRET", chat_fixtures.SECRET)
    monkeypatch.setenv("CHAT_SLACK_TOKEN_ACME", "sample-token")
    monkeypatch.setattr(chat, "get_engine", world["engine"])
    chat.get_chat_settings.cache_clear()
    chat._bucket.cache_clear()
    sender = chat_fixtures.Sender()
    world["app"].dependency_overrides[chat.get_chat_sender] = lambda: sender
    c, model = world["c"], world["model"]
    line_id = _seed(c)["line_id"]
    assert c.post(f"/lines/{line_id}/machines", json={"name": "Robot 4"}).status_code == 201
    team = f"T{uuid.uuid4().hex[:10].upper()}"
    inst = c.post("/chat/installs", json={"platform": "slack", "workspace_id": team, "workspace_name": "Sample",
                                          "secret_ref": "env:CHAT_SLACK_TOKEN_ACME"})
    assert inst.status_code == 201, inst.text
    assert c.post(f"/chat/installs/{inst.json()['id']}/channels",
                  json={"channel_id": "C0LINE0004", "line_id": line_id, "name": "#sample"}).status_code == 200

    def ask(event_id: str) -> int:
        d = json.loads(chat_fixtures.raw("slack_app_mention.json"))
        d["team_id"], d["event_id"] = team, event_id
        body = json.dumps(d).encode()
        before = len(model.calls)
        assert c.post("/chat/slack/events", content=body, headers=chat_fixtures.signed(body)).status_code == 200
        return len(model.calls) - before

    assert ask("Ev-sample-on") > 0
    assert c.put("/settings/ai", json={"ai_off": True}).status_code == 200
    assert ask("Ev-sample-off") == 0
    assert len(sender.replies) == 2                      # the rules and the records still answer
