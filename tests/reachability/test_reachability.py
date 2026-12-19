"""Brief 270: CI fails on an unmounted router, a web call to a missing route, an orphan route, an orphan page,
a dead link or an unimported feature folder. The analysis lives in scripts/reachability.py."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("reachability", ROOT / "scripts" / "reachability.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def test_nothing_is_unreachable():
    found = R.run()["findings"]
    assert not found, "unreachable:\n" + "\n".join(f"[{f['kind']}] {f['module']}: {f['detail']}" for f in found)


def test_the_two_routers_found_by_brief_270_are_mounted():
    main = (ROOT / "services/api/src/api/main.py").read_text(encoding="utf-8")
    for name in ("papercuts_router", "report_schedules_router", "report_schedules_public_router"):
        assert name in main.split("def create_app")[1]


def test_unmounted_router_is_detected(tmp_path, monkeypatch):
    routes = tmp_path / "routes"
    routes.mkdir()
    (routes / "ghost.py").write_text("from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/ghost')\ndef g(): ...\n")
    main = tmp_path / "main.py"
    main.write_text("def create_app():\n    return None\n")
    monkeypatch.setattr(R, "ROUTES", routes)
    monkeypatch.setattr(R, "MAIN", main)
    assert [f["kind"] for f in R.check_routers_mounted()] == ["router-not-imported"]
    main.write_text("from .routes.ghost import router as ghost_router\ndef create_app():\n    return None\n")
    assert [f["kind"] for f in R.check_routers_mounted()] == ["router-not-included"]
    main.write_text("from .routes.ghost import router as ghost_router\ndef create_app():\n    for r in (ghost_router,):\n        pass\n")
    assert R.check_routers_mounted() == []


def test_web_call_matching():
    spec = {"/lines/{line_id}/x": {"get"}, "/a": {"post"}}
    assert R._match_call("/lines/\x00/x", "get", spec) == ["/lines/{line_id}/x"]
    assert R._match_call("/lines/\x00/x\x00", "get", spec) == ["/lines/{line_id}/x"]  # `${qs}` tail
    assert R._match_call("/a", "get", spec) == []  # wrong method
    assert R._match_call("/nope", "post", spec) == []
