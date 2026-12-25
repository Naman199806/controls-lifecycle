"""Brief 317: the drawing behind the layout, no database. Whatever is stored, only plain linework is served."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from api.routes import layout as routes

NS = 'xmlns="http://www.w3.org/2000/svg"'
HOSTILE = f"""<svg {NS} xmlns:x="http://www.w3.org/1999/xlink" viewBox="0 0 10 20" onload="alert(1)">
<script>alert(1)</script><style>path{{fill:url(https://example.invalid/a)}}</style>
<image href="https://example.invalid/a.png"/><a x:href="javascript:alert(1)"><path d="M0 0 1 1" onclick="x()"/></a>
<foreignObject><body>hi</body></foreignObject><use x:href="#a"/>
<path class="wall" d="M0 0 5 5Z" style="fill:url(//example.invalid)" fill="url(//example.invalid)"/>
<path d="url(//example.invalid)"/><text x="1" y="2" font-size="3">A &lt;b&gt;</text></svg>""".encode()


def test_only_plain_linework_is_served():
    out = routes.safe_svg(HOSTILE)
    for bad in ("script", "onload", "onclick", "href", "url(", "example.invalid", "foreignObject", "javascript"):
        assert bad not in out, bad
    assert 'viewBox="0 0 10 20"' in out and 'class="wall"' in out and 'd="M0 0 5 5Z"' in out
    assert "A &lt;b&gt;" in out and "non-scaling-stroke" in out


@pytest.mark.parametrize("data", [
    b"not xml", b"<html/>", f"<svg {NS}/>".encode(), f'<svg {NS} viewBox="0 0 a b"/>'.encode(),
    f'<!DOCTYPE svg [<!ENTITY a "b">]><svg {NS} viewBox="0 0 1 1"><text>&a;</text></svg>'.encode(),
])
def test_what_is_not_a_drawing_is_refused(data):
    from store.errors import StoreInvalidInput

    with pytest.raises(StoreInvalidInput):
        routes.safe_svg(data)


def test_a_drawing_read_by_the_worker_is_stored_from_the_job(monkeypatch):
    from v3_harness import make_client, principal

    saved = {}
    jobs = {"ok": SimpleNamespace(kind="import_layout", state="succeeded",
                                  result={"background_svg": f'<svg {NS} viewBox="0 0 1 1"/>'}),
            "other": SimpleNamespace(kind="ingest_file", state="succeeded", result={}),
            "busy": SimpleNamespace(kind="import_layout", state="running", result=None)}
    doc = uuid.uuid4()
    monkeypatch.setattr(routes, "get_status", lambda job_id, tenant: jobs.get(job_id))
    monkeypatch.setattr(routes, "_require_line", lambda principal, line_id: None)
    monkeypatch.setattr(routes, "_store_background", lambda principal, svg: saved.setdefault("svg", svg) and doc)
    c, who = make_client(routes.router)
    who.current = principal()
    url = f"/lines/{uuid.uuid4()}/layout/background"
    assert c.post(url, data={"job_id": "ok"}).json() == {"document_id": str(doc)}
    assert saved["svg"].startswith("<svg ")
    assert [c.post(url, data={"job_id": j}).status_code for j in ("other", "busy", "nope")] == [404, 409, 404]
    assert c.post(url).status_code == 422
    assert c.post(url, files={"file": ("plan.png", b"x")}).status_code == 422
    monkeypatch.setattr(routes, "INLINE_MAX_BYTES", 10)
    assert c.post(url, files={"file": ("plan.dxf", b"x" * 11)}).status_code == 413


def test_an_unticked_footprint_stays_in_the_drawing_behind(monkeypatch):
    """Brief 324: what is not put on the layout is still part of the plant's drawing."""
    from v3_harness import make_client, principal

    saved = []
    items = [{"key": "item-1", "footprint_mm": [[0, 0], [2.5, 0], [2.5, 3]]},
             {"key": "item-2", "footprint_mm": [[5, 5], [6, 5], [6, 6]]}]
    job = SimpleNamespace(kind="import_layout", state="succeeded",
                          result={"background_svg": f'<svg {NS} viewBox="0 0 9 9"><path d="M1 1 2 2"/></svg>',
                                  "items": items})
    monkeypatch.setattr(routes, "get_status", lambda job_id, tenant: job)
    monkeypatch.setattr(routes, "_require_line", lambda principal, line_id: None)
    monkeypatch.setattr(routes, "_store_background", lambda principal, svg: saved.append(svg) or uuid.uuid4())
    c, who = make_client(routes.router)
    who.current = principal()
    url = f"/lines/{uuid.uuid4()}/layout/background"
    assert c.post(url, data={"job_id": "ok", "unticked": "item-1,item-99"}).status_code == 200
    assert c.post(url, data={"job_id": "ok"}).status_code == 200
    assert '<path d="M0 0 2.5 0 2.5 3Z"/></svg>' in saved[0] and "M5 5" not in saved[0]
    assert "M0 0 2.5" not in saved[1]
    assert 'd="M0 0 2.5 0 2.5 3Z"' in routes.safe_svg(saved[0].encode())


def test_the_kinds_of_line_the_import_marks_are_kept_and_no_other_class():
    paths = "".join(f'<path class="{c}" d="M0 0 1 1"/>' for c in ("wall", "column", "door", "aisle", "guard", "x y", "evil"))
    out = routes.safe_svg(f'<svg {NS} viewBox="0 0 1 1">{paths}</svg>'.encode())
    for kept in ("wall", "column", "door", "aisle", "guard"):
        assert f'class="{kept}"' in out
    assert "evil" not in out and "x y" not in out and out.count("<path ") == 7
