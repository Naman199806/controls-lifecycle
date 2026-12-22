"""CAD floor-plan import routes (brief 308), no database: the line is faked. SAMPLE drawing only."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

pytest.importorskip("ezdxf")

import jobqueue.client  # noqa: E402
from parser.cad_plan import SAMPLE_MACHINES, write_sample_floor_plan  # noqa: E402

from api.routes import layout_import  # noqa: E402

LINE = uuid.UUID("00000000-0000-0000-0000-0000000000c3")
MACHINES = [(str(uuid.UUID(int=i + 1)), n) for i, n in enumerate(SAMPLE_MACHINES)]
BASE = f"/lines/{LINE}/layout-import"


@pytest.fixture(autouse=True)
def fake_line(monkeypatch):
    monkeypatch.setattr(layout_import, "_line",
                        lambda p, i: SimpleNamespace(line_id=LINE, line="Juice line 3", machines=MACHINES))


@pytest.fixture
def plan(tmp_path):
    write_sample_floor_plan(tmp_path)
    return (tmp_path / "L3_floor_plan.dxf").read_bytes()


def preview(client, headers, data, name="L3_floor_plan.dxf", **form):
    return client.post(f"{BASE}/preview", headers=headers, files={"file": (name, data)}, data=form)


def test_preview_then_confirm_gives_a_draft(client, headers, plan):
    out = preview(client, headers, plan).json()
    ticked = [i for i in out["items"] if i["suggested"]]
    assert sorted(i["machine_name"] for i in ticked if i["machine_id"]) == sorted(SAMPLE_MACHINES)
    body = {"width_mm": out["width_mm"], "height_mm": out["height_mm"],
            "items": [{"kind": i["kind"], "machine_id": i["machine_id"], "label": i["name"],
                       "footprint_mm": i["footprint_mm"], "rotation_deg": i["rotation_deg"]} for i in ticked]}
    r = client.post(f"{BASE}/confirm", headers=headers, json=body)
    assert r.status_code == 200, r.text
    assert sum(i["kind"] == "machine" for i in r.json()["drawing"]["items"]) == 5 and r.json()["drawing"]["units"] == "mm"
    body["items"][0]["machine_id"] = str(uuid.uuid4())
    assert client.post(f"{BASE}/confirm", headers=headers, json=body).status_code == 422
    body["items"][0] = {"footprint_mm": [[0, 0], [1, 1]]}
    assert client.post(f"{BASE}/confirm", headers=headers, json=body).status_code == 422


def test_bad_files_and_half_a_calibration_are_refused(client, headers, plan, monkeypatch):
    dwg = preview(client, headers, b"AC1032 binary", "plan.dwg")
    assert dwg.status_code == 422 and "DXF" in dwg.json()["detail"]
    assert preview(client, headers, plan, p1x="1").status_code == 422
    monkeypatch.setattr(layout_import, "MAX_BYTES", 100)
    assert preview(client, headers, plan).status_code == 413


def test_a_large_drawing_needs_the_worker_and_goes_there_once_registered(client, headers, plan, monkeypatch):
    monkeypatch.setattr(layout_import, "INLINE_MAX_BYTES", 100)
    without = tuple(k for k in jobqueue.client.KINDS if k != "import_layout")
    monkeypatch.setattr(jobqueue.client, "KINDS", without)
    assert preview(client, headers, plan).status_code == 413
    sent = {}

    async def accept(kind, params, idem, tenant):
        sent.update(params, kind=kind)
        return layout_import.JobAccepted(job_id="j1", state="queued")

    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, "import_layout"))
    monkeypatch.setattr(layout_import, "_accept", accept)
    monkeypatch.setattr(layout_import, "_store_document", lambda data, name, tenant: "ref.dxf")
    r = preview(client, headers, plan)
    assert r.status_code == 202 and r.json()["job_id"] == "j1"
    assert sent["kind"] == "import_layout" and len(sent["machines"]) == 5


def test_the_worker_job_is_registered():
    assert layout_import.JOB_KIND in jobqueue.client.KINDS


def test_it_needs_a_key(client, plan):
    assert preview(client, {}, plan).status_code == 401
