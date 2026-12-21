"""The generated Python client (brief 296) against the real v1 app, and the example that pulls yesterday's OEE to CSV."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import uuid
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from v1_support import REPO, as_key, make_app, make_tenant, migrated_engine, seed_plant

sys.path.insert(0, str(REPO / "clients" / "python"))
from racklore_client import UNSET, Racklore, RackloreError  # noqa: E402

from api.routes.v1 import router  # noqa: E402


def test_generated_client_is_current():
    spec = importlib.util.spec_from_file_location("gen_client", REPO / "clients" / "python" / "generate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--check"]) == 0


@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def api(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    env = make_app(router)
    tenant, user = make_tenant(engine, "Client T")
    as_key(env, tenant, user, scopes=("plant:read", "plant:write"))

    def transport(method, url, headers, body):
        assert headers["X-API-Key"].startswith("rk_live_")
        path = url[len("http://api.test"):]
        r = env.client.request(method, path, content=body, headers={k: v for k, v in headers.items() if k != "X-API-Key"})
        return r.status_code, r.content

    env.sdk = Racklore("http://api.test", "rk_live_" + "x" * 32, transport=transport)
    env.tenant, env.engine = tenant, engine
    return env


def test_every_operation_has_a_method():
    spec = json.loads((REPO / "docs" / "api" / "v1.openapi.json").read_text(encoding="utf-8"))
    names = {op["operationId"].removeprefix("v1_") for item in spec["paths"].values() for op in item.values()}
    assert names and all(callable(getattr(Racklore, n, None)) for n in names), sorted(n for n in names if not hasattr(Racklore, n))


def test_assets_round_trip_and_paging(api):
    sdk = api.sdk
    _, line, _m = seed_plant(api.engine, api.tenant)
    res = sdk.bulk_assets(items=[{"external_id": f"E{i}", "line_id": line, "name": f"A{i}"} for i in range(5)])
    assert res["created"] == 5
    assert sdk.bulk_assets(items=[{"external_id": f"E{i}", "line_id": line, "name": f"A{i}"} for i in range(5)])["unchanged"] == 5
    got = list(sdk.iter_assets(limit=2))                                   # follows next_cursor across 3 pages
    assert len(got) == 6 and len({a["id"] for a in got}) == 6
    one = sdk.patch_asset(res["items"][0]["id"], location="Hall 9", criticality=None)
    assert one["location"] == "Hall 9" and one["name"] == "A0"
    assert sdk.list_assets(external_id="E3")["items"][0]["name"] == "A3"


def test_errors_carry_the_stable_code(api):
    with pytest.raises(RackloreError) as e:
        api.sdk.patch_asset(str(uuid.uuid4()), name="x")
    assert e.value.status == 404 and e.value.code == "NOT_FOUND"
    with pytest.raises(RackloreError) as e:
        api.sdk.list_stops(**{"from_": "yesterday"})
    assert e.value.status == 422 and e.value.code == "REQUEST_INVALID"


def test_example_pulls_yesterdays_oee_to_csv(api, monkeypatch):
    _, line, _m = seed_plant(api.engine, api.tenant)
    day = (datetime.now(timezone.utc) - timedelta(days=1)).date()
    with api.engine.begin() as conn:
        conn.execute(text("insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, coverage_pct) "
                          "values (:t, 'oee', 'line', :o, 'day', :p, 77.5, 'live', 100)"), dict(t=api.tenant, o=line, p=day))
    import racklore_client

    monkeypatch.setenv("RACKLORE_URL", "http://api.test")
    monkeypatch.setenv("RACKLORE_KEY", "rk_live_" + "x" * 32)
    monkeypatch.setattr(racklore_client.Racklore, "__init__",
                        lambda self, base, key, **kw: racklore_client._http.Client.__init__(self, base, key, transport=api.sdk._transport))
    buf = io.StringIO()
    with redirect_stdout(buf):
        exec(compile((REPO / "clients" / "python" / "examples" / "oee_to_csv.py").read_text(), "oee_to_csv.py", "exec"), {"__name__": "__main__"})
    lines = buf.getvalue().strip().splitlines()
    assert lines[0] == "line_id,day,oee" and lines[1].split(",")[2:] == ["77.5"] and lines[1].startswith(line)
    assert len((REPO / "clients" / "python" / "examples" / "oee_to_csv.py").read_text().strip().splitlines()) <= 22
