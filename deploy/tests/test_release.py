import json

import pytest

import release as rel


def test_render_previous_is_next_deploy_that_went_live():
    deploys = [{"deploy": {"id": "d3", "status": "build_failed"}}, {"deploy": {"id": "d2", "status": "live"}},
               {"deploy": {"id": "d1", "status": "deactivated"}}]
    assert rel.previous_render_deploy(deploys) == ("d2", "d1")
    with pytest.raises(SystemExit):
        rel.previous_render_deploy(deploys[:2])


def test_netlify_previous_skips_published_and_failed():
    deploys = [{"id": "n3", "state": "ready"}, {"id": "n2", "state": "error"}, {"id": "n1", "state": "ready"}]
    assert rel.previous_netlify_deploy(deploys, "n3") == "n1"
    with pytest.raises(SystemExit):
        rel.previous_netlify_deploy(deploys[:1], "n3")


ENV = {"RENDER_API_KEY": "k", "RENDER_SERVICE_ID": "srv", "NETLIFY_AUTH_TOKEN": "t", "NETLIFY_SITE_ID": "site"}


def fake_http(calls):
    def call(method, url, token, body=None):
        calls.append((method, url, body))
        if "render.com" in url and method == "GET":
            return [{"deploy": {"id": "d2", "status": "live"}}, {"deploy": {"id": "d1", "status": "deactivated"}}]
        if url.endswith("/sites/site"):
            return {"published_deploy": {"id": "n2"}}
        if "/sites/site/deploys" in url:
            return [{"id": "n2", "state": "ready"}, {"id": "n1", "state": "ready"}]
        return {}
    return call


def test_hosted_rollback_restores_both_and_never_logs_credentials():
    calls = []
    log = rel.rollback_hosted(ENV, False, fake_http(calls))
    posts = [(u, b) for m, u, b in calls if m == "POST"]
    assert posts == [("https://api.render.com/v1/services/srv/rollback", {"deployId": "d1"}),
                     ("https://api.netlify.com/api/v1/deploys/n1/restore", {})]
    assert log[-1] == "rolled back api and web"
    assert "k" not in " ".join(log).split() and "t" not in " ".join(log).split()


def test_hosted_dry_run_changes_nothing():
    calls = []
    log = rel.rollback_hosted(ENV, True, fake_http(calls))
    assert not [c for c in calls if c[0] == "POST"] and log[-1] == "dry run: nothing changed"


def test_hosted_needs_every_credential():
    with pytest.raises(SystemExit) as e:
        rel.rollback_hosted({"RENDER_API_KEY": "k"}, True, fake_http([]))
    assert "RENDER_SERVICE_ID" in str(e.value) and "NETLIFY_SITE_ID" in str(e.value)


def test_docker_deploy_then_rollback_returns_to_previous_images(tmp_path):
    state, cmds = tmp_path / "s.json", []
    rel.deploy_docker("api:1", "web:1", "postgresql://x", cmds.append, state)
    rel.deploy_docker("api:2", "web:2", "postgresql://x", cmds.append, state)
    cmds.clear()
    log = rel.rollback_docker(cmds.append, state)
    started = [c[-1] for c in cmds if c[:2] == ["docker", "run"]]
    assert started == ["api:1", "web:1"] and log[-1] == "rolled back api and web"
    assert [r["api_image"] for r in json.loads(state.read_text())] == ["api:1"]
    with pytest.raises(SystemExit):  # nothing older left
        rel.rollback_docker(cmds.append, state)


def test_docker_dry_run_does_not_touch_containers(tmp_path):
    state, cmds = tmp_path / "s.json", []
    rel.deploy_docker("api:1", "web:1", "u", cmds.append, state)
    rel.deploy_docker("api:2", "web:2", "u", cmds.append, state)
    cmds.clear()
    rel.rollback_docker(cmds.append, state, dry_run=True)
    assert cmds == [] and len(json.loads(state.read_text())) == 2
