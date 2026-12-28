"""Brief 363: what one backlog batch costs on the real API and Postgres, on a SIMULATED plant.

    python tests/rehearsal/catch_up.py --database-url postgresql://postgres:postgres@172.17.0.2:5432/postgres \
        --machines 60 --out out/catch_up

A collector that was offline sends batches of 5,000 values, oldest first, beside its live values. This sends batches as
they would be at the start of the backlog, a day into it and a week into it (the earlier values are written straight
into the table, the shape the API would have left), times each part of the server's work, and says what a day and a
week would take at that cost. The API runs as its own program (`catch_up_server.py`), optionally held to a small box
with `--server-prefix`.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "stack"))

from fake_auth import sign_hs256  # noqa: E402  (needs the path edit above)
from stack import _psycopg_dsn, _sqlalchemy_url, migrate  # noqa: E402

BATCH = 5_000
ROLES = (("run_state", "State"), ("good_count", "GoodCount"), ("reject_count", "RejectCount"),
         ("fault_code", "FaultCode"), ("speed", "Speed"))
PHASES = ("insert", "window", "read", "rules", "write", "commit")


def lines_for(machines: int) -> int:
    """One connection (and line) per 15 machines: a 60-machine plant has four."""
    return max(1, round(machines / 15))


def name(line: int, m: int) -> str:
    return f"ns=2;s=Line{line + 1}.Machine{m:02d}"


def values(line: int, machines: int, origin: datetime, from_s: int = 0) -> Iterator[tuple[str, datetime, Any]]:
    """One connection's values from `from_s` seconds after `origin`, oldest first; the same every time."""
    mine = [m for m in range(machines) if m % lines_for(machines) == line]
    s = from_s
    while True:
        for m in mine:
            n = name(line, m)
            ts = origin + timedelta(seconds=s, microseconds=(s * 7919 + m * 104729) % 200_000)
            yield f"{n}.GoodCount", ts, s + 1
            if s % 10 == m % 10:
                yield f"{n}.RejectCount", ts, s // 10 + 1
            if s % 600 == m:
                state = (1, 1, 1, 2, 3)[(s // 600 + m) % 5]
                yield f"{n}.State", ts, state
                yield f"{n}.FaultCode", ts, f"F{(s // 600 + m) % 30:02d}" if state == 3 else ""
            yield f"{n}.Speed", ts, 400 + ((s * 37 + m * 11) % 997) / 50
        s += 1


def batches(line: int, machines: int, origin: datetime, from_s: int, size: int = BATCH) -> Iterator[list[dict]]:
    out: list[dict] = []
    for address, ts, value in values(line, machines, origin, from_s):
        out.append({"address": address, "ts": ts.isoformat(), "value": value})
        if len(out) == size:
            yield out
            out = []


def per_second(machines: int) -> float:
    """Values one connection makes a second."""
    share = machines / lines_for(machines)
    return share * (1 + 0.1 + 2 / 600 + 1)


# ---- setting up ---------------------------------------------------------------------------------

def token(secret: str, tenant: str, user: str) -> str:
    now = int(time.time())
    return sign_hs256({"sub": user, "aud": "authenticated", "role": "authenticated", "iat": now, "exp": now + 86_400,
                       "email": "sample.owner@example.com",
                       "app_metadata": {"tenant_id": tenant, "scopes": ["plant:read", "plant:write", "ingest:write"]}},
                      secret)


def company(url: str, label: str) -> tuple[str, str]:
    import psycopg

    user = str(uuid.uuid4())
    with psycopg.connect(_psycopg_dsn(url)) as db:
        tenant = str(db.execute("insert into tenant (name) values (%s) returning id", (f"{label} (sample)",)).fetchone()[0])
        db.execute("insert into auth.users (id) values (%s)", (user,))
        db.execute("insert into tenant_member (tenant_id, user_id, role) values (%s, %s, 'owner')", (tenant, user))
    return tenant, user


def plant(url: str, api: httpx.Client, tenant: str, user: str, machines: int) -> list[dict]:
    """Lines, machines and one connection per line, mapped and turned on through the API."""
    from store import lines, machines as machine_repo, make_engine, plants, tenant_session

    engine = make_engine(_sqlalchemy_url(url))
    out = []
    try:
        with tenant_session(engine, tenant, user) as s:
            site = plants.create(s, "Sample plant")
            for line in range(lines_for(machines)):
                ln = lines.create(s, site.id, f"Sample line {line + 1}")
                ids = {m: str(machine_repo.create(s, ln.id, f"Machine{m:02d}").id)
                       for m in range(machines) if m % lines_for(machines) == line}
                out.append({"line": line, "line_id": str(ln.id), "machines": ids})
    finally:
        engine.dispose()
    for c in out:
        r = api.post("/connections", json={"line_id": c["line_id"], "kind": "opcua", "endpoint_label": "sample"})
        r.raise_for_status()
        c["id"] = r.json()["id"]
        items = [{"address": f"{name(c['line'], m)}.{tag}", "machine_id": mid, "role": role,
                  "params": {"ideal_cycle_seconds": 0.8} if role == "good_count" else {}}
                 for m, mid in c["machines"].items() for role, tag in ROLES]
        api.put(f"/connections/{c['id']}/map", json={"items": items}).raise_for_status()
        api.post(f"/connections/{c['id']}/status", json={"on": True}).raise_for_status()
    return out


def seed_history(url: str, tenant: str, conns: list[dict], origin: datetime, from_s: int, to_s: int) -> int:
    """Write [from_s, to_s) seconds of values straight into the table, oldest first, as the API would have left them."""
    import psycopg

    total = 0
    with psycopg.connect(_psycopg_dsn(url), autocommit=True) as db:
        for lo in range(from_s, to_s, 6 * 3600):
            hi = min(lo + 6 * 3600, to_s)
            for c in conns:
                tags = []
                for m in c["machines"]:
                    n = name(c["line"], m)
                    tags += [(f"{n}.GoodCount", 1, 0), (f"{n}.RejectCount", 10, m % 10), (f"{n}.State", 600, m),
                             (f"{n}.FaultCode", 600, m), (f"{n}.Speed", 1, 0)]
                cur = db.execute(
                    "insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num, value_text, "
                    "received_at) "
                    "select (lpad(to_hex((extract(epoch from x.ts) * 1000)::bigint), 12, '0') || '7' || "
                    "        substr(md5(random()::text), 1, 19))::uuid, %(t)s, %(c)s, x.address, x.ts, x.num, x.txt, "
                    "        x.ts + interval '1 second' "
                    "from (select a.address, %(o)s + g * interval '1 second' as ts, "
                    "        case when a.address like '%%FaultCode' then null when a.address like '%%State' then 1 "
                    "             when a.address like '%%RejectCount' then g / 10 + 1 "
                    "             when a.address like '%%Speed' then 400 + random() * 20 else g + 1 end as num, "
                    "        case when a.address like '%%FaultCode' then '' end as txt "
                    "      from generate_series(%(lo)s::int, %(hi)s::int - 1) g "
                    "      join unnest(%(addr)s::text[], %(every)s::int[], %(off)s::int[]) a(address, every, off) "
                    "        on g %% a.every = a.off "
                    "      order by g) x",
                    {"t": tenant, "c": c["id"], "o": origin, "lo": lo, "hi": hi, "addr": [t[0] for t in tags],
                     "every": [t[1] for t in tags], "off": [t[2] for t in tags]})
                total += cur.rowcount
        db.execute("analyze connection_signal")
    return total


def worked_in(url: str, upto: datetime) -> None:
    """The seeded stretch is already in the numbers: without this the next batch would work out days at once."""
    import psycopg

    with psycopg.connect(_psycopg_dsn(url), autocommit=True) as db:
        db.execute("update connection_catch_up set pending_from = null, pending_to = null, upto = %(u)s, last_pos = %(u)s "
                   "where done_at is null", {"u": upto})


# ---- the server ---------------------------------------------------------------------------------

class Server:
    def __init__(self, url: str, port: int, prefix: str, secret: str, out: Path, *, rate_limit: int = 0) -> None:
        self.phases = out / "phases.jsonl"
        self.log = open(out / "api.log", "w", encoding="utf-8")
        self.docs = tempfile.mkdtemp(prefix="catch-up-docs-")
        ours = {"APP_ENV": "test", "DATABASE_URL": _sqlalchemy_url(url), "SUPABASE_JWT_SECRET": secret,
                "RATE_LIMIT_PER_MIN": str(rate_limit), "PHASES_OUT": str(self.phases.resolve()), "LOG_LEVEL": "WARNING",
                "DOCUMENT_STORE": "local", "DOCUMENT_ROOT": self.docs}
        env = {**os.environ, **ours}
        for k in ("REDIS_URL", "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS", "AI_PROVIDER", "LLM_PROVIDER",
                  "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            env.pop(k, None)
        box = shlex.split(prefix)
        if box:                                    # sudo drops the environment: say what the API needs on the line
            box += ["env", *(f"{k}={env[k]}" for k in (*ours, "PATH", "LD_LIBRARY_PATH") if k in env)]
        self.proc = subprocess.Popen([*box, sys.executable, str(HERE / "catch_up_server.py"), "--port", str(port)],
                                     env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self.url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            if self.proc.poll() is not None:
                raise SystemExit(f"the API exited with {self.proc.returncode}: see api.log")
            try:
                if httpx.get(f"{self.url}/ready", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
        raise SystemExit("the API did not become ready")

    def last_phase(self, batch_id: str) -> dict:
        for line in reversed(self.phases.read_text(encoding="utf-8").splitlines()):
            got = json.loads(line)
            if got.get("batch_id") == batch_id:
                return got
        return {}

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()
        shutil.rmtree(self.docs, ignore_errors=True)


def post(api: httpx.Client, server: Server, cid: str, items: list[dict], *, late: bool) -> dict:
    batch_id = uuid.uuid4().hex
    started = time.perf_counter()
    r = api.post(f"/connections/{cid}/collector/signals",
                 json={"items": items, "batch_id": batch_id, "late": late,
                       "sent_at": datetime.now(timezone.utc).isoformat()})
    took = time.perf_counter() - started
    r.raise_for_status()
    return {"total": took, **server.last_phase(batch_id), "accepted": r.json()["accepted"]}


def summary(got: list[dict]) -> dict:
    def mean(key: str) -> float:
        return statistics.fmean(g.get(key, 0.0) for g in got)

    out = {p: round(mean(p), 3) for p in PHASES}
    out["total"] = round(mean("total"), 3)
    out["other"] = round(out["total"] - sum(out[p] for p in PHASES), 3)   # JSON, checks, auth, the network
    out["worst"] = round(max(g["total"] for g in got), 3)
    out["batches"] = len(got)
    return out


# ---- the measurement ----------------------------------------------------------------------------

def measure(url: str, out: Path, *, machines: int, positions: list[float], sample: int, port: int, prefix: str,
            max_seconds: float) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    migrate(url)
    secret = secrets.token_hex(32)
    tenant, user = company(url, "Catch-up measurement")
    server = Server(url, port, prefix, secret, out)
    rows, dup = [], None
    try:
        api = httpx.Client(base_url=server.url, timeout=900,
                           headers={"Authorization": f"Bearer {token(secret, tenant, user)}"})
        conns = plant(url, api, tenant, user, machines)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        origin = (now - timedelta(days=8)).replace(minute=0, second=0)        # the link went down here
        for c in conns:                                                       # it is back: the live lane, at "now"
            live = next(batches(c["line"], machines, now - timedelta(seconds=60), 0, size=200))
            post(api, server, c["id"], live, late=False)
        seeded_to = 0
        span = int(BATCH * sample / per_second(machines)) + 60
        for days in positions:
            at = int(days * 86_400)
            if at > seeded_to:
                started = time.perf_counter()
                n = seed_history(url, tenant, conns, origin, seeded_to, at)
                worked_in(url, origin + timedelta(seconds=at))
                print(f"history to {days:g} days: {n:,} values in {time.perf_counter() - started:.0f} s", flush=True)
            got: list[dict] = []
            c = conns[0]
            stream = batches(c["line"], machines, origin, at)
            started = time.perf_counter()
            first: list[dict] = []
            for _ in range(sample):
                items = next(stream)
                first = first or items
                got.append(post(api, server, c["id"], items, late=True))
                print(json.dumps({"days_in": days, **{k: round(v, 3) for k, v in got[-1].items()
                                                      if isinstance(v, float)}}), flush=True)
                if time.perf_counter() - started > max_seconds:
                    break
            again = post(api, server, c["id"], first, late=True)              # a resend: every value a duplicate
            assert again["accepted"] == 0, again
            rows.append({"days_in": days, **summary(got)})
            dup = summary([again])
            rows[-1]["resend"] = dup["total"]
            seeded_to = at + span
    finally:
        server.stop()
    week = 7 * 86_400 * per_second(machines) * lines_for(machines) / BATCH
    return {"machines": machines, "connections": lines_for(machines), "batch": BATCH, "rows": rows,
            "batches_in_a_day": round(week / 7), "batches_in_a_week": round(week)}


def report(r: dict) -> str:
    head = ("| into the backlog | batches timed | insert | rebuild: window | rebuild: read | rebuild: rules | "
            "rebuild: write | commit | other | **one batch** | worst | a resend (all duplicates) |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|")
    body = "\n".join(
        f"| {x['days_in']:g} days | {x['batches']} | " + " | ".join(f"{x[p]:.2f} s" for p in PHASES)
        + f" | {x['other']:.2f} s | **{x['total']:.2f} s** | {x['worst']:.2f} s | {x['resend']:.2f} s |"
        for x in r["rows"])
    mean = statistics.fmean(x["total"] for x in r["rows"])
    hours = [n * mean / 3600 for n in (r["batches_in_a_day"], r["batches_in_a_week"])]
    return (f"### {r['machines']} machines ({r['connections']} connections, {r['batch']:,} values a batch)\n\n{head}\n"
            f"{body}\n\nAt the mean of these ({mean:.2f} s a batch), one at a time (**projected, not run**): a day is "
            f"{r['batches_in_a_day']:,} batches = **{hours[0]:.1f} h**, a week {r['batches_in_a_week']:,} batches = "
            f"**{hours[1]:.1f} h**.\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--machines", type=int, default=14)
    ap.add_argument("--positions", default="0,1,7", help="days of the backlog already in")
    ap.add_argument("--sample", type=int, default=24, help="batches timed at each position (about an hour of the plant)")
    ap.add_argument("--max-seconds", type=float, default=600.0, help="per position")
    ap.add_argument("--server-prefix", default="", help="run the API under this command (a small box)")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--out", default="out/catch_up")
    a = ap.parse_args(argv)
    out = Path(a.out)
    result = measure(a.database_url, out, machines=a.machines, positions=[float(x) for x in a.positions.split(",")],
                     sample=a.sample, port=a.port, prefix=a.server_prefix, max_seconds=a.max_seconds)
    (out / "measure.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    text = report(result)
    (out / "measure.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
