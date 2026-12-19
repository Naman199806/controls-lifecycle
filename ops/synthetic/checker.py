"""Synthetic checks for a live pilot (brief 279): sign in as a pilot robot user, open the top 5 pages, check the
data is fresh, report to ``/admin/health`` and alert the internal team on failure.

Read-only toward the plant: every request is a GET (the sign-in is the one POST, to the auth provider, and the
report is the one POST to our own admin API). The robot user is a synthetic member of a pilot tenant with read access.
Standard library only; the HTTP function is injected so the logic is tested with no network.

    python ops/synthetic/checker.py            # one run
    python ops/synthetic/checker.py --every 300  # forever, every 5 minutes (see README.md)
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

sys.path.insert(0, os.path.dirname(__file__))
from alert_hook import EmailHook, from_env  # noqa: E402

Http = Callable[[str, str, dict, Optional[dict]], tuple]  # (method, url, headers, json body) -> (status, parsed body)
FRESH_MINUTES = 15  # same as the API's stale rule (core/tenant_health.py)
REALERT_MINUTES = 30


@dataclass
class Config:
    api_url: str
    web_url: str = ""
    auth_url: str = ""  # e.g. https://<project>.supabase.co/auth/v1
    anon_key: str = ""
    email: str = ""
    password: str = ""
    line_id: str = ""
    report_token: str = ""  # an operator key with the admin scope, to POST the run to /admin/health/synthetic
    state_path: str = "ops/synthetic/.state.json"

    @classmethod
    def from_env(cls, env: Optional[dict] = None) -> "Config":
        e = os.environ if env is None else env
        return cls(api_url=e.get("SYNTHETIC_API_URL", "").rstrip("/"), web_url=e.get("SYNTHETIC_WEB_URL", "").rstrip("/"),
                   auth_url=e.get("SYNTHETIC_AUTH_URL", "").rstrip("/"), anon_key=e.get("SYNTHETIC_ANON_KEY", ""),
                   email=e.get("SYNTHETIC_EMAIL", ""), password=e.get("SYNTHETIC_PASSWORD", ""),
                   line_id=e.get("SYNTHETIC_LINE_ID", ""), report_token=e.get("SYNTHETIC_REPORT_TOKEN", ""),
                   state_path=e.get("SYNTHETIC_STATE", "ops/synthetic/.state.json"))


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    ms: float = 0.0


@dataclass
class Page:
    """One of the top pages: the web path (must answer 200) and the API read behind it with its freshness rule."""
    name: str
    web_path: str
    api_path: str  # may contain {line_id}
    check: Callable[[Any, datetime], tuple]  # (body, now) -> (ok, detail)


def _age(ts: Optional[str], now: datetime) -> Optional[timedelta]:
    if not ts:
        return None
    try:
        return now - datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def check_me(body: Any, now: datetime) -> tuple:
    return (isinstance(body, dict) and bool(body), "Signed-in profile loads")


def check_live(body: Any, now: datetime) -> tuple:
    machines = (body or {}).get("machines") or []
    if not machines:
        return False, "No machines on the pilot line"
    ages = [a for a in (_age(m.get("last_seen"), now) for m in machines) if a is not None]
    if not ages:
        return False, "No machine has ever reported data"
    newest = min(ages)
    if newest > timedelta(minutes=FRESH_MINUTES):
        return False, f"Newest machine data is {int(newest.total_seconds() // 60)} min old (limit {FRESH_MINUTES})"
    return True, f"Newest machine data {int(newest.total_seconds() // 60)} min old"


def check_connections(body: Any, now: datetime) -> tuple:
    on = [c for c in (body or {}).get("items", []) if c.get("status") == "on"]
    if not on:
        return False, "No connection is switched on"
    stale = [c for c in on if (_age(c.get("last_seen"), now) or timedelta(days=99)) > timedelta(minutes=FRESH_MINUTES)]
    if stale:
        return False, f"{len(stale)} of {len(on)} connections have no data for {FRESH_MINUTES} min"
    return True, f"All {len(on)} connections fresh"


def check_alerts(body: Any, now: datetime) -> tuple:
    return (isinstance(body, dict) and "items" in body, "Alerts list loads")


def check_list(body: Any, now: datetime) -> tuple:
    return (isinstance(body, dict) and "items" in body, "List loads")


PAGES = [
    Page("Home", "/", "/me", check_me),
    Page("Line live view", "/lines/{line_id}/live", "/lines/{line_id}/live", check_live),
    Page("Connections", "/connections", "/connections", check_connections),
    Page("Alerts", "/alerts", "/alerts", check_alerts),
    Page("Plants and lines", "/lines", "/plants", check_list),
]


def sign_in(cfg: Config, http: Http) -> str:
    status, body = http("POST", f"{cfg.auth_url}/token?grant_type=password",
                        {"apikey": cfg.anon_key, "Content-Type": "application/json"},
                        {"email": cfg.email, "password": cfg.password})
    token = body.get("access_token") if isinstance(body, dict) else None
    if status != 200 or not token:
        raise RuntimeError(f"Sign in failed (HTTP {status})")  # never include the response: it may echo the email
    return token


def run_once(cfg: Config, http: Http, now: Optional[datetime] = None, clock: Callable[[], float] = time.perf_counter) -> list:
    now = now or datetime.now(timezone.utc)
    results: list = []
    t0 = clock()
    try:
        token = sign_in(cfg, http)
        results.append(Result("Sign in", True, "Robot user signed in", (clock() - t0) * 1000))
    except Exception as e:  # noqa: BLE001  (any failure is a failed check, never a crash)
        results.append(Result("Sign in", False, _why(e), (clock() - t0) * 1000))
        return results  # nothing else can work without a session
    auth = {"Authorization": f"Bearer {token}"}
    for page in PAGES:
        results.append(_page_web(cfg, http, page, clock))
        results.append(_page_data(cfg, http, page, auth, now, clock))
    return results


def _why(e: Exception) -> str:
    return str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__} while calling the service"


def _page_web(cfg: Config, http: Http, page: Page, clock) -> Result:
    t0 = clock()
    name = f"{page.name}: page opens"
    if not cfg.web_url:
        return Result(name, True, "Web check skipped (SYNTHETIC_WEB_URL not set)")
    try:
        status, _ = http("GET", cfg.web_url + page.web_path.format(line_id=cfg.line_id), {}, None)
        return Result(name, status == 200, f"HTTP {status}", (clock() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        return Result(name, False, _why(e), (clock() - t0) * 1000)


def _page_data(cfg: Config, http: Http, page: Page, auth: dict, now: datetime, clock) -> Result:
    t0 = clock()
    name = f"{page.name}: data is fresh"
    try:
        status, body = http("GET", cfg.api_url + page.api_path.format(line_id=cfg.line_id), auth, None)
        if status != 200:
            return Result(name, False, f"HTTP {status}", (clock() - t0) * 1000)
        ok, detail = page.check(body, now)
        return Result(name, ok, detail, (clock() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        return Result(name, False, _why(e), (clock() - t0) * 1000)


# ---- reporting and alerting ----------------------------------------------------------------------------------------

def report(cfg: Config, http: Http, results: list, alerted: bool) -> bool:
    """POST the run to our own admin API so /admin/health shows it. False when it could not be delivered."""
    if not cfg.report_token:
        return False
    try:
        status, _ = http("POST", cfg.api_url + "/admin/health/synthetic",
                         {"Authorization": f"Bearer {cfg.report_token}", "Content-Type": "application/json"},
                         {"alerted": alerted, "checks": [{"name": r.name, "ok": r.ok, "detail": r.detail, "ms": round(r.ms, 1)} for r in results]})
        return status in (200, 201)
    except Exception:  # noqa: BLE001
        return False


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def decide_alert(results: list, state: dict, now: datetime) -> tuple:
    """(subject, body) to send, or None. Alert on the first failure, again every 30 min, and once on recovery."""
    failed = [r for r in results if not r.ok]
    last = state.get("last_alert")
    if failed:
        due = last is None or now - datetime.fromisoformat(last) >= timedelta(minutes=REALERT_MINUTES)
        if not due:
            return None
        lines = "\n".join(f"- {r.name}: {r.detail}" for r in failed)
        state.update(last_alert=now.isoformat(), failing=True)
        return (f"[synthetic] {len(failed)} check(s) failing", f"{lines}\n\nOpen /admin/health, then the runbook in docs/runbooks/incidents.")
    if state.get("failing"):
        state.update(last_alert=None, failing=False)
        return ("[synthetic] recovered", "All synthetic checks pass again.")
    return None


def run_cycle(cfg: Config, http: Http, hook: EmailHook, now: Optional[datetime] = None) -> list:
    now = now or datetime.now(timezone.utc)
    results = run_once(cfg, http, now)
    state = _load(cfg.state_path)
    msg = decide_alert(results, state, now)
    if msg:
        try:
            hook.send(*msg)
        except Exception:  # noqa: BLE001  (a broken mail relay must not stop the checks)
            print("alert hook failed", file=sys.stderr)
    report(cfg, http, results, alerted=bool(msg))
    try:
        os.makedirs(os.path.dirname(cfg.state_path) or ".", exist_ok=True)
        with open(cfg.state_path, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass
    return results


def urllib_http(method: str, url: str, headers: dict, body: Optional[dict]) -> tuple:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310  (urls come from our own env)
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def main(argv: list) -> int:
    cfg = Config.from_env()
    missing = [k for k, v in {"SYNTHETIC_API_URL": cfg.api_url, "SYNTHETIC_AUTH_URL": cfg.auth_url,
                              "SYNTHETIC_EMAIL": cfg.email, "SYNTHETIC_PASSWORD": cfg.password,
                              "SYNTHETIC_LINE_ID": cfg.line_id}.items() if not v]
    if missing:
        print("Missing settings: " + ", ".join(missing), file=sys.stderr)
        return 2
    hook = from_env()
    every = int(argv[argv.index("--every") + 1]) if "--every" in argv else 0
    while True:
        results = run_cycle(cfg, urllib_http, hook)
        for r in results:
            print(f"{'ok  ' if r.ok else 'FAIL'} {r.name}: {r.detail}")
        if not every:
            return 0 if all(r.ok for r in results) else 1
        time.sleep(every)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
