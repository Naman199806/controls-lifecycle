"""Approving a line's signals in groups (brief 365), on the in-memory store. Synthetic sample plant."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest

import store
from api.routes import connections as routes
from api.routes import signal_groups as groups
from connections_fake import install_fake_connections
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
TAGS = (("State", 1), ("GoodCount", 10), ("RejectCount", 0), ("FaultCode", ""))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    conns, _kpis, _incidents = install_fake_connections(monkeypatch, db)
    clock = {"now": NOW}
    monkeypatch.setattr(routes, "_now", lambda: clock["now"])
    monkeypatch.setattr(groups, "_now", lambda: clock["now"])
    known: dict[str, str] = {}
    monkeypatch.setattr(store, "known_names", SimpleNamespace(
        aliases=lambda s: SimpleNamespace(machine=lambda name, line_id=None: known.get(name))), raising=False)
    audit: list[tuple[str, str, dict]] = []
    monkeypatch.setattr(store, "audit", SimpleNamespace(
        record=lambda s, action, **kw: audit.append((action, s.user_id, {**kw["detail"], "machine_id": kw["machine_id"]}))),
        raising=False)
    client, _who = make_client(routes.router, groups.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    line = store.lines.create(s, store.plants.create(s, "Sample plant").id, "Sample line")
    ids = {n: store.machines.create(s, line.id, n).id for n in ("Filler", "Capper", "Labeler")}
    return SimpleNamespace(c=client, line=line.id, ids=ids, conns=conns, clock=clock, known=known, audit=audit, s=s)


def address(machine, tag):
    return f"ns=2;s={machine}.{tag}"


def connect(env, *spelled):
    """One OPC UA source whose tags are written ``spelled``; browsed, and the values read a while ago."""
    c = env.c
    cid = c.post("/connections", json={"line_id": str(env.line), "kind": "opcua", "endpoint_label": "Sample PLC"}).json()["id"]
    items = [{"address": address(m, t), "name": f"Line/{m}.{t}"} for m in spelled for t, _v in TAGS]
    assert c.post(f"/connections/{cid}/collector/browse", json={"ok": True, "items": items}).status_code == 200
    return cid


def read(env, cid, machine, tag, value, *, ago=10):
    env.clock["now"], now = NOW - timedelta(seconds=ago), env.clock["now"]
    r = env.c.post(f"/connections/{cid}/collector/signals", json={"items": [
        {"address": address(machine, tag), "ts": env.clock["now"].isoformat(), "value": value}],
        "sent_at": env.clock["now"].isoformat()})
    env.clock["now"] = now
    assert r.status_code == 200, r.text


def read_all(env, cid, *spelled, state=1):
    for m in spelled:
        for tag, value in TAGS:
            read(env, cid, m, tag, state if tag == "State" else value)


def plan(env):
    r = env.c.get(f"/lines/{env.line}/signal-groups")
    assert r.status_code == 200, r.text
    return r.json()


def approve(env, group, machines=None, **extra):
    items = [{"connection_id": i["connection_id"], "address": i["address"], "machine_id": i["machine_id"],
              **({"ideal_cycle_seconds": 0.5} if i["role"] == "good_count" else {}), **extra}
             for i in group["items"] if machines is None or i["machine_name"] in machines]
    return env.c.post(f"/lines/{env.line}/signal-groups/approve", json={"group_key": group["key"], "items": items})


def test_the_collector_reads_the_waiting_tags_only_while_someone_looks(env):
    cid = connect(env, "Filler")
    assert env.c.get(f"/connections/{cid}/collector/map").json()["items"] == []
    assert env.c.post(f"/lines/{env.line}/signal-groups/read").status_code == 200
    got = env.c.get(f"/connections/{cid}/collector/map").json()["items"]
    assert sorted((i["machine_id"], i["role"]) for i in got) == [
        (None, "fault_code"), (None, "good_count"), (None, "reject_count"), (None, "run_state")]
    env.clock["now"] += timedelta(minutes=31)
    assert env.c.get(f"/connections/{cid}/collector/map").json()["items"] == []


def test_four_approvals_map_three_machines_and_the_log_names_each_signal(env):
    cid = connect(env, "Filler", "Capper", "Labeler")
    read_all(env, cid, "Filler", "Capper", "Labeler")
    got = plan(env)
    assert [(g["role"], len(g["items"]), g["held"]) for g in got["groups"]] == [
        (r, 3, []) for r in ("run_state", "good_count", "reject_count", "fault_code")]
    assert got["groups"][0]["items"][0]["value"] == "1" and not got["approved"]
    assert got["groups"][0]["states"] == {"running": ["1"], "stopped": ["0"], "faulted": ["3"], "idle": ["2"]}
    for g in got["groups"]:
        assert approve(env, g).json()["signals"] == 3
    after = plan(env)
    assert not after["groups"] and len(after["approved"]) == 4 and after["connections"][0]["mapped"] == 12
    assert len(env.audit) == 12 and {a for a, _u, _d in env.audit} == {"signal.approved"}
    assert {u for _a, u, _d in env.audit} == {principal().user_id}
    assert len({(d["address"], d["role"], d["machine_id"]) for _a, _u, d in env.audit}) == 12
    saved = env.c.get(f"/connections/{cid}/map").json()["items"]
    assert [i["params"] for i in saved if i["role"] == "good_count"] == [{"ideal_cycle_seconds": 0.5}] * 3


def test_no_request_approves_more_than_one_group(env):
    cid = connect(env, "Filler", "Capper", "Labeler")
    read_all(env, cid, "Filler", "Capper", "Labeler")
    got = plan(env)
    two = [*got["groups"][0]["items"], *got["groups"][2]["items"]]
    items = [{"connection_id": i["connection_id"], "address": i["address"], "machine_id": i["machine_id"]} for i in two]
    for body in ({"items": items}, {"group_key": got["groups"][0]["key"], "items": items}):
        assert env.c.post(f"/lines/{env.line}/signal-groups/approve", json=body).status_code == 422
    assert not env.audit


def test_a_group_whose_values_disagree_is_refused_until_that_machine_is_taken_out(env):
    cid = connect(env, "Filler", "Capper", "Labeler")
    read_all(env, cid, "Capper", "Labeler", state=2)
    for tag, value in TAGS:                                        # the Filler says running, its counter stands still
        read(env, cid, "Filler", tag, value, ago=300)
    state = plan(env)["groups"][0]
    assert state["held"] == [{"machine_id": str(env.ids["Filler"]), "machine_name": "Filler", "code": "still"}]
    refused = approve(env, state)
    assert refused.status_code == 422 and "Filler" in refused.text and not env.audit
    assert approve(env, state, {"Capper", "Labeler"}).json()["signals"] == 2


def test_undo_one_machine_then_the_group(env):
    cid = connect(env, "Filler", "Capper", "Labeler")
    read_all(env, cid, "Filler", "Capper", "Labeler")
    approval = approve(env, plan(env)["groups"][0]).json()["approval_id"]
    undo = f"/lines/{env.line}/signal-groups/undo"
    assert env.c.post(undo, json={"approval_id": approval, "machine_id": str(env.ids["Capper"])}).json()["signals"] == 1
    got = plan(env)
    assert [i["machine_name"] for i in got["approved"][0]["items"]] == ["Filler", "Labeler"]
    assert [i["machine_name"] for i in got["groups"][0]["items"]] == ["Capper"]
    assert env.c.post(undo, json={"approval_id": approval}).json()["signals"] == 2
    assert not plan(env)["approved"] and env.c.post(undo, json={"approval_id": approval}).status_code == 404
    assert [a for a, _u, _d in env.audit].count("signal.approval_undone") == 3


def test_a_spelling_is_a_question_until_a_person_answers(env):
    cid = connect(env, "Filler", "Caper")
    read_all(env, cid, "Filler", "Caper")
    got = plan(env)
    assert [(q["name"], q["closest_machine_id"], len(q["items"])) for q in got["names"]] == [
        ("Caper", str(env.ids["Capper"]), 4)]
    item = got["names"][0]["items"][0]
    r = env.c.post(f"/lines/{env.line}/signal-groups/approve", json={"items": [{
        "connection_id": cid, "address": item["address"], "machine_id": str(env.ids["Capper"])}]})
    assert r.status_code == 422                                    # the name first
    env.known["Caper"] = str(env.ids["Capper"])
    after = plan(env)
    assert not after["names"] and len(after["groups"][0]["items"]) == 2


def test_one_signal_by_itself(env):
    cid = connect(env, "Filler")
    read_all(env, cid, "Filler", state=17)
    one, = plan(env)["singles"]
    assert one["why"] == [{"code": "bad_value", "data": {"value": "17"}}]
    r = env.c.post(f"/lines/{env.line}/signal-groups/approve", json={"items": [{
        "connection_id": cid, "address": one["address"], "machine_id": one["machine_id"]}]})
    assert r.status_code == 200 and r.json()["signals"] == 1


def test_another_company_sees_and_changes_nothing(env):
    cid = connect(env, "Filler")
    read_all(env, cid, "Filler")
    approval = approve(env, plan(env)["groups"][0]).json()["approval_id"]
    other, who = make_client(groups.router)
    who.current = principal(TENANT_B, USER_B)
    base = f"/lines/{env.line}/signal-groups"
    item = {"connection_id": cid, "address": address("Filler", "FaultCode"), "machine_id": str(env.ids["Filler"])}
    assert other.get(base).status_code == 404
    assert other.post(f"{base}/read").status_code == 404
    assert other.post(f"{base}/approve", json={"items": [item]}).status_code == 404
    assert other.post(f"{base}/undo", json={"approval_id": approval}).status_code == 404
