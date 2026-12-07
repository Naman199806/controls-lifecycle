from pathlib import Path
from api.main import MAX_BYTES


def post(client, headers, name, data, ctype="application/octet-stream"):
    return client.post("/ingest/file", headers=headers, files={"file": (name, data, ctype)})


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_happy_path(client, headers, l5x_bytes):
    r = post(client, headers, "plant1.L5X", l5x_bytes)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_type"] == "l5x"
    assert set(body["controller"]) == {"name", "processor_type", "firmware"}
    assert body["controller"]["name"]
    assert body["devices"] and any(d["is_controller"] for d in body["devices"])
    assert isinstance(body["warnings"], list)


def test_matches_parser_output(client, headers, l5x_bytes):
    from parser import parse_l5x
    expected = parse_l5x(l5x_bytes)
    body = post(client, headers, "x.l5x", l5x_bytes).json()
    assert [d["catalog_number"] for d in body["devices"]] == [d.catalog_number for d in expected.devices]


def test_unsupported_extension_415(client, headers):
    assert post(client, headers, "notes.txt", b"hello").status_code == 415
    assert post(client, headers, "noext", b"hello").status_code == 415


def test_extension_content_mismatch_415(client, headers):
    assert post(client, headers, "fake.L5X", b"\x00\x01binary").status_code == 415


def test_too_large_413(client, headers):
    r = post(client, headers, "big.L5X", b"<" + b"a" * MAX_BYTES)
    assert r.status_code == 413


def test_parser_error_422(client, headers):
    r = post(client, headers, "bad.L5X", b"<notxml")
    assert r.status_code == 422 and r.json()["detail"]
    r = post(client, headers, "wrong.L5X", b"<root/>")
    assert r.status_code == 422


def test_xml_entity_bomb_422(client, headers):
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><x>&b;</x>'
    r = post(client, headers, "bomb.L5X", bomb)
    assert r.status_code == 422


PARSER_FIXTURES = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"


def test_aml_upload(client, headers):
    data = (PARSER_FIXTURES / "s7_1500_line4.aml").read_bytes()
    r = client.post("/ingest/file", headers=headers, files={"file": ("line4.aml", data)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_type"] == "aml"
    assert body["devices"] and any(d["is_controller"] for d in body["devices"])
    assert all(d["vendor"] == "Siemens" for d in body["devices"])


def test_gxworks_upload(client, headers):
    data = (PARSER_FIXTURES / "gx_iqr_utf8.csv").read_bytes()
    r = client.post("/ingest/file", headers=headers, files={"file": ("rack.csv", data)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_type"] == "gxworks_csv"
    assert body["controller"]["processor_type"].startswith("R")


def test_aml_not_xml_is_rejected(client, headers):
    r = client.post("/ingest/file", headers=headers, files={"file": ("x.aml", b"not xml")})
    assert r.status_code in (415, 422)


def test_garbage_csv_422(client, headers):
    r = client.post("/ingest/file", headers=headers, files={"file": ("x.csv", b"\x00\x01garbage")})
    assert r.status_code == 422


def test_missing_file_field_400(client, headers):
    r = client.post("/ingest/file", headers=headers, files={"other": ("a.L5X", b"<x/>")})
    assert r.status_code == 400


def test_non_multipart_400(client, headers):
    assert client.post("/ingest/file", headers=headers, json={}).status_code == 400


def test_no_disk_writes(client, headers, l5x_bytes, monkeypatch):
    import tempfile
    def boom(*a, **k):
        raise AssertionError("disk write attempted")
    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", boom)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", boom)
    assert post(client, headers, "p.L5X", l5x_bytes).status_code == 200
