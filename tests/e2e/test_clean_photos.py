"""E2E (brief 323): pictures that really carry a GPS position, sent through every upload route.

The real app, real Postgres and local document storage; only the provider client is a fake. Asserted on the bytes on
disk (and in the database, for papercut screenshots) and on the bytes the model received. Then the one-off clean-up
job is run over pictures put in storage the old way. Synthetic sample data only. No network.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import sys
import uuid
from pathlib import Path

import pytest
from parser.core import has_hidden_data, image_type
from PIL import Image
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
for extra in ("services/api/tests", "scripts"):
    sys.path.insert(0, str(ROOT / extra))

GPS = 0x8825
CAMERA = b"SAMPLE-CAMERA"


def photo(fmt: str = "JPEG", colour=(30, 120, 60)) -> bytes:
    """A sample photo taken 'sideways', with a GPS position and a camera name in it."""
    exif = Image.Exif()
    exif[0x0110] = CAMERA.decode()
    exif[0x0112] = 6
    exif[GPS] = {1: "N", 2: (51.0, 30.0, 12.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    out = io.BytesIO()
    Image.new("RGB", (64, 32), colour).save(out, fmt, exif=exif.tobytes())
    return out.getvalue()


HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64


def assert_clean(data: bytes, what: str) -> None:
    assert image_type(data), f"{what} is not a picture"
    assert not has_hidden_data(data) and CAMERA not in data and b"Exif" not in data, f"{what} still holds hidden data"
    with Image.open(io.BytesIO(data)) as img:
        assert not dict(img.getexif().get_ifd(GPS)), f"{what} still holds a GPS position"


@pytest.fixture(scope="module")
def engine():
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


class Recorder:
    def __init__(self):
        self.images: list[bytes] = []

    def complete(self, messages, **kw):
        from ai.core.llm import LLMResponse, Usage

        self.images += [i.data for m in messages for i in (m.images or [])]
        return LLMResponse(text="{}", usage=Usage(1, 1), model="fake")


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from api.core.auth import Authenticator, AuthConfig, Principal, get_authenticator
    from api.main import create_app
    from jobqueue import LocalDocumentStore, set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, local

    url = os.environ["STORE_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url if "+psycopg" in url else url.replace("postgresql://", "postgresql+psycopg://"))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    model = Recorder()
    monkeypatch.setattr("ai.core.config._build", lambda provider: model)

    owner = uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values ('Sample Photos Co') returning id")).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": owner})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": owner})
    scopes = frozenset({"plant:read", "plant:write", "ingest:write", "ai:use", "review:read", "review:write",
                        "jobs:read", "inventory:write", "rules:read", "admin"})
    who = Principal("user", str(owner), str(tid), scopes)

    class Fixed(Authenticator):
        def authenticate(self, request):
            return who

    docs = LocalDocumentStore(tmp_path)
    set_store(MemoryJobStore())
    configure_documents(docs)
    deps.configure(documents=docs)
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Fixed(AuthConfig(app_env="prod"))
    set_dispatcher(local.run_inline)
    yield {"c": TestClient(app, raise_server_exceptions=False), "model": model, "docs": docs, "root": tmp_path,
           "tid": str(tid), "owner": str(owner)}
    deps.configure()
    configure_documents(None)
    set_dispatcher(None)
    set_store(None)


def _plant(c) -> dict:
    def made(r):
        assert r.status_code == 201, r.text
        return r.json()["id"]

    plant = made(c.post("/plants", json={"name": "Sample plant"}))
    line = made(c.post(f"/plants/{plant}/lines", json={"name": "Sample line"}))
    machine = made(c.post(f"/lines/{line}/machines", json={"name": "Sample press"}))
    return {"plant": plant, "machine": machine,
            "incident": made(c.post("/incidents", json={"title": "Sample stop", "machine_id": machine}))}


def _pictures(root: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in root.rglob("*") if p.is_file() and image_type(p.read_bytes()[:64])}


def test_no_upload_route_keeps_or_sends_hidden_data(world, engine):
    c, ids = world["c"], _plant(world["c"])
    raw = photo()
    assert has_hidden_data(raw)

    c.post("/nameplate", files={"file": ("plate.jpg", raw, "image/jpeg")})          # capture, direct
    c.post("/jobs/nameplate", files={"file": ("plate.jpg", raw, "image/jpeg")})     # capture, stored then read by a job
    assert len(world["model"].images) >= 2
    for i, sent in enumerate(world["model"].images):
        assert_clean(sent, f"image {i} sent to the model")

    r = c.post("/floor/photos", files={"file": ("round.jpg", raw, "image/jpeg")},   # floor log, rounds, stop reasons
               data={"photo_id": str(uuid.uuid4())})
    assert r.status_code == 201, r.text
    r = c.post(f"/incidents/{ids['incident']}/photos", files={"file": ("door.jpg", raw, "image/jpeg")})
    assert r.status_code == 201, r.text
    r = c.post(f"/plants/{ids['plant']}/tickets", json={"title": "Sample guard loose", "your_name": "Sam",
                                                        "auto_route": False,
                                                        "owner": {"user_id": world["owner"], "name": "Sam"}})
    assert r.status_code == 201, r.text
    ticket = r.json()["id"]
    r = c.post(f"/tickets/{ticket}/files", params={"name": "guard.jpg", "your_name": "Sam"}, content=raw,
               headers={"content-type": "application/octet-stream"})                # handover and ticket files
    assert r.status_code == 201, r.text
    c.post("/jobs/ingest", files={"file": ("wrong-box.jpg", raw, "image/jpeg")})    # a photo dropped into file import
    shot = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    r = c.post("/papercuts", json={"text": "Sample papercut", "page": "/plants", "role": "engineer",
                                   "screenshot": shot})
    assert r.status_code == 201, r.text

    stored = _pictures(world["root"])
    assert len(stored) >= 5, sorted(stored)          # nameplate, floor, incident, ticket and its preview
    for name, data in stored.items():
        assert_clean(data, name)
    with Image.open(io.BytesIO(next(v for k, v in stored.items() if k.endswith("guard.jpg")))) as img:
        assert img.size == (32, 64), "the sideways photo must be stored upright"
    with engine.begin() as conn:
        url = conn.execute(text("select screenshot from papercut where tenant_id = :t"), {"t": world["tid"]}).scalar_one()
    assert_clean(base64.b64decode(url.partition(",")[2]), "the papercut screenshot")


def test_heic_is_refused_in_plain_words_and_nothing_is_stored(world):
    c, ids = world["c"], _plant(world["c"])
    r = c.post(f"/incidents/{ids['incident']}/photos", files={"file": ("IMG_1.heic", HEIC, "image/heic")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "IMAGE_FORMAT_NOT_SUPPORTED", r.text
    assert "JPEG" in r.json()["detail"]
    for route in ("/nameplate", "/jobs/nameplate", "/jobs/ingest"):
        assert c.post(route, files={"file": ("a.jpg", HEIC, "image/jpeg")}).status_code == 415, route
    assert _pictures(world["root"]) == {} and world["model"].images == []


def test_the_clean_up_job_cleans_stored_pictures_once(world, engine):
    """Pictures stored before brief 323: counted by a dry run, rewritten by --execute, left alone after that."""
    from worker.jobs_clean_images import clean_stored_images

    docs, tid = world["docs"], world["tid"]
    raw = photo(colour=(1, 2, 3))
    refs = ["floor-photo-sample.jpg", "lib-sample.jpg", f"tickets/{tid}/sample/a.png"]
    docs.put(refs[0], tid, raw)
    docs.put(refs[1], tid, photo(colour=(4, 5, 6)))
    docs.put(refs[2], tid, photo("PNG"))
    docs.put("manual.pdf", tid, b"%PDF-1.7 sample")
    docs.put("old.heic", tid, HEIC)
    with engine.begin() as conn:
        conn.execute(text("insert into document (tenant_id, kind, filename, sha256, size_bytes, storage_path) "
                          "values (:t, 'photo', 'sample.jpg', :h, :n, :r)"),
                     {"t": tid, "h": hashlib.sha256(raw).hexdigest(), "n": len(raw), "r": refs[0]})
        conn.execute(text("insert into papercut (id, tenant_id, user_id, text, page, role, screenshot) "
                          "values (:i, :t, :u, 'Sample', '/plants', 'engineer', :s)"),
                     {"i": uuid.uuid4(), "t": tid, "u": world["owner"],
                      "s": "data:image/jpeg;base64," + base64.b64encode(raw).decode()})

    def run(execute):
        r = clean_stored_images(engine, docs, execute=execute)
        mine = [ref for t, ref in r.refused if t == tid]
        return r, mine

    before = {ref: docs.get(ref, tid) for ref in refs}
    dry, refused = run(False)
    assert dry.changed >= 4 and refused == ["old.heic"] and not dry.failed
    assert {ref: docs.get(ref, tid) for ref in refs} == before, "a dry run changes nothing"

    done, _ = run(True)
    assert done.changed == dry.changed and not done.failed
    for ref in refs:
        assert_clean(docs.get(ref, tid), ref)
    assert docs.get("manual.pdf", tid) == b"%PDF-1.7 sample" and docs.get("old.heic", tid) == HEIC
    clean = docs.get(refs[0], tid)
    with engine.begin() as conn:
        row = conn.execute(text("select sha256, size_bytes from document where tenant_id = :t and storage_path = :r"),
                           {"t": tid, "r": refs[0]}).one()
        url = conn.execute(text("select screenshot from papercut where tenant_id = :t"), {"t": tid}).scalar_one()
    assert (row.sha256, row.size_bytes) == (hashlib.sha256(clean).hexdigest(), len(clean))
    assert_clean(base64.b64decode(url.partition(",")[2]), "the papercut screenshot")

    again, _ = run(True)
    assert again.changed == 0 and again.pictures == done.pictures


def test_the_script_reports_how_many_it_changed(world, monkeypatch, capsys):
    import clean_stored_images as script

    world["docs"].put("floor-photo-old.jpg", world["tid"], photo())
    monkeypatch.setattr("jobqueue.get_documents", lambda: world["docs"])
    url = os.environ["DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    assert script.main([]) == 0 and "1 would change" in capsys.readouterr().out
    assert script.main(["--execute"]) == 0 and "1 changed" in capsys.readouterr().out
    assert script.main(["--execute"]) == 0 and "0 changed" in capsys.readouterr().out
