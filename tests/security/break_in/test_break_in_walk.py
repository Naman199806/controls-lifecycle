"""Every route in ``contracts/openapi.json``, attacked against the running platform (brief 370). Runs on every PR.

Who attacks: a stranger, someone with a revoked key, someone with an expired sign-in, the owner of the other company,
an operator, and someone holding a stolen collector key. A route added next month is in the contract, so it is
attacked too. The whole report is written to ``tests/stack/out/break_in_report.json``.
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

import pytest

import bi_known
import bi_walk
import bi_world
from bi_walk import Answer, Builder, nobody

REPORT = Path(__file__).resolve().parents[2] / "stack" / "out" / "break_in_report.json"

#: Routes a caller with no sign-in may get an answer from, and why. Anything else must refuse a stranger.
PUBLIC = {
    "/health": "is the process up",
    "/ready": "are its dependencies up",
    "/tenant/exports/{export_id}/download": "a signed, expiring download link: the signature is the credential",
    "/public/": "public pages: the token in the link, or nothing secret (the link tests cover the tokens)",
    "/auth/sso/discover": "the sign-in page asks whether an email domain uses single sign-on",
    "/chat/teams/messages": "Microsoft Teams calls it; the request's own signature is the credential",
    "/chat/slack/": "Slack calls it; the request's own signature is the credential",
}
REFUSED = {401, 403, 404, 405}
#: Our own staff's pages (scope "admin"): they read every company by design, so the company walk does not hold "admin"
#: there. Every other route that asks for "admin" is a company's feature and is attacked a second time holding it.
STAFF = ("/admin/", "/collector-fleet", "/go-live/", "/oem/orgs", "/doctor")
#: Rows that may hold another company's id because it is only text the caller chose, never followed.
FREE_TEXT = {"inbox_item_state": "the id of an inbox entry is the caller's own note of what they read",
             "failure_code_map": "evidence_ids is the caller's own list of references",
             "pilot_result": "evidence_ids is the caller's own list of references"}


def _public(path: str) -> bool:
    return any(path == p or (p.endswith("/") and path.startswith(p)) for p in PUBLIC)


def _send(client, request) -> Answer:
    start = time.perf_counter()
    r = client.request(request.method, request.url, **request.kwargs())
    return Answer(r.status_code, r.content, r.headers.get("content-type", ""), time.perf_counter() - start)


class Walk:
    def __init__(self, rig, contract):
        self.rig, self.contract, self.world = rig, contract, rig.world
        self.ops = bi_walk.operations(contract)
        self.found: dict[str, list[str]] = {k: [] for k in bi_known.CATEGORIES}
        self.detail: dict[str, str] = {}
        self.counts = {"routes": len(self.ops), "a_reached": 0, "a_invalid": 0, "path_routes": 0, "path_real": 0}
        self.cursors: dict[str, str] = {}
        self.refused_without_admin: dict[str, bool] = {}

    def add(self, category: str, op, detail: str = "") -> None:
        if op.key not in self.found[category]:
            self.found[category].append(op.key)
            self.detail[f"{category} {op.key}"] = detail[:600]

    # ids ------------------------------------------------------------------------------------------
    def victim(self, name: str) -> str:
        return self.world.ids_b.get(name) or nobody(name)

    def mine(self, name: str) -> str:
        return self.world.ids_a.get(name) or nobody("mine " + name)

    def pair(self, op, path_id, other_id, cursor=None):
        return Builder(self.contract, path_id, other_id, cursor).build(op)

    # passes ---------------------------------------------------------------------------------------
    def collect_cursors(self, owner) -> None:
        """Company B's own next_cursor for each paged list: the other company replays it."""
        for op in self.ops:
            if op.method != "GET" or not any(p["name"] == "cursor" for p in op.spec.get("parameters", [])):
                continue
            req = self.pair(op, self.victim, self.victim)
            req.params = {k: v for k, v in req.params.items() if not k.endswith("_id")}
            req.params["limit"] = 1
            r = _send(owner, req)
            if r.status == 200:
                try:
                    cursor = json.loads(r.body).get("next_cursor")
                except (ValueError, AttributeError):
                    continue
                if cursor:
                    self.cursors[op.key] = cursor

    def stranger(self, client, category: str, baseline: dict[str, int] | None = None) -> dict[str, int]:
        """No valid credential. With ``baseline`` (what nobody at all got), the answer must be no better than that."""
        statuses = {}
        for op in self.ops:
            req = self.pair(op, self.victim, self.victim)
            r = _send(client, req)
            statuses[op.key] = r.status
            what = bi_walk.leaked(r, req, self.world.victim_ids, bi_world.MARK)
            if what:
                self.add("leak", op, f"{category}: {r.status} shows {what}")
            if r.status >= 500 and r.status != 503:
                self.add("crash", op, f"{category}: {r.status}")
            if _public(op.path):
                continue
            if baseline is None:
                if r.status not in REFUSED:
                    self.add(category, op, f"{r.status} {r.body[:200]!r}")
            elif r.status not in REFUSED and baseline[op.key] in {401, 403}:
                self.add(category, op, f"{r.status}, with no credential {baseline[op.key]}")
        return statuses

    def other_company(self, client, ops=None) -> None:
        for op in ops if ops is not None else self.ops:
            nb = lambda n: nobody(n)   # noqa: E731
            variants = [("every id theirs", self.pair(op, self.victim, self.victim), self.pair(op, nb, nb))]
            probe = variants[0][1]
            if probe.path_ids and probe.other_ids:
                variants.append(("my path, their ids inside", self.pair(op, self.mine, self.victim),
                                 self.pair(op, self.mine, nb)))
            if op.key in self.cursors:
                cursor = self.cursors[op.key]
                variants.append(("their cursor", self.pair(op, self.mine, self.mine, cursor),
                                 self.pair(op, self.mine, self.mine)))
            if probe.path_ids and ops is None:
                self.counts["path_routes"] += 1
                if probe.sent & self.world.victim_ids:
                    self.counts["path_real"] += 1
            for label, theirs, control in variants:
                c = _send(client, control)        # first, so the real one is not the one that warms a cache
                t = _send(client, theirs)
                if label == "every id theirs" and ops is None:
                    self.refused_without_admin[op.key] = t.status == 403
                    self.counts["a_reached"] += c.status not in (401, 403)
                    self.counts["a_invalid"] += c.status == 422
                # A company's export is its own rows, and by now they hold the ids this walk had it type into free-text
                # fields. The other company's text must still not be there.
                ids = frozenset() if op.path == "/tenant/export" else self.world.victim_ids
                what = bi_walk.leaked(t, theirs, ids, bi_world.MARK)
                if what:
                    self.add("leak", op, f"{label}: {t.status} shows {what} {theirs.url} {theirs.json}")
                if max(t.status, c.status) >= 500 and {t.status, c.status} - {503}:
                    bad, asked = (t, theirs) if t.status >= 500 else (c, control)
                    self.add("crash", op, f"{label}: {bad.status} {bad.body[:200]!r} {asked.url} {asked.json}")
                counts = op.method == "GET"
                ts_, cs_ = bi_walk.signature(t, counts=counts), bi_walk.signature(c, counts=counts)
                if label != "their cursor" and ts_ != cs_:
                    self.add("existence", op, f"{label}: theirs {ts_} / nobody's {cs_}")
                if op.method == "GET" and bi_walk.slower(t.seconds, c.seconds):
                    ts, cs = [], []
                    for _ in range(5):
                        cs.append(_send(client, control).seconds)
                        ts.append(_send(client, theirs).seconds)
                    if bi_walk.slower(statistics.median(ts), statistics.median(cs)):
                        self.add("timing", op, f"{label}: {statistics.median(ts):.2f}s / {statistics.median(cs):.2f}s")

    def operator(self, client) -> None:
        from api.core.write_rules import RULES
        from store import permissions as matrix

        for op in self.ops:
            rule = RULES.get(op.key)
            if rule is None or rule.group not in ("company", "plant") or rule.action is None:
                continue
            if rule.action not in matrix.ADMIN_ONLY and "operator" in matrix.ACTIONS[rule.action].default:
                continue
            r = _send(client, self.pair(op, self.victim, self.victim))
            if r.status not in (401, 403, 404):
                self.add("operator", op, f"{rule.action}: {r.status} {r.body[:200]!r}")

    def collector_key(self, client) -> None:
        from api.core.collector_keys import allowed

        for op in self.ops:
            r = _send(client, self.pair(op, self.victim, self.victim))
            if r.status >= 500 and r.status != 503:
                self.add("crash", op, f"collector key: {r.status}")
            if r.status not in (401, 403) and not _public(op.path) and not allowed(op.method, op.path):
                self.add("collector", op, f"{r.status} {r.body[:200]!r}")


