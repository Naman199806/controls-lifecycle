"""A connection's local settings on the plant PC (brief 334): address in a file, password in the key store (sample data)."""
from __future__ import annotations

import pytest

from collector.errors import CollectorConfigError
from collector.live.settings import ConnectionStore

CID = "0192e0aa-0000-7000-8000-000000000001"
PASSWORD = "sample pass " + "word 7"          # built from parts; spaces are allowed in a password


class Reversing:
    """Stands in for DPAPI."""

    def protect(self, data: bytes) -> bytes:
        return data[::-1]

    def unprotect(self, blob: bytes) -> bytes:
        return blob[::-1]


def store(tmp_path) -> ConnectionStore:
    return ConnectionStore(tmp_path, Reversing())


def test_settings_are_a_plain_file_and_the_password_is_encrypted_apart(tmp_path):
    s = store(tmp_path)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://plc.example.test:4840", "username": "reader"})
    assert s.ids() == [CID]
    assert s.load(CID).missing_secret(s) == "password"
    s.set_secret(CID, PASSWORD)
    assert s.load(CID).missing_secret(s) is None
    assert s.secret(CID) == PASSWORD
    for f in (tmp_path / "connections").rglob("*"):
        if f.is_file():
            assert PASSWORD.encode() not in f.read_bytes(), f


def test_an_anonymous_source_needs_no_password(tmp_path):
    s = store(tmp_path)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://plc.example.test:4840"})
    assert s.load(CID).missing_secret(s) is None


@pytest.mark.parametrize("kind,source,needs", [
    ("sql", {"dialect": "postgres", "query": "q", "allow_list": "a.toml"}, "dsn"),
    ("canary", {"base_url": "https://canary.example.test"}, "token"),
    ("mqtt", {"host": "broker.example.test", "username": "u"}, "password"),
    ("sql", {"dialect": "sqlite", "query": "q", "allow_list": "a.toml", "sqlite_path": "x.db"}, None),
])
def test_what_each_source_needs(tmp_path, kind, source, needs):
    (tmp_path / "a.toml").write_text("", encoding="utf-8")
    if "allow_list" in source:
        source = {**source, "allow_list": str(tmp_path / "a.toml")}
    s = store(tmp_path / "data")
    s.save(CID, kind, source)
    assert s.load(CID).missing_secret(s) == needs


def test_a_secret_inside_the_settings_is_refused(tmp_path):
    with pytest.raises(CollectorConfigError):
        store(tmp_path).save(CID, "opcua", {"endpoint": "opc.tcp://x:4840", "password": PASSWORD})
    assert store(tmp_path).ids() == []


def test_certificates_are_copied_beside_the_settings(tmp_path):
    cert = tmp_path / "usb" / "client.der"
    cert.parent.mkdir()
    cert.write_bytes(b"sample certificate")
    s = store(tmp_path / "data")
    s.save(CID, "opcua", {"endpoint": "opc.tcp://x:4840", "certificate": str(cert)})
    cert.unlink()                                     # the USB stick is gone
    cfg = s.load(CID).config(api_url="https://api.example.test", state_dir=tmp_path / "state")
    copied = cfg.source["certificate"]
    assert open(copied, "rb").read() == b"sample certificate" and str(tmp_path / "data") in copied
    # saving again keeps the copy (the settings now point at it)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://y:4840", "certificate": s.load(CID).source["certificate"]})
    assert s.load(CID).config(api_url="https://api.example.test", state_dir=tmp_path).source["certificate"] == copied


def test_the_signature_changes_with_the_settings_and_the_password(tmp_path):
    s = store(tmp_path)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://x:4840", "username": "reader"})
    a = s.signature(CID)
    assert s.signature(CID) == a
    s.set_secret(CID, PASSWORD)
    b = s.signature(CID)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://y:4840", "username": "reader"})
    assert len({a, b, s.signature(CID)}) == 3


def test_remove_forgets_everything(tmp_path):
    s = store(tmp_path)
    s.save(CID, "opcua", {"endpoint": "opc.tcp://x:4840", "username": "u"})
    s.set_secret(CID, PASSWORD)
    s.remove(CID)
    assert s.ids() == [] and s.secret(CID) is None


def test_an_id_cannot_leave_the_folder(tmp_path):
    with pytest.raises(CollectorConfigError):
        store(tmp_path).save("../../evil", "opcua", {"endpoint": "opc.tcp://x:4840"})


def test_a_native_plc_reports_its_configured_tags_for_mapping(tmp_path):
    import asyncio

    from collector.live.settings import build_source

    s = store(tmp_path)
    s.save(CID, "plc", {"protocol": "modbus", "host": "plc.example.test", "tags": ["HR0", "HR1"]})
    local = s.load(CID)
    assert local.missing_secret(s) is None
    source = build_source(local.config(api_url="https://api.example.test", state_dir=tmp_path), None)
    assert [n.address for n in asyncio.run(source.browse())] == ["HR0", "HR1"]


def test_an_unknown_plc_key_is_refused(tmp_path):
    with pytest.raises(CollectorConfigError):
        store(tmp_path).save(CID, "plc", {"protocol": "modbus", "host": "h", "write": True})
