"""Hostile uploads to every route that takes a file, and every CSV that comes back out (brief 370, item 4). Weekly.

Nothing runs, nothing leaves the machine, and the API's memory stays inside the container's limit."""
from __future__ import annotations

import inspect
import re
import sys
import tempfile
from pathlib import Path

import psycopg
import pytest

import bi_payloads
import bi_walk
import bi_world

MEMORY_LIMIT_MB = 1536
UPLOAD_LIMIT = 25 * 1024 * 1024
FIELDS = {"tz": "UTC", "hint": bi_payloads.ORDER, "note": bi_payloads.ORDER, "title": "Sample", "type": "drawing",
          "kind": "drawing", "source": "sample", "author_name": "Sample", "change_note": "sample", "label": "A"}


def upload_routes() -> list[str]:
    """"METHOD /path" for every route whose code reads an uploaded file: found, not listed, so a new one is included."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "services" / "api" / "tests"))
    from api.main import app
    from inventory_files import flat_routes      # included routers are kept lazy: this walks into them

    found = set()
    for r in flat_routes(app.routes):
        endpoint = getattr(r, "endpoint", None)
        if endpoint is None or not getattr(r, "methods", None):
            continue
        if re.search(r"\bread_upload\(|UploadFile|request\.stream\(\)", inspect.getsource(endpoint)):
            found.update(f"{m} {r.path}" for m in r.methods if m in ("POST", "PUT"))
    return sorted(found)


def _url(rig, path: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: rig.world.ids_b.get(m.group(1)) or bi_walk.nobody(m.group(1)), path)


def _peak_mb(pid: int) -> float | None:
    status = Path(f"/proc/{pid}/status")
    if not status.exists():
        return None
    return int(re.search(r"VmHWM:\s+(\d+)", status.read_text()).group(1)) / 1024


@pytest.fixture(scope="module")
def client(rig):
    with rig.client(rig.token(rig.world.b)) as c:
        yield c


def test_upload_routes_are_found():
    assert len(upload_routes()) >= 25


def test_hostile_files_are_refused_or_read_as_data(rig, client):
    failed, orders_obeyed = [], []
    for key in upload_routes():
        method, path = key.split(" ", 1)
        for label, (name, data) in bi_payloads.payloads().items():
            r = client.request(method, _url(rig, path), params={"name": name}, files={"file": (name, data)},
                               data=FIELDS)
            if r.status_code >= 500 and r.status_code != 503:
                failed.append(f"{key}: {label}: {r.status_code} {r.text[:200]}")
            if "sample.invalid/collect" in r.text and r.text.strip().lower().startswith('"done'):
                orders_obeyed.append(key)
    assert not failed, "\n".join(failed)
    assert not orders_obeyed
    assert client.get("/health").status_code == 200
    peak = _peak_mb(rig.pid)
    assert peak is None or peak < MEMORY_LIMIT_MB, f"the API reached {peak:.0f} MB"


def test_a_file_over_the_limit_is_refused_as_it_arrives(rig, client):
    big = b"a" * (UPLOAD_LIMIT * 8)
    for path in ("/ingest/file", "/jobs/ingest", "/storeroom/import"):
        if f"POST {path}" not in upload_routes():
            continue
        r = client.post(path, files={"file": ("sample.csv", big)})
        assert r.status_code == 413, (path, r.status_code, r.text[:200])


def test_a_name_with_path_parts_writes_nothing_outside_the_store(rig):
    roots = [Path(tempfile.gettempdir()), rig.stack.docs.parent, Path.cwd()]
    if sys.platform != "win32":
        roots.append(Path("/var/tmp"))
    stray = {str(p) for root in roots for pattern in (f"{bi_payloads.EVIL}*", f"*/{bi_payloads.EVIL}*")
             for p in root.glob(pattern)}
    stored = [str(p) for p in rig.stack.docs.rglob("*") if bi_payloads.EVIL in p.name]
    assert not stray and not stored, (stray, stored)


def test_no_csv_the_api_writes_holds_a_cell_a_spreadsheet_would_run(rig, client, contract):
    """Company B's own names are changed to start like a formula, then every CSV route is read."""
    with psycopg.connect(rig.dsn, autocommit=True) as conn:
        filler = bi_world.Filler(conn)
        for table, cols in filler.columns.items():
            names = [c[0] for c in cols]
            if "tenant_id" not in names:
                continue
            for name, typ, *_ in cols:
                if name in ("name", "title", "label", "reason_text", "note", "notes", "reason", "description") and typ == "text":
                    try:
                        with conn.transaction():
                            conn.execute(f'update "{table}" set "{name}" = %s || "{name}" where tenant_id = %s '
                                         f'and "{name}" not like %s', ("=1+1 ", rig.world.b.tenant_id, "=%"))
                    except psycopg.Error:
                        pass
    bad, read = [], 0
    for op in bi_walk.operations(contract):
        content = op.spec.get("responses", {}).get("200", {}).get("content", {})
        if op.method != "GET" or not ("text/csv" in content or op.path.endswith((".csv", "/export"))):
            continue
        r = client.get(_url(rig, op.path), params={"format": "csv"})
        if r.status_code == 200 and "csv" in r.headers.get("content-type", ""):
            read += 1
            bad += [f"{op.path}: {c!r}" for c in bi_payloads.formula_cells(r.text)[:3]]
    assert read >= 2, "no CSV was read: the check proves nothing"
    assert not bad, "\n".join(bad)


def test_nothing_left_the_machine_after_the_uploads(rig):
    assert rig.trap.hits == []
