"""E2E (brief 353): a person who may draw but not publish sends their draft to someone who may; that person sees it,
publishes it, and can put the version before back. Real api.main app and row-level security (skips without
STORE_TEST_DATABASE_URL; one fresh database per module). Synthetic data only; read-only toward plant systems.
"""
from __future__ import annotations

import uuid

from sqlalchemy import text

from test_permissions import SECRET, _jwt, _url, engine  # noqa: F401  (engine is the module's fixture)


def box(x, y, w=1000, d=1000):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def test_draw_send_publish_and_go_back(engine, monkeypatch, request):  # noqa: F811
    from fastapi.testclient import TestClient
    from store import lines, machines, plants, tenant_session

    from api.core.auth import AuthConfig, Authenticator, get_authenticator
    from api.core.settings import get_settings
    from api.main import create_app

    users = {who: str(uuid.uuid4()) for who in ("owner", "engineer")}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Sample E2E publish {uuid.uuid4().hex[:6]}"}).scalar_one())
        for who, role in (("owner", "owner"), ("engineer", "member")):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": users[who]})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": users[who], "r": role})
    with tenant_session(engine, tid, users["owner"]) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, "Sample line")
        filler = str(machines.create(s, line.id, "Sample filler").id)
        s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona, job) "
                            "values (:t, :u, 'maintenance', 'engineer')"), {"t": tid, "u": users["engineer"]})
        s.conn.execute(text("insert into line_steward (id, tenant_id, line_id, user_id, role, display_name) "
                            "values (gen_random_uuid(), :t, :l, :u, 'owner', 'Sample owner')"), {"t": tid, "l": line.id, "u": users["owner"]})
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setenv("DATABASE_URL", _url())
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    c = TestClient(app, raise_server_exceptions=False)
    owner, engineer = ({"Authorization": "Bearer " + _jwt(users[w], tid)} for w in ("owner", "engineer"))

    # The owner lets supervisors and engineers draw, not publish.
    tightened = c.put("/settings/permissions", headers=owner,
                      json={"overrides": [{"action": "plant_settings.publish_layout", "role": "line_owner"}]})
    assert tightened.status_code == 200, tightened.text

    url = f"/lines/{line.id}/layout"
    drawing = {"width_mm": 10000, "depth_mm": 5000,
               "items": [{"id": str(uuid.uuid4()), "kind": "machine", "machine_id": filler, "footprint": box(0, 0)}]}
    made = c.put(f"{url}/draft", json=drawing, headers=engineer)
    assert made.status_code == 200, made.text
    refused = c.post(f"{url}/versions/1/publish", headers=engineer)
    assert refused.status_code == 403, refused.text

    sent = c.post(f"{url}/versions/1/review-request", json={"note": "Sample request"}, headers=engineer)
    assert sent.status_code == 200, sent.text
    assert sent.json()["routed_to"] == [users["owner"]]
    assert c.get(f"{url}/review", headers=owner).json()["review"]["note"] == "Sample request"

    published = c.post(f"{url}/versions/1/publish", headers=owner)
    assert published.status_code == 200, published.text
    assert c.get(f"{url}/review", headers=engineer).json()["review"] is None

    drawing["items"][0]["footprint"] = box(3000, 0)
    second = c.put(f"{url}/draft", json=drawing, headers=owner).json()["layout"]["version"]
    assert c.post(f"{url}/versions/{second}/publish", headers=owner).status_code == 200
    # go back: the version before, restored and published
    back = c.post(f"{url}/versions/1/restore", headers=owner).json()["layout"]["version"]
    assert c.post(f"{url}/versions/{back}/publish", headers=owner).status_code == 200
    now = c.get(url, headers=engineer).json()["layout"]
    assert now["version"] == back and now["items"][0]["footprint"][0] == [0, 0] and now["published_by"] == users["owner"]