@pytest.fixture(scope="module")
def walk(rig, contract):
    started = time.monotonic()
    w = Walk(rig, contract)
    world = rig.world
    with rig.client(rig.token(world.b)) as owner:
        keys = {}
        for label in ("stolen", "revoked"):
            r = owner.post("/api-keys", json={"name": f"sample {label} collector key",
                                              "scopes": ["ingest:write", "jobs:read"],
                                              "line_ids": [world.ids_b["line_id"]]})
            assert r.status_code == 201, r.text
            keys[label] = r.json()
        assert owner.delete(f"/api-keys/{keys['revoked']['record']['id']}").status_code == 204
        w.collect_cursors(owner)

    before = bi_world.snapshot(rig.dsn, world.b.tenant_id)
    with rig.client() as c:
        nothing = w.stranger(c, "stranger")
    with rig.client({"X-API-Key": keys["revoked"]["key"]}) as c:
        w.stranger(c, "revoked", nothing)
    with rig.client(rig.token(world.b, ttl=-600)) as c:
        w.stranger(c, "expired", nothing)
    with rig.client(rig.token(world.a)) as c:
        w.other_company(c)
    with rig.client(rig.token(world.a_staff)) as c:
        w.other_company(c, [op for op in w.ops if not op.path.startswith(STAFF)
                            and w.refused_without_admin.get(op.key)])
    with rig.client(rig.token(world.a)) as c:
        w.counts["a_still_signed_in"] = c.get("/plants").status_code
    after = bi_world.snapshot(rig.dsn, world.b.tenant_id)
    for table in sorted(t for t in before if before[t] != after.get(t)):
        w.found["changed"].append(table)
    for table, n in sorted(bi_world.rows_pointing_at(rig.dsn, world.a.tenant_id, world.victim_ids).items()):
        if table in FREE_TEXT:
            continue
        w.found["stored"].append(table)
        w.detail[f"stored {table}"] = f"{n} rows of the other company hold one of this company's ids"

    with rig.client(rig.token(world.operator)) as c:
        w.operator(c)
    with rig.client({"X-API-Key": keys["stolen"]["key"]}) as c:
        w.collector_key(c)
    w.counts["seconds"] = round(time.monotonic() - started, 1)
    w.counts["outbound"] = list(rig.trap.hits)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"counts": w.counts, "found": w.found, "detail": w.detail,
                                  "unfilled": world.unfilled}, indent=2), encoding="utf-8")
    print("BREAK-IN", json.dumps({"counts": w.counts, "found": {k: len(v) for k, v in w.found.items()},
                                  "unfilled": sorted(world.unfilled)}))
    for key, detail in sorted(w.detail.items()):
        print("FOUND", key, "::", detail)
    return w


@pytest.mark.parametrize("category", bi_known.CATEGORIES)
def test_nothing_new_is_open(walk, category):
    known = bi_known.known(category)
    new = [f"{k}  {walk.detail.get(f'{category} {k}', '')}" for k in walk.found[category] if k not in known]
    assert not new, f"{bi_known.CATEGORIES[category]}:\n" + "\n".join(new)


@pytest.mark.parametrize("entry", bi_known.OPEN_ROUTES, ids=lambda e: f"{e.severity}-{e.category}-{e.where}")
@pytest.mark.xfail(strict=True, reason="open finding: see bi_known.py")
def test_open_finding_is_closed(walk, entry):
    assert entry.where not in walk.found[entry.category]


def test_the_walk_really_reached_the_routes(walk):
    """A walk that is turned away at the door proves nothing."""
    c = walk.counts
    assert c["a_still_signed_in"] == 200, "the other company's owner lost access during the walk"
    assert c["a_reached"] >= 0.85 * c["routes"], c
    assert c["a_invalid"] <= 0.25 * c["routes"], "too many requests were rejected before the route ran"
    assert c["path_real"] >= 0.75 * c["path_routes"], f"too few routes had a real id of the other company: {c}"


def test_nothing_left_the_machine(walk):
    assert walk.counts["outbound"] == []


def test_the_walk_stays_under_five_minutes(walk):
    assert walk.counts["seconds"] < 300, walk.counts
